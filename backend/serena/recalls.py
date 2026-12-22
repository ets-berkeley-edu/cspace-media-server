"""Recalls (design: Recalls; decided October 12, 2026, D116 to D120, D128 to D131).

An admin recalls Media records at once, given as Media or Blob CSIDs, until CollectionSpace and a later refresh
catch up. Serena finds each CSID in its servability table first and asks CollectionSpace only about the CSIDs the
table doesn't know. A recall is stored by Media CSID, with the Blob (or Blobs) it had.

An admin may also give a Media record's identification number (MON-118). Only CollectionSpace knows the numbers, and
several Media records may share one, so the admin chooses among them in the preview, and confirming searches again: if
CollectionSpace changed since the preview, nothing is recalled and the admin gets a new preview.

Only a successful servability update ends a recall (D119): one whose refresh date is after the day the recall was
made (Pacific), when its servable list no longer has any of the recall's Blobs as public. If it still has one as
public, the recall stays, the refresh is noted on it, and Serena raises an alert. The one admin action that ends a
recall is Release, and only on a recall a refresh kept."""
from __future__ import annotations

import logging
import re
import threading
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from . import paths, tables
from .alerts import Alert, Alerts, Kind
from .audit import Action, Audit
from .csid import is_csid
from .cspace.client import ADMIN_CONCURRENCY, CSpaceClient, CSpaceError, CSpaceUnavailable, ListedMedia, MediaState
from .cspace.clients import CSpaceClients
from .museum import SERVED_KINDS, Museum
from .refreshes import PACIFIC
from .store import Recall, ServabilityRecord, Store

log = logging.getLogger("serena.recalls")

MAX_IN_BOX = 12  # the form's box (D116); more come as a file
MAX_IN_FILE = 1000  # D128
# Of the records an admin gives by CSID, identification numbers are read for at most this many of one recall (one or two
# CollectionSpace calls each); the rest show their Media CSID. A recall of more is a rare, bulk one.
MAX_NUMBERS = 100
MAX_NUMBERS_GIVEN = 100  # identification numbers in one recall, each searched for (MON-118)
MAX_SHARED = 50  # the Media records one number may have for the admin to choose among
NUMBER_MAX = 100  # characters; PAHMA QA's longest is 69
MAX_FAILURES = 3  # numbers CollectionSpace doesn't answer for before the rest aren't asked about
QUICK = 5.0  # seconds for each of the calls that only add a record's number to the preview
_SEPARATORS = re.compile(r"[\s,]+")
_LINES = re.compile(r"\r?\n|\t")  # a tab separates too: a row copied from a spreadsheet
_PATH = re.compile(r"(?i)^/|^[a-z][a-z0-9+.-]*://|(?:^|/)(?:imageserver|blobs|media)/|\b(?:linked_pdf|inline_pdf)(?::|%3A)")
_CONTROL = re.compile(r"[\x00-\x1f\x7f-\x9f]")


def is_path(entry: str) -> bool:
    """A file's path or URL, not an identification number, which can have slashes in it too."""
    return _PATH.search(entry) is not None


def parse(text: str) -> list[str]:
    """The entries in a box or a file, each once, in order; blank lines ignored. A line with a CSID or a path in it may
    hold several, separated by commas or spaces. Any other line is one identification number, whole and as typed but
    for the spaces at its ends, since a number can have commas and spaces in it (`4-8454, 4-9029`)."""
    seen: dict[str, None] = {}
    for line in _LINES.split(text):
        parts = [part for part in _SEPARATORS.split(line) if part]
        whole = line.strip()
        for entry in parts if any(is_csid(part) or is_path(part) for part in parts) else [whole] if whole else []:
            seen.setdefault(entry, None)
    if len(seen) > MAX_IN_FILE:
        raise ValueError(f"at most {MAX_IN_FILE:,} Media records at a time")
    if sum(_is_number(entry) and _refused(entry) is None for entry in seen) > MAX_NUMBERS_GIVEN:
        raise ValueError(f"more than {MAX_NUMBERS_GIVEN} identification numbers: give Media CSIDs for the rest, or "
                         "recall them in parts")
    return list(seen)


def _is_number(entry: str) -> bool:
    return not is_csid(entry) and not is_path(entry)


def _refused(entry: str) -> str | None:
    """Why an entry isn't searched for as an identification number, if it isn't: it may be personal data pasted by
    mistake, which mustn't reach CollectionSpace or a log, or change what the search looks for."""
    if "@" in entry:
        return "email"
    if len(entry) > NUMBER_MAX:
        return "too_long"
    if _CONTROL.search(entry):
        return "control"
    if '"' in entry or "\\" in entry:
        return "unsearchable"
    return None


