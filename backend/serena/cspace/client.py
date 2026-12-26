"""Calls to a museum's CollectionSpace (design: Image fetch).

Every call goes through the Media service, by the Media CSID from the servability record:

    GET /cspace-services/media/<media CSID>                                        the light check
    GET /cspace-services/media/<media CSID>/blob/content                           the original file
    GET /cspace-services/media/<media CSID>/blob/derivatives/<derivative>/content   a derivative

For the recall form only (design: Recalls, Recalling), to tell a Media CSID from a Blob CSID that Serena's
servability table doesn't know, and to show a thumbnail of a file Serena hasn't stored:

    GET /cspace-services/media/<csid>                                              a Media record, with its blobCsid
    GET /cspace-services/blobs/<csid>                                              whether a Blob exists
    GET /cspace-services/media?as=media_common:blobCsid="<csid>"                   the Media record of a Blob
    GET /cspace-services/media?as=media_common:identificationNumber="<number>"     the Media records with a number

For a valid staff request for a file that isn't public (design: Internal images for signed-in staff), the search by
blobCsid also finds the Media record to check and fetch through, and that record must still name the Blob.

The last (MON-118) finds which records an admin means, never what is served. The number is what an admin typed, so it's
never logged and never in an error's text.

For a file whose Blob has no Media record to go through: a museum's placeholder image, when an admin chose a Blob as its
source (D330; PAHMA's placeholder has none), and a valid staff request for a file that isn't public (D342):

    GET /cspace-services/blobs/<blob CSID>                                         whether it exists, its workflow state
    GET /cspace-services/blobs/<blob CSID>/content                                 the original file
    GET /cspace-services/blobs/<blob CSID>/derivatives/<derivative>/content        a derivative

Media look up (design: Admin web app, Media look up; D139) reads the same Media record for what CollectionSpace says
now: whether it exists, its Blob, when it last changed and the museum's lookup fields.

One pooled HTTP session per museum per task, HTTP Basic with the museum's read-only service account (its password
read from Secrets Manager, never logged), timeouts, retries for transient failures only, and a cap on simultaneous
calls per museum per task. Any other fetch never names a Blob CSID: the Media service returns the record's current
file."""
from __future__ import annotations

import hashlib
import html
import logging
import re
import threading
import time
from collections.abc import Callable, Iterable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from enum import StrEnum
from typing import Any
from urllib.parse import quote

import httpx
from defusedxml import ElementTree

from ..logs import scrub

log = logging.getLogger("serena.cspace")
SERVICES = "/cspace-services"
TRANSIENT_STATUSES = frozenset({429, 502, 503, 504})
CHUNK = 64 * 1024
ANSWER_BYTES = 64 * 1024  # how much of an error answer is read, for its first line and fingerprint (MON-74)
FIRST_LINE_MAX = 300


class MediaState(StrEnum):
    EXISTS = "exists"
    GONE = "gone"  # 404: no such Media record
    DELETED = "deleted"  # soft-deleted: the Media service still returns it, so the light check must catch it


@dataclass(frozen=True)
class Answer:
    """What Serena keeps of an error answer from CollectionSpace (MON-74): its content type and length, its first line
    (markup stripped, scrubbed like every log line, at most FIRST_LINE_MAX characters) and a short fingerprint of what
    was read of it (at most ANSWER_BYTES), so matching errors can be counted without keeping their text. The rest
    isn't kept."""

    content_type: str
    length: int | None
    first_line: str
    fingerprint: str


_TAG = re.compile(r"<[^>]*>")
_TITLE = re.compile(r"<title[^>]*>(.*?)</title>", re.IGNORECASE | re.DOTALL)
_HIDDEN = re.compile(r"<(script|style)[^>]*>.*?</\1>", re.IGNORECASE | re.DOTALL)
_CONTROL = re.compile(r"[\x00-\x08\x0b-\x1f\x7f]")


def first_line(body: bytes, content_type: str) -> str:
    text = body.decode("utf-8", errors="replace")
    if "html" in content_type:
        title = _TITLE.search(text)
        text = title.group(1) if title else _HIDDEN.sub(" ", text)
    text = html.unescape(_TAG.sub("\n", text))
    line = next((" ".join(part.split()) for part in text.splitlines() if part.strip()), "")
    line = scrub(_CONTROL.sub("", line))
    return line if len(line) <= FIRST_LINE_MAX else line[:FIRST_LINE_MAX - 1] + "…"


def describe(headers: httpx.Headers, body: bytes) -> Answer:
    content_type = headers.get("content-type", "").strip()[:100]
    length = headers.get("content-length")
    return Answer(content_type, int(length) if length and length.isdigit() else len(body),
                  first_line(body[:ANSWER_BYTES], content_type.lower()),
                  hashlib.sha256(body[:ANSWER_BYTES]).hexdigest()[:8] if body else "")


