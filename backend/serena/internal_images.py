"""Internal images: files that aren't listed as public, for a valid staff request only (design: Internal images for
signed-in staff, Finding the file; MON-129). The caller has checked the staff link.

The ETL list says nothing about most of them, so CollectionSpace is asked which Media record names the Blob. That
record must exist, not be soft-deleted and still name the Blob. A Blob that never had a Media record, as far as Serena
knows, is fetched from the Blobs service instead, if it exists and isn't soft-deleted.

What was found is kept per Blob and good for a day: until then, stored copies are served without asking again. A copy
Serena doesn't have yet is fetched only after a new check, since the Media service returns a record's current file.

Their copies are kept apart from public ones: under internal/objects/ in the museum's bucket, with cache index entries
of their own. Nothing here reads or writes a public file's copy or entry."""
from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass
from datetime import timedelta

from . import cache_index
from .cspace.client import CSpaceClient, CSpaceError, CSpaceUnavailable, MediaState
from .fetch import Details, Fetcher, refusal
from .museum import Museum
from .paths import BlobRequest
from .unserved import Reason

CHECK_EVERY = timedelta(days=1)


@dataclass(frozen=True)
class Found:
    entry: cache_index.Entry
    cache: str  # hit, or miss when it was just fetched
    media_csid: str | None = None  # the Media record that names the Blob; None: it has none


@dataclass(frozen=True)
class Checked:
    """What CollectionSpace says of a Blob now: the Media record that names it (None: it has none, and the Blob itself
    is there), or why its file can't be served, with the record that says so if there is one."""
    media_csid: str | None = None
    reason: Reason | None = None


class InternalImages:
    def __init__(self, fetcher: Fetcher):
        self.fetcher = fetcher

    def get(self, museum: Museum, request: BlobRequest, listed_media: str | None, details: Details) -> Found | Reason:
        """The stored copy of an internal file, fetched now if there is none, or the reason it can't be served.
        `listed_media`: the Media CSID the ETL list gives, for a file it lists as restricted or one that is recalled.
        `details` gets what a cspace error's line carries (MON-74)."""
        stored = self._stored(museum, request)
        if stored is not None:
            return stored
        fetcher, blob, derivative = self.fetcher, request.blob_csid, request.derivative
        context = {"museum": museum.key, "blob": blob, "derivative": derivative or cache_index.ORIGINAL,
                   "internal": True}
        try:
            client = fetcher.clients.get(museum.key)
        except CSpaceError as error:
            return refusal("the light check", error.status, context, details=details)
        key = cache_index.key(museum.key, blob, museum.copy_of(derivative), internal=True)
        with client.staff_slots, fetcher.locks.hold(key):
            stored = self._stored(museum, request)  # by another request, while this one waited
            if stored is not None:
                return stored
            remembered = fetcher.remembered(key)
            if remembered is not None:
                if remembered[1]:
                    details.update(remembered[1], remembered=True)
                return remembered[0]
            found: Details = {}
            result = self._check_and_fetch(client, museum, request, listed_media, context, found)
            if isinstance(result, Reason):
                details.update(found)
                fetcher.remember(key, result, found)
            return result

    def _stored(self, museum: Museum, request: BlobRequest) -> Found | None:
        """The stored copy, if what Serena knows of its Blob is less than a day old."""
        store = self.fetcher.store
        known = cache_index.known_blob(store, museum.key, request.blob_csid)
        if known is None or known.checked_at is None:
            return None
        if known.checked_at <= (self.fetcher.now() - CHECK_EVERY).strftime(cache_index.STAMP):
            return None
        entry = cache_index.lookup(store, museum.key, request.blob_csid, museum.copy_of(request.derivative),
                                   internal=True)
        return Found(entry, "hit", known.media_csid) if entry is not None else None

    def _check_and_fetch(self, client: CSpaceClient, museum: Museum, request: BlobRequest, listed_media: str | None,
                         context: dict[str, object], details: Details) -> Found | Reason:
        fetcher, blob, derivative = self.fetcher, request.blob_csid, request.derivative
        known = cache_index.known_blob(fetcher.store, museum.key, blob)
        known_media = known.media_csid if known is not None else None
        checked = self._check(client, blob, [m for m in (known_media, listed_media) if m], context, details)
        if checked.reason is None:
            cache_index.record_known_blob(fetcher.store, museum.key, blob, cache_index.KnownBlob(
                checked.media_csid, fetcher.now().strftime(cache_index.STAMP)))
        elif checked.media_csid is not None or (known is not None and checked.reason in SAYS_NO):
            # No size is served from now on without a new check, and the record is remembered: without it, a Blob
            # whose image was replaced would look like one that never had a record.
            cache_index.record_known_blob(fetcher.store, museum.key, blob, cache_index.KnownBlob(
                checked.media_csid or known_media, None))
        if checked.reason is not None:
            return checked.reason
        entry = cache_index.lookup(fetcher.store, museum.key, blob, museum.copy_of(derivative), internal=True)
        if entry is not None:
            return Found(entry, "hit", checked.media_csid)
        fetched = fetcher.fetch_internal(museum, blob, checked.media_csid, derivative, context, details)
        return fetched if isinstance(fetched, Reason) else Found(fetched, "miss", checked.media_csid)

    @staticmethod
    def _check(client: CSpaceClient, blob: str, records: list[str], context: dict[str, object],
               details: Details) -> Checked:
        """Asks CollectionSpace for the Media record that names the Blob now: one Serena knows of (`records`) if it
        still does, otherwise by searching. If only soft-deleted records name it, it's refused. If none does, and
        Serena knows of none that did, the Blob itself is asked for."""
        deleted: str | None = None
        tried: set[str] = set()
        asked = ""

        def candidates() -> Iterator[str]:
            yield from records
            yield from client.media_records_of_blob(blob)  # asked only if none of them will do

        try:
            for asked in candidates():
                if asked in tried:
                    continue
                tried.add(asked)
                state, names = client.media_blob(asked)
                if names != blob:  # gone, or its image was replaced
                    continue
                if state is MediaState.EXISTS:
                    return Checked(asked)
                deleted = deleted or asked
            if deleted is not None:
                return Checked(deleted, Reason.MEDIA_DELETED)
            if records:
                return Checked(records[0], Reason.NO_MEDIA_RECORD)
            asked = ""
            state = client.blob_state(blob)
        except CSpaceUnavailable:
            return Checked(reason=Reason.CSPACE_UNAVAILABLE)
        except CSpaceError as error:
            return Checked(reason=refusal("the light check", error.status, context, answer=error.answer,
                                          media_csid=asked or None, at=cache_index.now_stamp(), details=details))
        if state is MediaState.EXISTS:
            return Checked()
        return Checked(reason=Reason.MEDIA_DELETED if state is MediaState.DELETED else Reason.NO_FILE)


# CollectionSpace's own answer that the Blob isn't to be shown, rather than no answer
SAYS_NO = frozenset({Reason.MEDIA_DELETED, Reason.NO_MEDIA_RECORD, Reason.NO_FILE})