@dataclass
class Found:
    """A Media record to recall, and how it was found."""
    media_csid: str
    blob_csids: list[str] = field(default_factory=list)
    kind: str | None = None
    served_today: bool = False
    recalled: bool = False
    source: str = "serena"  # "serena": its servability table; "collectionspace": a file Serena doesn't serve today
    entered: list[str] = field(default_factory=list)  # what the admin gave for it
    # Its identification number, and how many of the museum's Media records have it (soft-deleted ones aside).
    # number_read is false when CollectionSpace wasn't asked or didn't answer, to tell "none" from "not read".
    identification_number: str | None = None
    number_matches: int | None = None
    number_read: bool = False
    given_number: str | None = None  # the identification number the admin gave for it, if any


@dataclass
class Choice:
    """One of the Media records that share a number the admin gave."""
    media_csid: str
    blob_csids: list[str]
    title: str | None
    updated_at: str | None
    kind: str | None = None
    served_today: bool = False
    recalled: bool = False
    in_list: bool = False  # already in the list to recall, by its CSID


@dataclass
class Shared:
    number: str
    records: list[Choice]
    matches: int  # not counting soft-deleted ones, though one Serena may still serve is listed


@dataclass
class NotFound:
    csid: str  # as the admin gave it; a path as paths.log_path() shows it
    why: str  # one of WHY's
    message: str = ""  # its own reason (another museum's path, say); otherwise WHY's
    count: int | None = None  # too_many: how many Media records have the number


WHY = {
    "not_found": "Not found: neither Serena nor CollectionSpace knows it as a Media record or a Blob.",
    "collectionspace_unreachable": "Not known to Serena, and CollectionSpace can't be reached: not served today. "
                                   "Try again later.",
    "placeholder": "The museum's placeholder image: it has no Media record to recall.",
    "path": "No valid Blob or Media CSID in this path.",
    # An identification number's (MON-118):
    "number_not_found": "Not found: no Media record has this identification number.",
    "no_file": "Its Media record has no file: nothing to recall.",
    "too_many": "Too many Media records have this identification number.",
    "number_unanswered": "CollectionSpace didn't answer, so this number wasn't looked up. Try again, or give the Media "
                         "CSID.",
    "number_unreachable": "CollectionSpace can't be reached, and only it knows identification numbers. Give the Media "
                          "or Blob CSID instead, or try again later.",
    "number_no_access": "CollectionSpace refused Serena's account, so numbers can't be looked up. Tell the team.",
    "number_failed": "CollectionSpace couldn't search for this number. Give the Media CSID.",
    "email": "Looks like an email address: not searched.",
    "too_long": "Too long for an identification number: not searched.",
    "control": "Has a control character: not searched.",
    "unsearchable": "Give the Media CSID: Serena can't search for this number.",
}
# The same, short, for the audit log's `recall not recalled` entry.
AUDIT_WHY = {
    "not_found": "not found", "number_not_found": "not found", "placeholder": "the placeholder image",
    "no_file": "no file",
    "collectionspace_unreachable": "CollectionSpace unreachable", "number_unreachable": "CollectionSpace unreachable",
    "number_unanswered": "CollectionSpace didn't answer",
    "number_no_access": "CollectionSpace refused Serena's account",
    "number_failed": "CollectionSpace couldn't search for it",
}
# Refused before any search: the audit log says what kind of entry it was, never what was typed.
NOT_KEPT = {
    "email": "An entry that looks like an email address",
    "too_long": "An entry too long for an identification number",
    "control": "An entry with a control character",
    "unsearchable": "An entry with a character Serena can't search for",
    "path": "A path or URL without a valid CSID",
}


@dataclass
class Searched:
    """What a search for one identification number found: its records, or why there are none to recall."""
    records: list[ListedMedia] = field(default_factory=list)
    matches: int = 0
    why: str | None = None

    @property
    def failed(self) -> bool:
        """CollectionSpace didn't say, rather than saying there's none."""
        return self.why in ("number_unanswered", "number_unreachable", "number_no_access", "number_failed")

    @property
    def csids(self) -> set[str]:
        """The Media records the preview shows for the number."""
        return set() if self.why else {r.csid for r in self.records}