class CSpaceError(Exception):
    """CollectionSpace answered with an error that isn't transient, or couldn't be asked. `answer`: what Serena keeps of
    the error answer, when there was one (MON-74)."""

    def __init__(self, detail: str, status: int | None = None, answer: Answer | None = None):
        super().__init__(detail)
        self.detail = detail
        self.status = status
        self.answer = answer


class CSpaceUnavailable(CSpaceError):
    """No answer, or a transient error, after the retries."""


@dataclass
class Fetched:
    """A file being fetched: read it with chunks(), while the call is open."""

    status: int
    content_type: str
    content_length: int | None
    response: httpx.Response

    def chunks(self) -> Iterator[bytes]:
        yield from self.response.iter_bytes(CHUNK)

    def answer(self) -> Answer:
        """For an error status: what Serena keeps of the answer, reading at most ANSWER_BYTES of it (MON-74)."""
        body = b""
        for chunk in self.response.iter_bytes(CHUNK):
            body += chunk
            if len(body) >= ANSWER_BYTES:
                break
        return describe(self.response.headers, body)


@dataclass(frozen=True)
class MediaRecord:
    """What Media look up shows of a Media record (D139, D140)."""

    state: MediaState
    blob_csid: str | None = None
    updated_at: str | None = None
    fields: tuple[tuple[str, str], ...] = ()  # (label, value), in the museum's order; "" when the field is empty
    identification_number: str | None = None  # media_common's identificationNumber: the page's heading (D153)


@dataclass(frozen=True)
class ListedMedia:
    """A Media record as a search lists it. `updated_at` and `title` may be missing."""

    csid: str
    blob_csid: str | None = None
    title: str | None = None
    updated_at: str | None = None
    deleted: bool = False


@dataclass(frozen=True)
class NumberSearch:
    """The Media records with an identification number: how many there are, and the first of them."""

    total: int
    records: tuple[ListedMedia, ...]


# The most simultaneous calls the recall form makes to one museum's CollectionSpace, within the client's own cap, so a
# big recall never holds back a visitor's image (MON-118).
ADMIN_CONCURRENCY = 2
# The same for staff requests (design: Internal images for signed-in staff). The two together never take every call: at
# least one is always left for the public.
STAFF_CONCURRENCY = 2
# More Media records than could reasonably name one Blob
MEDIA_OF_BLOB_MAX = 10
# How long a search by number waits for each answer: PAHMA QA's took 0.2 to 1.2 seconds (December 21, 2026).
SEARCH_TIMEOUT = 15.0

Credentials = Callable[[], tuple[str, str]]


class _Share:
    """Some of the museum's simultaneous calls, for work that isn't the public's: at most `most` at once, and within
    `together`, which every such share takes from. Taken before a slot, never after."""

    def __init__(self, most: int, together: threading.BoundedSemaphore):
        self._own = threading.BoundedSemaphore(most)
        self._together = together

    def __enter__(self) -> None:
        self._own.acquire()
        self._together.acquire()

    def __exit__(self, *error: object) -> None:
        self._together.release()
        self._own.release()


