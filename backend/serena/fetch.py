"""Fetching a file on a cache miss (design: The steps, steps 4 and 5; Image fetch).

The light check first (the Media record exists and isn't soft-deleted), then the file through the Media service,
written to local disk while it's hashed and counted, checked for its kind, uploaded to objects/<sha256> in the
museum's bucket if it isn't there already, and indexed. Within a task, simultaneous requests for the same file wait on
one fetch. A failure that would repeat is remembered for a while, so CollectionSpace isn't asked again and again."""
from __future__ import annotations

import hashlib
import logging
import os
import shutil
import tempfile
import threading
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from typing import Any

import httpx
import pyvips
from botocore.exceptions import ClientError

from . import cache_index, fetch_failures
from .cspace.client import Answer, CSpaceError, CSpaceUnavailable, MediaState
from .cspace.clients import CSpaceClients
from .museum import Museum
from .museum_settings import MuseumSettings
from .store import ServabilityRecord, Store
from .unserved import Reason

log = logging.getLogger("serena.fetch")

MB = 1024 * 1024
# No image/jp2: the bundled libvips can't decode JPEG 2000, so it couldn't be checked (decided with D49, October 10).
IMAGE_TYPES = frozenset({"image/jpeg", "image/png", "image/tiff", "image/gif", "image/webp"})
# The content types each kind allows (design: Kinds; decided October 10, 2026). A new type is a small code change.
ALLOWED_TYPES: dict[str, frozenset[str]] = {
    "image": IMAGE_TYPES,
    "card": IMAGE_TYPES,
    "3D": frozenset({"model/x3d+xml", "model/x3d-vrml", "model/gltf-binary", "model/gltf+json", "model/obj",
                     "model/stl", "model/vnd.collada+xml", "model/ply"}),
    "pdf": frozenset({"application/pdf"}),
    # MP3, M4A and AAC, and WAV under its usual names: formats browsers play (decided December 7, 2026, MON-60).
    "audio": frozenset({"audio/mpeg", "audio/mp4", "audio/x-m4a", "audio/aac", "audio/wav", "audio/x-wav",
                        "audio/wave"}),
}
PDF_MARKER, PDF_MARKER_WITHIN = b"%PDF-", 1024  # where PDF readers look for it
# Failures that would repeat if asked again at once. Not CollectionSpace being unavailable, or a full disk.
REMEMBERED = frozenset({Reason.MEDIA_GONE, Reason.MEDIA_DELETED, Reason.NO_FILE, Reason.CSPACE_REFUSED,
                        Reason.CSPACE_ERROR, Reason.WRONG_CONTENT_TYPE, Reason.TOO_LARGE, Reason.NOT_DECODABLE})


Details = dict[str, Any]
STEPS = {"the light check": "record", "the fetch": "file"}


def _refusal(step: str, status: int | None, context: dict[str, Any], *, answer: Answer | None = None,
             seconds: float | None = None, media_csid: str | None = None, at: str = "",
             details: Details | None = None) -> Reason:
    """CollectionSpace's unexpected answer to the light check or the fetch. 401 or 403, or none Serena can read (no
    account, an answer that isn't XML): Serena's account or configuration, `cspace_refused`. Any other status, a 500
    included: an error for that record or file, `cspace_error` (in UC Berkeley's QA, usually a file not in its
    storage).

    For a cspace error, `details` gets what the request's "unserved" line carries for the admin app's cspace error
    dialog (MON-74): which call failed, the status, how long CollectionSpace took, what Serena keeps of its answer,
    the Media CSID and when it failed."""
    if status is None or status in (401, 403):
        log.warning(f"CollectionSpace refused {step}", extra={**context, "status": status})
        return Reason.CSPACE_REFUSED
    found: Details = {"cspace_step": STEPS[step], "cspace_status": status, "media": media_csid, "failed_at": at}
    if seconds is not None:
        found["cspace_seconds"] = round(seconds, 3)
    if answer is not None:
        found.update(cspace_type=answer.content_type, cspace_length=answer.length,
                     cspace_first_line=answer.first_line, cspace_print=answer.fingerprint)
    log.warning(f"CollectionSpace answered {step} with an error", extra={**context, **found})
    if details is not None:
        details.update(found)
    return Reason.CSPACE_ERROR


class _KeyedLocks:
    """One lock per key, dropped once nobody holds or waits on it."""

    def __init__(self) -> None:
        self._guard = threading.Lock()
        self._locks: dict[str, tuple[threading.Lock, int]] = {}

    @contextmanager
    def hold(self, key: str) -> Iterator[bool]:
        """Yields True if another request was already fetching this key (this one waited)."""
        with self._guard:
            lock, users = self._locks.get(key, (threading.Lock(), 0))
            self._locks[key] = (lock, users + 1)
        waited = not lock.acquire(blocking=False)
        if waited:
            lock.acquire()
        try:
            yield waited
        finally:
            lock.release()
            with self._guard:
                lock, users = self._locks[key]
                if users == 1:
                    del self._locks[key]
                else:
                    self._locks[key] = (lock, users - 1)