@dataclass
class Summary:
    records: list[Found]
    not_found: list[NotFound]
    shared: list[Shared] = field(default_factory=list)
    searched: dict[str, Searched] = field(default_factory=dict)  # each number searched for, for confirming

    def json(self) -> dict[str, Any]:
        return {"records": [vars(r) for r in self.records],
                "not_found": [{"csid": n.csid, "why": n.why, "message": n.message or WHY[n.why]}
                              for n in self.not_found],
                "shared": [{"number": s.number, "matches": s.matches, "records": [vars(r) for r in s.records]}
                           for s in self.shared]}


def _servable(museum: Museum, record: ServabilityRecord) -> bool:
    if record.kind not in SERVED_KINDS:
        return False
    return record.access == "public" or (record.access == "restricted" and record.kind in museum.signed_access_kinds)


def rows_of_media(store: Store, tenant: str, media_csid: str) -> list[ServabilityRecord]:
    """The servability rows of a Media record, through the by_media index."""
    page = store.client.query(TableName=store.table(tables.SERVABILITY), IndexName="by_media",
                              KeyConditionExpression="media_key = :m",
                              ExpressionAttributeValues={":m": {"S": f"{tenant}#{media_csid}"}})
    found = []
    for item in page["Items"]:
        blob = item["pk"]["S"].partition("#")[2]
        found.append(ServabilityRecord(tenant, blob, media_csid, item["kind"]["S"], item["access"]["S"]))
    return found


def identify(museum: Museum, entries: list[str], store: Store, cspace: CSpaceClients | None,
             museums: dict[str, Museum] | None = None) -> Summary:
    """Each entry as a Media record to recall (D116, D117). A CSID: Serena's table first, CollectionSpace for the rest.
    An identification number (MON-118): CollectionSpace, which may have several records with it to choose among. A path
    or URL stands for the CSID in it (Richard, October 14, 2026): a Blob path its Blob CSID, a /media/ path its Media
    CSID, with the same forgiving rules as Media look up; "You gave" shows the path, without any PDF link suffix."""
    tenant = museum.key
    records: dict[str, Found] = {}
    not_found: list[NotFound] = []
    unknown: list[tuple[str, str]] = []  # (CSID, as the admin gave it)
    numbers: list[str] = []
    place: dict[str, int] = {}  # where in the list each entry was given, as `entered` and `not_found` show it

    def add(media: str, blobs: list[str], entered: str, source: str = "serena") -> Found:
        found = records.setdefault(media, Found(media, source=source))
        for blob in blobs:
            if blob not in found.blob_csids:
                found.blob_csids.append(blob)
        if entered not in found.entered:
            found.entered.append(entered)
        return found

    for n, token in enumerate(entries):
        csid = entered = token
        if not is_path(token):
            place[token] = n
        if is_path(token):
            path = paths.given(museum, museums or {museum.key: museum}, token, "recalling")
            place.setdefault(path.shown, n)
            named = path.csid
            if path.problem is not None or named is None:
                not_found.append(NotFound(path.shown, "path", path.problem or ""))
                continue
            csid, entered = named[1], path.shown
        elif not is_csid(csid):
            refused = _refused(token)
            if refused is not None:
                not_found.append(NotFound(token[:paths.LOG_PATH_MAX], refused))
                place.setdefault(token[:paths.LOG_PATH_MAX], n)
            else:
                numbers.append(token)
            continue
        record = store.servability(tenant, csid)
        if csid == museum.placeholder_blob_csid or (record is not None and record.media_csid is None):
            not_found.append(NotFound(entered, "placeholder"))
            continue
        if record is not None and record.media_csid is not None:
            add(record.media_csid, [csid], entered)
            continue
        rows = rows_of_media(store, tenant, csid)
        if rows:
            add(csid, [r.blob_csid for r in rows], entered)
        else:
            unknown.append((csid, entered))

    if unknown:
        asked = list(dict.fromkeys(c for c, _ in unknown))
        answers = dict(zip(asked, _ask_collectionspace(tenant, asked, cspace), strict=True))
        for csid, entered in unknown:
            answer = answers[csid]
            if isinstance(answer, NotFound):
                not_found.append(NotFound(entered, answer.why))
            else:
                media, blob = answer
                add(media, [blob] if blob else [], entered, "collectionspace")

    searched = _search(tenant, numbers, store, cspace)
    shared: list[Shared] = []
    for number in numbers:
        result = searched[number]
        if result.why is not None:
            not_found.append(NotFound(number, result.why, _number_message(number, result), result.matches or None))
        elif len(result.records) > 1:
            shared.append(Shared(number, [Choice(r.csid, _blobs(store, tenant, r), r.title, r.updated_at)
                                          for r in result.records], result.matches))
        else:
            (one,) = result.records
            blobs = _blobs(store, tenant, one)
            if not blobs:
                result.why = "no_file"
                not_found.append(NotFound(number, "no_file"))
                continue
            _by_number(add(one.csid, blobs, number, "collectionspace"), number, result.matches)

    for found in records.values():
        _describe(museum, store, found)
    for choices in shared:
        for choice in choices.records:
            _describe(museum, store, choice)
            choice.in_list = choice.media_csid in records
        # The ones Serena serves today first, then the most recently changed.
        choices.records.sort(key=lambda c: c.updated_at or "", reverse=True)
        choices.records.sort(key=lambda c: not c.served_today)
    not_found.sort(key=lambda n: place.get(n.csid, len(entries)))
    return Summary(sorted(records.values(), key=lambda r: min(place.get(e, len(entries)) for e in r.entered)),
                   not_found, shared, searched)