class CSpaceClient:
    def __init__(self, tenant: str, base_url: str, credentials: Credentials, http: httpx.Client, *,
                 concurrency: int = 4, retries: int = 2, sleep: Callable[[float], None] = time.sleep):
        self.tenant = tenant
        self.base = base_url.rstrip("/") + SERVICES
        self.credentials = credentials
        self.http = http
        self.slots = threading.BoundedSemaphore(concurrency)
        not_public = threading.BoundedSemaphore(max(concurrency - 1, 1))
        self.admin_slots = _Share(ADMIN_CONCURRENCY, not_public)
        self.staff_slots = _Share(STAFF_CONCURRENCY, not_public)
        self.retries = retries
        self.sleep = sleep

    def _send(self, path: str, *, stream: bool, shown: str | None = None, timeout: float | None = None,
              retries: int | None = None) -> httpx.Response:
        """GET, retrying transient failures with backoff. The caller holds a slot. `shown`: the path as logs and errors
        name it, when it holds something an admin typed."""
        shown = shown or path
        retries = self.retries if retries is None else retries
        username, password = self.credentials()
        auth = httpx.BasicAuth(username, password)
        options: dict[str, Any] = {} if timeout is None else {"timeout": timeout}
        request = self.http.build_request("GET", self.base + path, headers={"User-Agent": "serena"}, **options)
        for attempt in range(retries + 1):
            try:
                response = self.http.send(request, auth=auth, stream=stream)
            except httpx.TransportError as error:  # no connection, a timeout, a dropped connection
                failure = type(error).__name__
            else:
                if response.status_code not in TRANSIENT_STATUSES:
                    return response
                failure = str(response.status_code)
                response.close()
            if attempt < retries:
                self.sleep(0.5 * 2 ** attempt)
        log.warning("CollectionSpace unavailable", extra={"museum": self.tenant, "path": shown, "failure": failure,
                                                          "attempts": retries + 1})
        raise CSpaceUnavailable(f"GET {shown}: {failure} after {retries + 1} attempts")

    def media_state(self, media_csid: str) -> MediaState:
        """The light check (design: The steps, step 4): whether the Media record exists and isn't soft-deleted.
        Its blobCsid is never read."""
        return self._state(f"/media/{media_csid}")

    def blob_state(self, blob_csid: str) -> MediaState:
        """The light check for a file with no Media record, a placeholder image chosen by Blob CSID (D330) or an
        internal image (D342): the Blob exists and isn't soft-deleted."""
        return self._state(f"/blobs/{blob_csid}")

    def _state(self, path: str) -> MediaState:
        with self.slots:
            response = self._send(path, stream=False)
        if response.status_code == 404:
            return MediaState.GONE
        if response.status_code != 200:
            raise CSpaceError(f"GET {path} returned {response.status_code}", response.status_code,
                              describe(response.headers, response.content))
        try:
            root = ElementTree.fromstring(response.content)
        except ElementTree.ParseError as error:
            raise CSpaceError(f"GET {path}: the answer isn't XML") from error
        states = [el.text or "" for el in root.iter() if el.tag.rsplit("}", 1)[-1] == "workflowState"]
        if any("deleted" in state.lower() for state in states):  # deleted, locked_deleted, replicated_deleted
            return MediaState.DELETED
        return MediaState.EXISTS

    def media_blob(self, media_csid: str) -> tuple[MediaState, str | None]:
        """For the recall form and internal images: whether a Media record exists, and its Blob CSID (its blobCsid)."""
        path = f"/media/{media_csid}"
        with self.slots:
            response = self._send(path, stream=False)
        if response.status_code == 404:
            return MediaState.GONE, None
        if response.status_code != 200:
            raise CSpaceError(f"GET {path} returned {response.status_code}", response.status_code,
                              describe(response.headers, response.content))
        root = _xml(response.content, path)
        states = [el.text or "" for el in root.iter() if _local(el.tag) == "workflowState"]
        blob = next((el.text.strip() for el in root.iter() if _local(el.tag) == "blobCsid" and el.text), None)
        deleted = any("deleted" in state.lower() for state in states)
        return (MediaState.DELETED if deleted else MediaState.EXISTS), blob or None

    def media_record(self, media_csid: str, fields: Iterable[tuple[str, str, str]] = (), *,
                     timeout: float | None = None, retries: int | None = None) -> MediaRecord:
        """For Media look up: the Media record's state, Blob, last change and the given fields, each (part, field,
        label). A field with several values (a repeating field) shows them joined; a vocabulary term shows its
        display name."""
        path = f"/media/{media_csid}"
        with self.slots:
            response = self._send(path, stream=False, timeout=timeout, retries=retries)
        if response.status_code == 404:
            return MediaRecord(MediaState.GONE)
        if response.status_code != 200:
            raise CSpaceError(f"GET {path} returned {response.status_code}", response.status_code)
        root = _xml(response.content, path)
        states = [el.text or "" for el in root.iter() if _local(el.tag) == "workflowState"]
        blob = next((el.text.strip() for el in root.iter() if _local(el.tag) == "blobCsid" and el.text), None)
        updated = next((el.text.strip() for el in root.iter() if _local(el.tag) == "updatedAt" and el.text), None)
        number = next((el.text.strip() for section in root if _local(section.tag) == "media_common"
                       for el in section if _local(el.tag) == "identificationNumber" and el.text and el.text.strip()),
                      None)
        shown = []
        for part, name, label in fields:
            values = [_display(el.text) for section in root if _local(section.tag) == part
                      for el in section.iter() if _local(el.tag) == name and el.text and el.text.strip()]
            shown.append((label, ", ".join(values)))
        deleted = any("deleted" in state.lower() for state in states)
        return MediaRecord(MediaState.DELETED if deleted else MediaState.EXISTS, blob or None, updated, tuple(shown),
                           number)

    def blob_exists(self, blob_csid: str) -> bool:
        path = f"/blobs/{blob_csid}"
        with self.slots:
            response = self._send(path, stream=False)
        if response.status_code == 404:
            return False
        if response.status_code != 200:
            raise CSpaceError(f"GET {path} returned {response.status_code}", response.status_code)
        return True

    def media_of_blob(self, blob_csid: str) -> str | None:
        """The CSID of the Media record whose blobCsid is this Blob's, if any."""
        return next(iter(self.media_records_of_blob(blob_csid, 2)), None)

    def media_records_of_blob(self, blob_csid: str, most: int = MEDIA_OF_BLOB_MAX) -> list[str]:
        """The CSIDs of the Media records whose blobCsid is this Blob's, soft-deleted ones included."""
        query = quote(f'media_common:blobCsid="{blob_csid}"', safe="")
        path = f"/media?as={query}&pgSz={most}"
        with self.slots:
            response = self._send(path, stream=False)
        if response.status_code != 200:
            raise CSpaceError(f"GET /media (search by blobCsid) returned {response.status_code}",
                              response.status_code, describe(response.headers, response.content))
        root = _xml(response.content, "/media (search)")
        found = [next((el.text.strip() for el in item if _local(el.tag) == "csid" and el.text), "")
                 for item in root.iter() if _local(item.tag) == "list-item"]
        return [csid for csid in found if csid]

    def media_with_number(self, number: str, *, most: int, live_only: bool = False, timeout: float = SEARCH_TIMEOUT,
                          retries: int | None = None) -> NumberSearch:
        """The Media records whose identification number is exactly this one (case-sensitive), at most `most` of them,
        and how many there are in all. Soft-deleted ones are included, marked, unless `live_only`. The caller has
        refused a number with a double quotation mark or a backslash, which would change what the search looks for."""
        if '"' in number or "\\" in number:
            raise ValueError("a number that can't be searched for")
        shown = "/media (search by identificationNumber)"
        query = quote(f'media_common:identificationNumber="{number}"', safe="")
        path = f"/media?as={query}&pgSz={most}" + ("&wf_deleted=false" if live_only else "")
        with self.slots:
            response = self._send(path, stream=False, shown=shown, timeout=timeout, retries=retries)
        if response.status_code != 200:
            raise CSpaceError(f"GET {shown} returned {response.status_code}", response.status_code)
        root = _xml(response.content, shown)
        total = next((el.text.strip() for el in root.iter() if _local(el.tag) == "totalItems" and el.text), "")
        if not total.isdigit():
            raise CSpaceError(f"GET {shown}: the answer isn't a list")
        found = []
        for item in root.iter():
            if _local(item.tag) != "list-item":
                continue
            fields = {_local(el.tag): el.text.strip() for el in item if el.text and el.text.strip()}
            if "csid" in fields:
                found.append(ListedMedia(fields["csid"], fields.get("blobCsid"), fields.get("title"),
                                         fields.get("updatedAt"),
                                         "deleted" in fields.get("workflowState", "").lower()))
        return NumberSearch(int(total), tuple(found[:most]))

    @contextmanager
    def fetch(self, media_csid: str, derivative: str | None) -> Iterator[Fetched]:
        """The Media record's current file: the original (derivative None) or a derivative. Holds a slot while the
        file is read. The caller checks the status and content type."""
        with self._file(f"/media/{media_csid}/blob/{_tail(derivative)}") as fetched:
            yield fetched

    @contextmanager
    def fetch_blob(self, blob_csid: str, derivative: str | None) -> Iterator[Fetched]:
        """A Blob's file, as fetch(): for a file with no Media record only (blob_state)."""
        with self._file(f"/blobs/{blob_csid}/{_tail(derivative)}") as fetched:
            yield fetched

    @contextmanager
    def _file(self, path: str) -> Iterator[Fetched]:
        with self.slots:
            response = self._send(path, stream=True)
            try:
                length = response.headers.get("content-length")
                yield Fetched(response.status_code,
                              response.headers.get("content-type", "").split(";")[0].strip().lower(),
                              int(length) if length and length.isdigit() else None, response)
            finally:
                response.close()


def _tail(derivative: str | None) -> str:
    return f"derivatives/{derivative}/content" if derivative else "content"


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


_TERM = re.compile(r"^urn:cspace:.*'(.*)'$", re.DOTALL)


def _display(text: str) -> str:
    """A field's value as people read it: a vocabulary term's refName shows as its display name, a boolean as Yes or
    No."""
    text = text.strip()
    found = _TERM.match(text)
    if found:
        return found.group(1)
    return {"true": "Yes", "false": "No"}.get(text.lower(), text)


def _xml(content: bytes, path: str) -> Any:
    try:
        return ElementTree.fromstring(content)
    except ElementTree.ParseError as error:
        raise CSpaceError(f"GET {path}: the answer isn't XML") from error
