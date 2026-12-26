"""Check with CollectionSpace now (MON-74; design: The Past requests page, The cspace error dialog): for a cspace error
on Past requests, what CollectionSpace answers now for the file's Media record, its Blob and every size, without
serving or storing anything, and without changing what Serena remembers.

The Media CSID and the Blob come from Serena's servable list, never from the admin's request: the admin names only
the logged path. Each size is asked for the way a fetch asks (through the Media service, by Media CSID) and only the
answer's status, type and length are read; the call is closed before the file is. A read, like Media look up, so not
audited; limited to once per file every few seconds, so repeated clicks can't flood CollectionSpace."""
from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Any

from . import paths, servability
from .cspace.client import CSpaceClient, CSpaceError, CSpaceUnavailable
from .museum import Museum
from .requests_log import FreshReads
from .store import Store

log = logging.getLogger("serena.cspace_check")
AGAIN_SECONDS = 10.0
ORIGINAL = "original"


class NotChecked(Exception):
    """The path isn't one Serena can check: not a file path of this museum, or a Blob not in its servable list."""


class Unreachable(Exception):
    """CollectionSpace couldn't be reached (or Serena has no CollectionSpace here)."""


@dataclass(frozen=True)
class Target:
    blob_csid: str
    media_csid: str
    kind: str
    sizes: list[str | None]  # None: the original


def target(museum: Museum, path: str, store: Store) -> Target:
    """The file a logged path names, from Serena's servable list."""
    public, staff = f"/{museum.key}/imageserver/", f"/{museum.key}/staffimages/"
    if path.startswith(public):
        parsed = paths.parse(museum, path[len(public):])
    elif path.startswith(staff):
        parsed = paths.parse_staff(museum, path[len(staff):])
    else:
        raise NotChecked("Not a file path of this museum.")
    if isinstance(parsed, paths.Refused):
        raise NotChecked("Not a file path Serena serves.")
    if isinstance(parsed, paths.MediaRequest):
        blobs = servability.listed_blobs(store, museum.key, parsed.media_csid)
        if not blobs:
            raise NotChecked("This Media record has no Blob in the ETL list of the last ETL list update.")
        blob = blobs[0]
    else:
        blob = parsed.blob_csid
    record = store.servability(museum.key, blob)
    if record is None or record.media_csid is None:
        raise NotChecked("This Blob isn't in the ETL list of the last ETL list update, or has no Media record.")
    sizes: list[str | None] = [None] if record.kind in servability.ORIGINAL_ONLY_KINDS else [*museum.derivatives,
                                                                                               None]
    return Target(blob, record.media_csid, record.kind, sizes)


def _status(error: CSpaceError) -> int | str:
    return error.status if error.status is not None else "no answer Serena can read"


def check(client: CSpaceClient | None, found: Target) -> dict[str, Any]:
    """What CollectionSpace answers now. Raises Unreachable if it can't be asked at all."""
    if client is None:
        raise Unreachable("CollectionSpace isn't configured here.")
    try:
        record = client.media_record(found.media_csid)
        media: dict[str, Any] = {"status": 404 if record.state.value == "gone" else 200, "state": record.state.value,
                                 "updated_at": record.updated_at}
    except CSpaceUnavailable as error:
        raise Unreachable("CollectionSpace can't be reached right now, so nothing was checked. "
                          "Try again in a minute.") from error
    except CSpaceError as error:
        media = {"status": _status(error), "state": None, "updated_at": None}
    try:
        blob: dict[str, Any] = {"status": 200 if client.blob_exists(found.blob_csid) else 404}
    except CSpaceUnavailable:
        blob = {"status": "no answer"}
    except CSpaceError as error:
        blob = {"status": _status(error)}
    sizes = []
    for size in found.sizes:
        try:
            with client.fetch(found.media_csid, size) as fetched:
                sizes.append({"size": size or ORIGINAL, "status": fetched.status, "type": fetched.content_type,
                              "length": fetched.content_length})
        except CSpaceUnavailable:
            sizes.append({"size": size or ORIGINAL, "status": "no answer", "type": "", "length": None})
    failing = [s["size"] for s in sizes if s["status"] != 200]
    verdict = "all_pass" if not failing else "all_fail" if len(failing) == len(sizes) else "some_fail"
    log.info("checked with CollectionSpace", extra={"blob": found.blob_csid, "verdict": verdict,
                                                    "failing": failing})
    return {"blob_csid": found.blob_csid, "media_csid": found.media_csid, "kind": found.kind, "media": media,
            "blob": blob, "sizes": sizes, "failing": failing, "verdict": verdict}


class Throttle(FreshReads):
    """At most one check per museum and file every AGAIN_SECONDS, in this web task."""

    def __init__(self) -> None:
        super().__init__(AGAIN_SECONDS)