def _by_number(found: Found, number: str, matches: int) -> None:
    found.identification_number = found.given_number = number
    found.number_matches, found.number_read = matches, True


def _describe(museum: Museum, store: Store, record: Found | Choice) -> None:
    """Its kind, whether it's recalled, and whether Serena serves it today."""
    rows = [r for r in (store.servability(museum.key, b) for b in record.blob_csids) if r is not None]
    if not rows:
        rows = rows_of_media(store, museum.key, record.media_csid)
    record.kind = rows[0].kind if rows else None
    if rows and isinstance(record, Found):
        record.source = "serena"
    record.recalled = store.recall(museum.key, record.media_csid) is not None
    record.served_today = not record.recalled and any(_servable(museum, r) for r in rows)


def _blobs(store: Store, tenant: str, record: ListedMedia) -> list[str]:
    """The Blobs a record found by number has: those Serena's table lists for it (what may be served today), then
    CollectionSpace's, when it's another."""
    listed = [r.blob_csid for r in rows_of_media(store, tenant, record.csid)]
    return listed + ([record.blob_csid] if record.blob_csid and record.blob_csid not in listed else [])


def _number_message(number: str, result: Searched) -> str:
    if result.why == "too_many":
        return (f"{result.matches:,} Media records have this identification number: too many to choose from here (at "
                f"most {MAX_SHARED}). Find the ones you mean in CollectionSpace, and give their Media CSIDs.")
    if result.why == "number_not_found":
        message = WHY["number_not_found"]
        if _SEPARATORS.search(number):
            message += " It's matched whole: if this line is more than one number, put each on its own line."
        if any(c.isalpha() for c in number):
            message += " Letters must be in the same case as in CollectionSpace."
        return message
    return ""


def _search(tenant: str, numbers: list[str], store: Store, cspace: CSpaceClients | None) -> dict[str, Searched]:
    """Each number's Media records, one search each. The first is searched for alone: when CollectionSpace doesn't
    answer it, the others aren't asked about; nor are the rest once MAX_FAILURES have gone unanswered, so an outage
    doesn't hold the admin up. The numbers themselves are never logged."""
    if not numbers:
        return {}
    unreachable = {n: Searched(why="number_unreachable") for n in numbers}
    if cspace is None:
        return unreachable
    try:
        client = cspace.get(tenant)
    except CSpaceError:
        return unreachable
    started = time.monotonic()
    failures = 0
    lock = threading.Lock()

    def one(number: str) -> Searched:
        nonlocal failures
        with client.admin_slots:
            if failures >= MAX_FAILURES:
                return Searched(why="number_unanswered")
            try:
                return _find(tenant, number, store, client)
            except CSpaceUnavailable:
                with lock:
                    failures += 1
                return Searched(why="number_unanswered")
            except CSpaceError as error:
                log.warning("CollectionSpace couldn't search by identification number",
                            extra={"museum": tenant, "error": type(error).__name__, "status": error.status})
                return Searched(why="number_no_access" if error.status in (401, 403) else "number_failed")

    first = one(numbers[0])
    if first.why == "number_unanswered":
        results = unreachable
    else:
        with ThreadPoolExecutor(max_workers=ADMIN_CONCURRENCY) as pool:
            results = dict(zip(numbers, [first, *pool.map(one, numbers[1:])], strict=True))
    found = [r for r in results.values() if r.why is None]
    log.info("searched by identification number", extra={
        "museum": tenant, "numbers": len(numbers), "found_once": sum(len(r.records) == 1 for r in found),
        "shared": sum(len(r.records) > 1 for r in found),
        "too_many": sum(r.why == "too_many" for r in results.values()),
        "not_found": sum(r.why == "number_not_found" for r in results.values()),
        "failed": sum(r.failed for r in results.values()), "seconds": round(time.monotonic() - started, 2)})
    return results


