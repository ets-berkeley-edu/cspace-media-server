"""Internal images: files that aren't listed as public, for a valid staff request only (design: Internal images for
signed-in staff, Finding the file; MON-129). The caller has checked the staff link.

The ETL list says nothing about most of them, so CollectionSpace is asked which Media record names the Blob. That
record must exist, not be soft-deleted and still name the Blob, which is checked on every request for now (once a day
comes with MON-129's next pull request). A Blob that no Media record names isn't served yet.

Their copies are kept apart from public ones: under internal/objects/ in the museum's bucket, with cache index entries
of their own. Nothing here reads or writes a public file's copy or entry."""
from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass

from . import cache_index
from .cspace.client import CSpaceClient, CSpaceError, CSpaceUnavailable, MediaState
from .fetch import Details, Fetcher, refusal
from .museum import Museum
from .paths import BlobRequest
from .unserved import Reason


@dataclass(frozen=True)
class Found:
    entry: cache_index.Entry
    cache: str  # hit, or miss when it was just fetched


class InternalImages:
    def __init__(self, fetcher: Fetcher):
        self.fetcher = fetcher

    def get(self, museum: Museum, request: BlobRequest, listed_media: str | None, details: Details) -> Found | Reason:
        """The stored copy of an internal file, fetched now if there is none, or the reason it can't be served.
        `listed_media`: the Media CSID the ETL list gives, for a file it lists as restricted or one that is recalled.
        `details` gets what a cspace error's line carries (MON-74)."""
        fetcher, blob, derivative = self.fetcher, request.blob_csid, request.derivative
        context = {"museum": museum.key, "blob": blob, "derivative": derivative or cache_index.ORIGINAL,
                   "internal": True}
        try:
            client = fetcher.clients.get(museum.key)
        except CSpaceError as error:
            return refusal("the light check", error.status, context, details=details)
        key = cache_index.key(museum.key, blob, derivative, internal=True)
        with client.staff_slots, fetcher.locks.hold(key):
            remembered = fetcher.remembered(key)
            if remembered is not None:
                if remembered[1]:
                    details.update(remembered[1], remembered=True)
                return remembered[0]
            entry = cache_index.lookup(fetcher.store, museum.key, blob, derivative, internal=True)
            found: Details = {}
            hints = [entry.media_csid if entry is not None else None, listed_media]
            media = self._media(client, blob, [m for m in hints if m], context, found)
            if isinstance(media, Reason):
                result: cache_index.Entry | Reason = media
            elif entry is not None:
                return Found(entry, "hit")
            else:
                result = fetcher.fetch_internal(museum, blob, media, derivative, context, found)
            if isinstance(result, Reason):
                details.update(found)
                fetcher.remember(key, result, found)
                return result
            return Found(result, "miss")

    @staticmethod
    def _media(client: CSpaceClient, blob: str, hints: list[str], context: dict[str, object],
               details: Details) -> str | Reason:
        """The Media record that names the Blob now: one Serena knows of (`hints`) if it still does, otherwise by
        searching. If only soft-deleted records name it, it's refused."""
        deleted = False
        tried: set[str] = set()
        asked = ""

        def candidates() -> Iterator[str]:
            yield from hints
            yield from client.media_records_of_blob(blob)  # asked only if no hint will do

        try:
            for asked in candidates():
                if asked in tried:
                    continue
                tried.add(asked)
                state, names = client.media_blob(asked)
                if names != blob:  # gone, or its image was replaced
                    continue
                if state is MediaState.EXISTS:
                    return asked
                deleted = True
        except CSpaceUnavailable:
            return Reason.CSPACE_UNAVAILABLE
        except CSpaceError as error:
            return refusal("the light check", error.status, context, answer=error.answer, media_csid=asked or None,
                           at=cache_index.now_stamp(), details=details)
        return Reason.MEDIA_DELETED if deleted else Reason.NO_MEDIA_RECORD