def decodes(path: str) -> bool:
    """Whether the whole image decodes. libvips reads it sequentially, so a large TIFF needs little memory."""
    try:
        image = pyvips.Image.new_from_file(path, access="sequential", fail=True)
        image.avg()  # forces every pixel to be decoded
    except pyvips.Error:
        return False
    return True


def is_pdf(path: str) -> bool:
    with open(path, "rb") as file:
        return PDF_MARKER in file.read(PDF_MARKER_WITHIN)


class Fetcher:
    def __init__(self, clients: CSpaceClients, s3: Any, buckets: dict[str, str], museum_settings: MuseumSettings,
                 store: Store, *, fetch_dir: str | None = None, free_margin_mb: int = 1024,
                 failure_seconds: float = 600.0, max_seconds: float = 600.0,
                 clock: Callable[[], float] = time.monotonic,
                 disk_free: Callable[[str], int] | None = None,
                 now: Callable[[], datetime] = lambda: datetime.now(UTC)):
        self.clients = clients
        self.s3 = s3
        self.buckets = buckets
        self.museum_settings = museum_settings
        self.store = store
        self.fetch_dir = fetch_dir or tempfile.gettempdir()
        self.free_margin = free_margin_mb * MB
        self.failure_seconds = failure_seconds
        self.max_seconds = max_seconds  # the longest one fetch may run, start to end (MON-35)
        self.clock = clock
        self.disk_free = disk_free or (lambda path: shutil.disk_usage(path).free)
        self.now = now  # the time a remembered failure is written with, for Media look up (MON-64)
        self._locks = _KeyedLocks()
        # A remembered failure: its reason, until when (this task's clock), and, for a cspace error, its details
        self._failures: dict[str, tuple[Reason, float, Details]] = {}
        self._failures_guard = threading.Lock()

    def get(self, museum: Museum, record: ServabilityRecord, derivative: str | None,
            details: Details | None = None) -> cache_index.Entry | Reason:
        """The cache entry for a servable Blob that missed, fetched and stored now, or the reason it can't be. For a
        cspace error, `details` (when given) gets what the request's "unserved" line carries (MON-74); one answered
        from a remembered failure gets that failure's, with `remembered`."""
        index_key = cache_index.key(museum.key, record.blob_csid, derivative)
        with self._locks.hold(index_key) as waited:
            if waited:  # another request fetched it (or failed) while this one waited
                entry = cache_index.lookup(self.store, museum.key, record.blob_csid, derivative)
                if entry is not None:
                    return entry
            remembered = self._remembered(index_key)
            if remembered is not None:
                if details is not None and remembered[1]:
                    details.update(remembered[1], remembered=True)
                return remembered[0]
            found: Details = {}
            result = self._fetch(museum, record, derivative, details=found)
            if details is not None:
                details.update(found)
            if isinstance(result, Reason) and result in REMEMBERED:
                with self._failures_guard:
                    self._failures[index_key] = (result, self.clock() + self.failure_seconds, found)
                fetch_failures.record(self.store, museum.key, record.blob_csid, derivative, result, self.now(),
                                      self.failure_seconds)
            return result

    def fetch_all(self, museum: Museum, record: ServabilityRecord,
                  sizes: list[str | None]) -> dict[str | None, cache_index.Entry] | tuple[str | None, Reason]:
        """Every size of a file fetched again now, indexed only if all of them pass (the placeholder image, when an
        admin names its Media record: D172). Returns the entries, or the first size that failed and why. The old copies
        stay in S3; nothing is deleted."""
        entries: dict[str | None, cache_index.Entry] = {}
        for size in sizes:
            with self._locks.hold(cache_index.key(museum.key, record.blob_csid, size)):
                result = self._fetch(museum, record, size, index=False)
            if isinstance(result, Reason):
                return size, result
            entries[size] = result
        for size, entry in entries.items():
            cache_index.record(self.store, museum.key, record.blob_csid, size, entry)
            with self._failures_guard:
                self._failures.pop(cache_index.key(museum.key, record.blob_csid, size), None)
        return entries

    def _remembered(self, index_key: str) -> tuple[Reason, Details] | None:
        with self._failures_guard:
            found = self._failures.get(index_key)
            if found is None:
                return None
            if self.clock() >= found[1]:
                del self._failures[index_key]
                return None
            return found[0], found[2]

    def _fetch(self, museum: Museum, record: ServabilityRecord, derivative: str | None,
               index: bool = True, details: Details | None = None) -> cache_index.Entry | Reason:
        tenant, kind = museum.key, record.kind
        context = {"museum": tenant, "blob": record.blob_csid, "derivative": derivative or cache_index.ORIGINAL}
        if record.media_csid is None:
            log.warning("a servable Blob without a Media CSID", extra=context)
            return Reason.MEDIA_GONE
        asked = time.monotonic()
        try:
            client = self.clients.get(tenant)
            state = client.media_state(record.media_csid)
        except CSpaceUnavailable:
            return Reason.CSPACE_UNAVAILABLE
        except CSpaceError as error:
            return _refusal("the light check", error.status, context, answer=error.answer,
                            seconds=time.monotonic() - asked if error.status else None,
                            media_csid=record.media_csid, at=self._stamp(), details=details)
        if state is MediaState.GONE:
            return Reason.MEDIA_GONE
        if state is MediaState.DELETED:
            return Reason.MEDIA_DELETED

        limit = self.museum_settings.get(museum).size_limit_mb[kind] * MB  # type: ignore[index]
        if self.disk_free(self.fetch_dir) < limit + self.free_margin:
            log.warning("not enough local disk to fetch", extra=context)
            return Reason.FETCH_BUSY

        started = time.monotonic()
        handle, path = tempfile.mkstemp(prefix="fetch-", dir=self.fetch_dir)
        try:
            with os.fdopen(handle, "wb") as out:
                result = self._download(client, record.media_csid, derivative, kind, limit, out, context, details)
            if isinstance(result, Reason):
                return result
            sha256, size, content_type = result
            if kind == "pdf" and not is_pdf(path):
                log.info("refused: not a PDF", extra=context)
                return Reason.WRONG_CONTENT_TYPE
            if kind in ("image", "card") and not decodes(path):
                log.info("refused: the image doesn't decode", extra={**context, "content_type": content_type})
                return Reason.NOT_DECODABLE
            self._upload(tenant, path, sha256, content_type, context)
            entry = cache_index.Entry(sha256, content_type, size,
                                      datetime.now(UTC).strftime(cache_index.STAMP))
            if index:
                cache_index.record(self.store, tenant, record.blob_csid, derivative, entry)
            log.info("fetched", extra={**context, "kind": kind, "size": size,
                                       "seconds": round(time.monotonic() - started, 3)})
            return entry
        finally:
            os.unlink(path)

    def _stamp(self) -> str:
        return self.now().strftime(cache_index.STAMP)

    def _download(self, client: Any, media_csid: str, derivative: str | None, kind: str, limit: int, out: Any,
                  context: dict[str, Any], details: Details | None = None) -> tuple[str, int, str] | Reason:
        """Streams the file to `out`, hashing and counting it. Returns (sha256, size, content type) or a reason.

        The read timeout counts only the wait between bytes, so a file that arrives slowly but steadily is stopped
        once the fetch has run `max_seconds` (MON-35): `cspace_unavailable`, not remembered, so the next request
        tries again. The caller removes what was written."""
        asked = time.monotonic()
        deadline = self.clock() + self.max_seconds
        try:
            with client.fetch(media_csid, derivative) as fetched:
                if fetched.status == 404:
                    return Reason.NO_FILE
                if fetched.status != 200:
                    seconds = time.monotonic() - asked
                    answer = None
                    if fetched.status not in (401, 403):
                        try:
                            answer = fetched.answer()
                        except httpx.HTTPError:  # the error answer broke off: the status is enough
                            answer = None
                    return _refusal("the fetch", fetched.status, context, answer=answer, seconds=seconds,
                                    media_csid=media_csid, at=self._stamp(), details=details)
                if fetched.content_type not in ALLOWED_TYPES[kind]:
                    log.info("refused: content type", extra={**context, "content_type": fetched.content_type})
                    return Reason.WRONG_CONTENT_TYPE
                if fetched.content_length is not None and fetched.content_length > limit:
                    log.info("refused: too large", extra={**context, "size": fetched.content_length})
                    return Reason.TOO_LARGE
                digest, size = hashlib.sha256(), 0
                for chunk in fetched.chunks():
                    if self.clock() > deadline:
                        log.warning("refused: too slow", extra={**context, "size": size,
                                                                "seconds": round(time.monotonic() - asked, 3)})
                        return Reason.CSPACE_UNAVAILABLE
                    size += len(chunk)
                    if size > limit:
                        log.info("refused: too large", extra={**context, "size": f">{limit}"})
                        return Reason.TOO_LARGE
                    digest.update(chunk)
                    out.write(chunk)
                return digest.hexdigest(), size, fetched.content_type
        except CSpaceUnavailable:
            return Reason.CSPACE_UNAVAILABLE
        except httpx.HTTPError as error:  # the connection dropped or stalled part-way through the file
            log.warning("the fetch broke off", extra={**context, "error": type(error).__name__})
            return Reason.CSPACE_UNAVAILABLE

    def _upload(self, tenant: str, path: str, sha256: str, content_type: str, context: dict[str, Any]) -> None:
        """objects/<sha256>, unless it's there already (the same bytes, fetched for another Blob or by another task)."""
        bucket, key = self.buckets[tenant], f"objects/{sha256}"
        try:
            self.s3.head_object(Bucket=bucket, Key=key)
        except ClientError as error:
            if error.response.get("Error", {}).get("Code") not in ("404", "NoSuchKey", "NotFound"):
                raise
        else:
            log.info("already stored", extra=context)
            return
        # upload_file switches to a multipart upload for large files. The bucket's default encryption applies.
        self.s3.upload_file(path, bucket, key, ExtraArgs={"ContentType": content_type})