def _find(tenant: str, number: str, store: Store, client: CSpaceClient) -> Searched:
    """One number's Media records. A soft-deleted one counts only while Serena's ETL list still lists its Blob, since a
    cached copy may still be served until the next refresh."""
    page = client.media_with_number(number, most=MAX_SHARED + 1)
    deleted = [r for r in page.records if r.deleted]
    live = [r for r in page.records if not r.deleted]
    matches = page.total - len(deleted)
    if page.total > MAX_SHARED:  # soft-deleted ones may be among those counted: rare, so asked only now
        page = client.media_with_number(number, most=MAX_SHARED + 1, live_only=True)
        live, matches = [r for r in page.records if not r.deleted], page.total
    if matches > MAX_SHARED:
        return Searched(matches=matches, why="too_many")
    records = live + [r for r in deleted if rows_of_media(store, tenant, r.csid)]
    if any(not is_csid(r.csid) for r in records):
        raise CSpaceError("a search listed a Media record without a valid CSID")
    return Searched(records, matches) if records else Searched(why="number_not_found")


def _ask_collectionspace(tenant: str, csids: list[str], cspace: CSpaceClients | None
                         ) -> list[tuple[str, str | None] | NotFound]:
    """For CSIDs Serena's table doesn't know: a Media record (with its Blob), or a Blob (with its Media record)."""
    if cspace is None:
        return [NotFound(c, "collectionspace_unreachable") for c in csids]
    try:
        client = cspace.get(tenant)
    except CSpaceError:
        return [NotFound(c, "collectionspace_unreachable") for c in csids]

    def one(csid: str) -> tuple[str, str | None] | NotFound:
        try:
            with client.admin_slots:
                state, blob = client.media_blob(csid)
                if state is not MediaState.GONE:
                    return csid, blob
                if client.blob_exists(csid):
                    media = client.media_of_blob(csid)
                    if media:
                        return media, csid
            return NotFound(csid, "not_found")
        except CSpaceError as error:
            log.warning("CollectionSpace couldn't identify a CSID",
                        extra={"museum": tenant, "error": type(error).__name__, "status": error.status})
            return NotFound(csid, "collectionspace_unreachable")

    with ThreadPoolExecutor(max_workers=ADMIN_CONCURRENCY) as pool:
        return list(pool.map(one, csids))


def add_numbers(tenant: str, summary: Summary, cspace: CSpaceClients | None, count: bool = True) -> None:
    """Each record's identification number, when the admin gave it by CSID (Richard, October 14, 2026), and with `count`
    how many of the museum's Media records have that number (the preview's). Best effort: asked once, not for long, and
    no more once CollectionSpace doesn't answer, so recalling by CSID never waits for an outage to end."""
    wanted = [r for r in summary.records if not r.number_read and not r.recalled]
    wanted = wanted[:max(0, MAX_NUMBERS - len(summary.searched))]
    if cspace is None or not wanted:
        return
    try:
        client = cspace.get(tenant)
    except CSpaceError:
        return
    down = threading.Event()

    def one(record: Found) -> None:
        with client.admin_slots:
            if down.is_set():
                return
            try:
                read = client.media_record(record.media_csid, timeout=QUICK, retries=0)
                number = read.identification_number
                record.identification_number, record.number_read = number, read.state is not MediaState.GONE
                if count and number and _refused(number) is None:
                    record.number_matches = client.media_with_number(number, most=1, live_only=True, timeout=QUICK,
                                                                     retries=0).total
            except CSpaceError as error:
                if isinstance(error, CSpaceUnavailable):
                    down.set()
                log.info("no identification number for a recall", extra={"museum": tenant, "status": error.status})

    one(wanted[0])
    with ThreadPoolExecutor(max_workers=ADMIN_CONCURRENCY) as pool:
        list(pool.map(one, wanted[1:]))


@dataclass
class NumberChosen:
    """For one number, the Media records the preview showed and those the admin chose."""
    number: str
    shown: list[str]
    chosen: list[str]


class OutOfStep(Exception):
    """The request names a number that isn't in the list, or chooses a record the preview didn't show."""


class Changed(Exception):
    """CollectionSpace changed since the preview: nothing is recalled, and the admin gets a new one."""

    def __init__(self, summary: Summary, message: str):
        super().__init__("CollectionSpace changed since the preview")
        self.summary = summary
        self.message = message


@dataclass
class Confirmed:
    summary: Summary
    chosen: dict[str, dict[str, Any]]  # how each record found by number was given, for its audit entry


def confirm(museum: Museum, entries: list[str], given: list[NumberChosen], store: Store, cspace: CSpaceClients | None,
            museums: dict[str, Museum] | None = None) -> Confirmed:
    """The records to recall, found again rather than trusting the page (D118), and checked against the preview."""
    by_number = {g.number: g for g in given}
    asked = {e for e in entries if _is_number(e) and _refused(e) is None}
    if len(by_number) < len(given) or not by_number.keys() <= asked:
        raise OutOfStep
    if any(not g.shown or not set(g.chosen) <= set(g.shown) or not all(map(is_csid, g.shown)) for g in given):
        raise OutOfStep
    summary = identify(museum, entries, store, cspace, museums)
    changed = []
    for number, result in summary.searched.items():
        shown = set(by_number[number].shown) if number in by_number else set()
        if not result.failed and result.csids != shown:
            changed.append((number, result, len(shown)))
    if changed:
        add_numbers(museum.key, summary, cspace)
        raise Changed(summary, _what_changed(changed))

    records = {r.media_csid: r for r in summary.records}
    how: dict[str, dict[str, Any]] = {}
    unchecked: list[str] = []
    for number, result in summary.searched.items():
        choice = by_number.get(number)
        if choice is None:
            continue
        if result.failed:
            # It answered for the preview. Refusing would leave public a file the admin is trying to take down, so the
            # records the preview found are recalled by their Media CSIDs, and the audit log says so.
            unchecked += choice.chosen
            summary.not_found = [n for n in summary.not_found if n.csid != number]
        for media in choice.chosen:
            how[media] = {"given_as": "identification number", "given_number": number,
                          "records_with_number": len(choice.shown), "chosen": len(choice.chosen),
                          **({"not_checked_again": True} if result.failed else {})}
        for alone in [m for m in result.csids if m in records and m not in choice.chosen and not result.failed]:
            if records[alone].entered == [number] and not records[alone].recalled:
                del records[alone]  # found by this number only, and not chosen
        listed = next((s for s in summary.shared if s.number == number), None)
        for option in listed.records if listed else []:
            if option.media_csid in choice.chosen and option.media_csid not in records:
                found = Found(option.media_csid, option.blob_csids, option.kind, option.served_today, option.recalled,
                              "collectionspace" if option.kind is None else "serena", [number])
                _by_number(found, number, result.matches)
                records[option.media_csid] = found
    if unchecked:
        for found in identify(museum, unchecked, store, None).records:
            found = records.setdefault(found.media_csid, found)
            if found.media_csid in how:
                found.identification_number, found.number_read = how[found.media_csid]["given_number"], True
        summary.not_found += [NotFound(m, "collectionspace_unreachable") for m in unchecked if m not in records]
    summary.records = list(records.values())
    for found in summary.records:
        # One given by its CSID too was found by that; its number is only another name for it.
        if any(is_csid(e) or is_path(e) for e in found.entered) and not how.get(found.media_csid, {}).get(
                "not_checked_again"):
            how.pop(found.media_csid, None)
    return Confirmed(summary, how)


def _what_changed(changed: list[tuple[str, Searched, int]]) -> str:
    def now(number: str, result: Searched, before: int) -> str:
        n = result.matches if result.why == "too_many" else len(result.csids)
        if n == before:
            return f"{number} now has {'another Media record' if n == 1 else 'other Media records'}"
        return f"{number} now has {n:,} Media record{'' if n == 1 else 's'}" + (
            " with a file" if result.why == "no_file" else "")

    some = "; ".join(now(*c) for c in changed[:3]) + (f"; and {len(changed) - 3} more" if len(changed) > 3 else "")
    return f"CollectionSpace changed since your preview: {some}. Check your choices, then recall again."


def short(csid: str) -> str:
    """A CSID shortened to both ends, as the admin app shows it."""
    return f"{csid[:8]}…{csid[-6:]}" if len(csid) > 20 else csid


def _today(clock: Callable[[], datetime]) -> str:
    return clock().astimezone(PACIFIC).date().isoformat()


@dataclass
class Done:
    recalled: list[str]
    recalled_meanwhile: list[dict[str, str]]  # {"media_csid", "by"}: recalled by another admin since the preview


def recall(museum: Museum, confirmed: Confirmed, reason: str, admin: str, store: Store, audit: Audit,
           alerts: Alerts, clock: Callable[[], datetime] = lambda: datetime.now(UTC),
           to_recall: list[str] | None = None) -> Done:
    """Takes down the summary's Media records not already recalled (D118), with each one's identification number when
    known. `to_recall`: the records the page said it would recall; one of them recalled meanwhile is skipped and
    named."""
    at = clock().astimezone(UTC).isoformat(timespec="seconds")
    done: list[str] = []
    numbers: dict[str, str] = {}
    already: list[str] = []
    meanwhile: list[dict[str, str]] = []
    expected = {*(to_recall or []), *confirmed.chosen}

    def skip(media: str) -> None:
        other = store.recall(museum.key, media)
        meanwhile.append({"media_csid": media, "by": other.by if other else ""})

    for found in confirmed.summary.records:
        media, number = found.media_csid, found.identification_number
        if found.recalled:
            if media in expected:
                skip(media)
            else:
                already.append(_recorded(found.entered[0]))
            continue
        if store.put_recall(Recall(museum.key, media, tuple(found.blob_csids), admin, at, reason,
                                   identification_number=number)):
            given = {k: v for k, v in confirmed.chosen.get(media, {}).items() if k != "given_number"}
            audit.record(museum.key, admin, Action.RECALL, media,
                         {"blob_csids": found.blob_csids, "reason": reason, "found_in": found.source,
                          **({"identification_number": number} if number else {}), **given})
            done.append(media)
            if number:
                numbers[media] = number
        else:
            skip(media)
    if done:
        _record_the_rest(museum, confirmed.summary, already, meanwhile, len(done), reason, admin, audit)
        # One record: the alert names it, and its About is the Media CSID; several: About is "<n> Media records"
        # (Richard, October 14, 2026).
        if len(done) == 1:
            one = numbers.get(done[0])
            subject, what = done[0], f"Media record {one} ({short(done[0])})" if one else f"Media record {done[0]}"
        else:
            subject = what = f"{len(done):,} Media records"
        alerts.raise_(Alert(museum.key, _today(clock), Kind.RECALL, subject,
                            f"An admin recalled {what} for {museum.name}. Reason: {reason}", instance=at))
        log.info("recall", extra={"museum": museum.key, "media_records": len(done),
                                  "recalled_meanwhile": len(meanwhile)})
    return Done(done, meanwhile)


_TO_CSID = re.compile(r"^(/[a-z]+/imageserver/(?:blobs|media)/)([^/]+)")


def _recorded(entry: str) -> str:
    """An entry as the audit log keeps it: a path only up to its CSID."""
    path = _TO_CSID.match(entry)
    return f"{path[1]}{path[2]}/…" if path and is_csid(path[2]) else entry


def _record_the_rest(museum: Museum, summary: Summary, already: list[str], meanwhile: list[dict[str, str]],
                     recalled: int, reason: str, admin: str, audit: Audit) -> None:
    """One audit entry for all that the admin gave and wasn't recalled (Richard, December 21, 2026). An entry refused
    before any search is recorded by what kind it was only, since it may be personal data typed by mistake; so is a path
    without a CSID."""
    entries = []
    for n in summary.not_found:
        named = _TO_CSID.match(n.csid) if n.why == "path" else None
        if named and is_csid(named[2]):
            entries.append(f"{_recorded(n.csid)}: another museum's path")
        elif n.why in NOT_KEPT:
            entries.append(f"{NOT_KEPT[n.why]}: not searched, and not kept in this log")
        elif n.why == "too_many":
            entries.append(f"{n.csid}: too many records ({n.count or 0:,})")
        else:
            entries.append(f"{_recorded(n.csid)}: {AUDIT_WHY[n.why]}")
    entries += [f"{entry}: already recalled" for entry in already]
    entries += [f"{m['media_csid']}: recalled meanwhile by another admin" for m in meanwhile]
    if entries:
        audit.record(museum.key, admin, Action.RECALL_NOT_RECALLED,
                     f"{len(entries):,} {'entry' if len(entries) == 1 else 'entries'}",
                     {"entries": entries,
                      "with_the_recall_of": f"{recalled:,} Media record{'' if recalled == 1 else 's'}",
                      "reason": reason})


def _number(recall: Recall) -> dict[str, str]:
    """The recall's identification number for an ended recall's audit entry: the Recalls page's Ended table shows it."""
    return {"identification_number": recall.identification_number} if recall.identification_number else {}


class NotKept(Exception):
    """Only a recall a refresh kept can be released (D119)."""


def release(museum: Museum, media_csid: str, reason: str, admin: str, store: Store, audit: Audit, alerts: Alerts,
            clock: Callable[[], datetime] = lambda: datetime.now(UTC)) -> None:
    recall = store.recall(museum.key, media_csid)
    if recall is None or not recall.kept_by or not store.delete_recall(museum.key, media_csid, kept_only=True):
        raise NotKept(media_csid)
    audit.record(museum.key, admin, Action.RECALL_RELEASE, media_csid,
                 {"blob_csids": list(recall.blob_csids), "kept_by": recall.kept_by, "reason": reason,
                  **_number(recall)})
    at = clock().astimezone(UTC).isoformat(timespec="seconds")
    alerts.raise_(Alert(museum.key, _today(clock), Kind.RECALL_RELEASED, media_csid,
                        f"An admin released the recall of Media record {media_csid} for {museum.name}, which "
                        f"refresh {recall.kept_by} kept. Reason: {reason}", instance=at))


class NotWaiting(Exception):
    """Only a recall no refresh has kept can be cancelled (D148): once a refresh keeps it, Release is the action."""


def cancel(museum: Museum, media_csid: str, reason: str, admin: str, store: Store, audit: Audit, alerts: Alerts,
           clock: Callable[[], datetime] = lambda: datetime.now(UTC)) -> None:
    """Undoes a recall still "Waiting for a later refresh" (a mistake, say): served again at once (D148)."""
    recall = store.recall(museum.key, media_csid)
    if recall is None or recall.kept_by or not store.delete_recall(museum.key, media_csid, waiting_only=True):
        raise NotWaiting(media_csid)
    audit.record(museum.key, admin, Action.RECALL_CANCEL, media_csid,
                 {"blob_csids": list(recall.blob_csids), "reason": reason, "recalled_by": recall.by,
                  "recalled_at": recall.at, **_number(recall)})
    at = clock().astimezone(UTC).isoformat(timespec="seconds")
    alerts.raise_(Alert(museum.key, _today(clock), Kind.RECALL_CANCELLED, media_csid,
                        f"An admin cancelled the recall of Media record {media_csid} for {museum.name}, before a "
                        f"refresh decided it. Reason: {reason}", instance=at))


@dataclass
class AfterUpdate:
    ended: int = 0
    kept: int = 0


def after_update(museum: Museum, refresh_id: str, refresh_date: str, store: Store, audit: Audit,
                 alerts: Alerts | None) -> AfterUpdate:
    """After a successful servability update: end the recalls CollectionSpace has caught up with (D119)."""
    counts = AfterUpdate()
    for recall in store.recalls(museum.key):
        made_on = datetime.fromisoformat(recall.at).astimezone(PACIFIC).date().isoformat() if recall.at else ""
        if refresh_date <= made_on:
            continue  # too early: this refresh's list may predate the change in CollectionSpace
        public = [blob for blob in recall.blob_csids
                  if (row := store.servability(museum.key, blob)) is not None and row.access == "public"]
        if public:
            store.keep_recall(recall, refresh_id, refresh_date)
            counts.kept += 1
            if alerts is not None:
                alerts.raise_(Alert(
                    museum.key, refresh_date, Kind.STILL_PUBLIC, recall.media_csid,
                    f"Refresh {refresh_id} still lists Media record {recall.media_csid} of {museum.name} as public "
                    f"(Blob {public[0]}), so its recall in Serena stays. Change the record in CollectionSpace, or, "
                    "if the recall was a mistake, release it in the admin app."))
            continue
        if store.delete_recall(museum.key, recall.media_csid):
            counts.ended += 1
            audit.record(museum.key, f"refresh {refresh_id}", Action.RECALL_ENDED, recall.media_csid,
                         {"blob_csids": list(recall.blob_csids), "refresh_id": refresh_id,
                          "why": "no longer listed as public", "recalled_by": recall.by,
                          "recalled_at": recall.at, **_number(recall)})
    if counts.ended and alerts is not None:
        what = "1 recall" if counts.ended == 1 else f"{counts.ended} recalls"
        alerts.raise_(Alert(museum.key, refresh_date, Kind.RECALLS_ENDED, refresh_id,
                            f"Refresh {refresh_id} ended {what} for {museum.name}: its ETL list no longer has "
                            "their files as public."))
    return counts
