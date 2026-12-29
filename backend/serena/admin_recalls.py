"""The admin API for recalls and Media look up (design: Recalls, Admin web app; decided October 12, 2026, D116
to D123, D128 to D131)."""
from __future__ import annotations

import contextlib
import logging
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Path, Query, Request
from fastapi.responses import JSONResponse, Response, StreamingResponse
from pydantic import BaseModel, Field

from . import cache_index, recalls
from .admin_api import SignedIn, changes, services
from .alerts import Alerts
from .audit import Action, Audit
from .csid import CSID_PATTERN, is_csid
from .cspace.clients import CSpaceClients
from .lookup import LookupProblem, explain
from .museum import Museum, StartingSettings
from .museum_settings import MuseumSettings
from .refreshes import Refreshes
from .store import Recall, Store

log = logging.getLogger("serena.admin_recalls")

DAYS_SHOWN = 30  # the Recalls page lists the last 30 days' ended recalls (D120)
# Kinds the admin app shows no preview of: nothing to draw, and no derivative to ask CollectionSpace for.
NO_PREVIEW = {"3D": "A 3D model: no preview.", "audio": "An audio file: no preview."}
PREVIEW_TYPES = frozenset({"image/jpeg", "image/png", "image/gif", "image/webp", "application/pdf"})
# A thumbnail or full-size view comes only through the admin API, to signed-in admins, never cached (D129).
# Why the file dialog has nothing to show (the UI review, October 13, 2026: the real reason, not a list of them all).
NO_CACHE_CSPACE_DOWN = ("Nothing to show: Serena has no cached copy of this size, and CollectionSpace can't be reached "
                        "right now.")
PREVIEW_HEADERS = {"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff", "Content-Disposition": "inline"}


@dataclass
class RecallServices:
    store: Store
    cspace: CSpaceClients | None
    audit: Audit
    alerts: Alerts  # the app's: records alerts; the worker emails them
    refreshes: Refreshes
    museum_settings: MuseumSettings
    s3: Any
    buckets: dict[str, str]
    clock: Callable[[], datetime] = field(default=lambda: datetime.now(UTC))


def recall_services(request: Request) -> RecallServices:
    found: RecallServices = request.app.state.admin_recalls
    return found


Recalls_ = Annotated[RecallServices, Depends(recall_services)]
MediaCsid = Annotated[str, Path(pattern=rf"^{CSID_PATTERN.pattern}$")]


class Csids(BaseModel):
    # Up to 1,000 identification numbers, CSIDs, paths or URLs, with separators.
    text: str = Field(max_length=400_000)


Listed = Annotated[str, Field(pattern=rf"^{CSID_PATTERN.pattern}$")]


class NumberBody(BaseModel):
    """For a number that found records: the Media CSIDs the preview showed, and those the admin chose (MON-118)."""
    number: str = Field(min_length=1, max_length=recalls.NUMBER_MAX)
    shown: list[Listed] = Field(max_length=1000)
    chosen: list[Listed] = Field(max_length=1000)


class RecallBody(Csids):
    reason: str = Field(min_length=1, max_length=500)
    numbers: list[NumberBody] = Field(default=[], max_length=recalls.MAX_NUMBERS_GIVEN)
    # The Media records the page says it will recall, so one recalled meanwhile can be named.
    to_recall: list[Listed] = Field(default=[], max_length=recalls.MAX_NUMBERS_GIVEN * recalls.MAX_SHARED * 2)


class Reason(BaseModel):
    reason: str = Field(min_length=1, max_length=500)


def _clean(reason: str) -> str:
    return " ".join(reason.split())


def _parse(text: str) -> list[str]:
    try:
        entries = recalls.parse(text)
    except ValueError as error:
        raise HTTPException(422, f"{str(error)[0].upper()}{str(error)[1:]}.") from error
    if not entries:
        raise HTTPException(422, "Give at least one identification number, CSID, path or URL.")
    return entries


def _recall_json(t: Recall) -> dict[str, Any]:
    return {"media_csid": t.media_csid, "blob_csids": list(t.blob_csids), "by": t.by, "at": t.at, "reason": t.reason,
            "kept_by": t.kept_by, "kept_on": t.kept_on, "identification_number": t.identification_number}


def create_router() -> APIRouter:
    router = APIRouter(prefix="/admin/v1/museums/{tenant}")

    def museum_of(request: Request, tenant: str) -> Museum:
        museum: Museum = services(request).museums[tenant]
        return museum

    @router.get("/recalls")
    def list_recalls(request: Request, session: SignedIn, t: Recalls_) -> dict[str, Any]:
        """Every active recall, and the last 30 days' ended ones, from the audit log (D120)."""
        ended = [{"media_csid": e.target, "at": e.at, "by": e.admin, "action": e.action, "details": e.details}
                 for e in t.audit.since(session.tenant, t.clock() - timedelta(days=DAYS_SHOWN))
                 if e.action in (Action.RECALL_ENDED, Action.RECALL_RELEASE, Action.RECALL_CANCEL)]
        # staff_images: a portal may show this museum's internal images to its staff (MON-129), who still see a recalled
        # one: the page says so.
        return {"staff_images": bool(request.app.state.settings.staff_key_secret_ids.get(session.tenant)),
                "days": DAYS_SHOWN, "active": [_recall_json(x) for x in t.store.recalls(session.tenant)],
                "ended": ended, "max_numbers": recalls.MAX_NUMBERS_GIVEN,
                "max_in_box": recalls.MAX_IN_BOX, "max_in_file": recalls.MAX_IN_FILE}

    @router.post("/recalls/summary", dependencies=[Depends(changes)])
    def summary(request: Request, session: SignedIn, t: Recalls_, body: Csids) -> dict[str, Any]:
        """What a recall of these entries would recall; nothing changes (D116, D117)."""
        museum = museum_of(request, session.tenant)
        found = recalls.identify(museum, _parse(body.text), t.store, t.cspace, services(request).museums)
        recalls.add_numbers(museum.key, found, t.cspace)
        return found.json()

    @router.post("/recalls", dependencies=[Depends(changes)], response_model=None)
    def recall(request: Request, session: SignedIn, t: Recalls_, body: RecallBody) -> dict[str, Any] | JSONResponse:
        """Takes down the Media records the entries name, finding them again rather than trusting the page (D118). 409
        with a new summary when a number's records in CollectionSpace aren't those the preview showed (MON-118)."""
        museum = museum_of(request, session.tenant)
        given = [recalls.NumberChosen(n.number, n.shown, n.chosen) for n in body.numbers]
        try:
            confirmed = recalls.confirm(museum, _parse(body.text), given, t.store, t.cspace, services(request).museums)
        except recalls.OutOfStep as error:
            raise HTTPException(422, "The records chosen don't match the list. Nothing was recalled: preview the "
                                     "recall again.") from error
        except recalls.Changed as changed:
            return JSONResponse({"detail": changed.message, "summary": changed.summary.json()}, 409)
        recalls.add_numbers(museum.key, confirmed.summary, t.cspace, count=False)
        done = recalls.recall(museum, confirmed, _clean(body.reason), session.user, t.store, t.audit, t.alerts, t.clock,
                              body.to_recall)
        return {**confirmed.summary.json(), "recalled": done.recalled, "recalled_meanwhile": done.recalled_meanwhile}

    @router.post("/recalls/{media_csid}/cancel", dependencies=[Depends(changes)])
    def cancel(request: Request, session: SignedIn, t: Recalls_, media_csid: MediaCsid,
               body: Reason) -> dict[str, Any]:
        """Undoes a recall no refresh has decided yet; once a refresh keeps it, Release is the action (D148)."""
        museum = museum_of(request, session.tenant)
        try:
            recalls.cancel(museum, media_csid, _clean(body.reason), session.user, t.store, t.audit, t.alerts,
                           t.clock)
        except recalls.NotWaiting as error:
            raise HTTPException(409, "Only a recall still waiting for a later refresh can be cancelled; once a "
                                     "refresh has kept it, release it instead.") from error
        return {"cancelled": media_csid}

    @router.post("/recalls/{media_csid}/release", dependencies=[Depends(changes)])
    def release(request: Request, session: SignedIn, t: Recalls_, media_csid: MediaCsid,
                body: Reason) -> dict[str, Any]:
        """Ends a recall a refresh kept, when CollectionSpace is right (D119); Cancel undoes one before (D148)."""
        museum = museum_of(request, session.tenant)
        try:
            recalls.release(museum, media_csid, _clean(body.reason), session.user, t.store, t.audit, t.alerts,
                              t.clock)
        except recalls.NotKept as error:
            raise HTTPException(409, "Only a recall a refresh kept, because CollectionSpace still has the file as "
                                     "public, can be released.") from error
        return {"released": media_csid}

    @router.get("/media/{media_csid}/preview")
    def preview(request: Request, session: SignedIn, t: Recalls_, media_csid: MediaCsid,
                size: Annotated[str, Query(pattern="^[A-Za-z]{1,20}$")] = "thumbnail",
                source: Annotated[str, Query(pattern="^(any|cspace)$")] = "any") -> Response:
        """A Media record's thumbnail or full-size view, for the recall form (D129), or one size of it (Past requests'
        file dialog for a Media URL, D179): Serena's stored copy if it has one, otherwise CollectionSpace's, not
        stored. source=cspace skips Serena's copy: Media look up's view of CollectionSpace's file now (D144). Never
        cached."""
        museum = museum_of(request, session.tenant)
        if not is_csid(media_csid):
            raise HTTPException(404, "No such Media record.")
        rows = recalls.rows_of_media(t.store, museum.key, media_csid)
        kind = rows[0].kind if rows else None
        if kind in NO_PREVIEW:
            raise HTTPException(404, NO_PREVIEW[kind])
        derivative: str | None = "Thumbnail" if "Thumbnail" in museum.derivatives else museum.derivatives[0]
        if size == "full":
            derivative = None if kind == "pdf" else museum.derivatives[-1]
        elif size == "original":
            derivative = None
        elif size in museum.derivatives:
            derivative = None if kind == "pdf" else size  # one size: Past requests' file dialog for a Media URL (D179)
        elif size != "thumbnail":
            raise HTTPException(422, f"Not one of {museum.name}'s sizes.")
        limit = t.museum_settings.get(museum).size_limit_mb.get(kind or "image", 0) * 1024 * 1024  # type: ignore[call-overload]
        for row in rows if source == "any" else []:
            entry = cache_index.lookup(t.store, museum.key, row.blob_csid, museum.copy_of(derivative))
            if entry is not None and entry.content_type in PREVIEW_TYPES:
                obj = t.s3.get_object(Bucket=t.buckets[museum.key], Key=entry.key)
                return StreamingResponse(obj["Body"].iter_chunks(), media_type=entry.content_type,
                                         headers=PREVIEW_HEADERS)
        return _from_collectionspace(t.cspace, museum.key, media_csid, derivative, limit, few=size == "thumbnail")

    @router.get("/blobs/{blob_csid}/preview")
    def blob_preview(request: Request, session: SignedIn, t: Recalls_, blob_csid: MediaCsid,
                     size: Annotated[str, Query(pattern="^[A-Za-z]{1,20}$")] = "full") -> Response:
        """A Blob's file at one size, for the file dialogs of Past requests, Recalls and Media look up (D144, D145):
        Serena's stored copy if it has one, otherwise the file from CollectionSpace by the Blob's Media record, not
        stored. "full" is the largest size the museum serves. Admins see recalled and restricted files too. Never
        cached."""
        museum = museum_of(request, session.tenant)
        if not is_csid(blob_csid):
            raise HTTPException(404, "No such Blob.")
        record = t.store.servability(museum.key, blob_csid)
        kind = record.kind if record else None
        if kind in NO_PREVIEW:
            raise HTTPException(404, NO_PREVIEW[kind])
        if size == "full":
            derivative: str | None = museum.derivatives[-1]
        elif size == "original":
            derivative = None
        elif size in museum.derivatives:
            derivative = size
        else:
            raise HTTPException(422, f"Not one of {museum.name}'s sizes.")
        if kind == "pdf":
            derivative = None  # a PDF has only its original file
        entry = cache_index.lookup(t.store, museum.key, blob_csid, museum.copy_of(derivative))
        if entry is not None and entry.content_type in PREVIEW_TYPES:
            obj = t.s3.get_object(Bucket=t.buckets[museum.key], Key=entry.key)
            return StreamingResponse(obj["Body"].iter_chunks(), media_type=entry.content_type,
                                     headers=PREVIEW_HEADERS)
        media = record.media_csid if record else None
        if blob_csid == museum.placeholder_blob_csid:
            return placeholder_preview(t.cspace, t.s3, t.buckets, museum, t.museum_settings.get(museum), derivative)
        if record is None and media is None and t.cspace is not None:
            try:
                media = t.cspace.get(museum.key).media_of_blob(blob_csid)
            except Exception as error:
                log.warning("no preview from CollectionSpace", extra={"museum": museum.key,
                                                                       "error": type(error).__name__})
                raise HTTPException(404, NO_CACHE_CSPACE_DOWN) from error
        if media is None:
            raise HTTPException(404, "Nothing to show: Serena has no cached copy, and CollectionSpace has no file "
                                     "with this CSID.")
        limit = t.museum_settings.get(museum).size_limit_mb.get(kind or "image", 0) * 1024 * 1024  # type: ignore[call-overload]
        return _from_collectionspace(t.cspace, museum.key, media, derivative, limit)

    @router.get("/lookup")
    def lookup(request: Request, session: SignedIn, t: Recalls_,
               q: Annotated[str, Query(min_length=1, max_length=2000)]) -> dict[str, Any]:
        """Why a file is or isn't served (D121), beside what CollectionSpace says now (D139); not audited (D123)."""
        museum = museum_of(request, session.tenant)
        try:
            return explain(museum, q, t.store, t.refreshes, t.cspace.get(museum.key) if t.cspace else None,
                           services(request).museums, t.museum_settings.get(museum).placeholder, t.clock())
        except LookupProblem as problem:
            raise HTTPException(422, str(problem)) from problem

    return router


def placeholder_preview(cspace: CSpaceClients | None, s3: Any, buckets: dict[str, str], museum: Museum,
                        settings: StartingSettings, derivative: str | None) -> Response:
    """The museum's placeholder image from where it's chosen to come (D329), for a size Serena has no cached copy of: an
    uploaded image's kept copy, or the file from CollectionSpace."""
    source = settings.placeholder
    if source is None:
        raise HTTPException(404, "Nothing to show: no picture is chosen for the placeholder image on the Settings "
                                 "page, so the public sees Serena's generic picture.")
    if source.upload is not None:
        obj = s3.get_object(Bucket=buckets[museum.key], Key=source.upload.kept_key)
        return StreamingResponse(obj["Body"].iter_chunks(), media_type=source.upload.content_type,
                                 headers=PREVIEW_HEADERS)
    return _from_collectionspace(cspace, museum.key, source.csid or "", derivative,
                                 settings.size_limit_mb["image"] * 1024 * 1024, by_blob=source.kind == "blob")


def _not_previewable(content_type: str) -> str:
    what = "The file is a TIFF" if content_type == "image/tiff" else (
        f"The file's type is {content_type}" if content_type else "The file has no content type")
    return f"{what}, which this page can't preview. That doesn't affect whether Serena serves it."


def _from_collectionspace(cspace: CSpaceClients | None, tenant: str, csid: str, derivative: str | None,
                          limit: int, by_blob: bool = False, few: bool = False) -> Response:
    """`csid`: a Media CSID, or with `by_blob` the Blob CSID chosen for the placeholder image (D330). `few`: one of the
    recall form's many thumbnails, within its few simultaneous calls (MON-118)."""
    if cspace is None:
        raise HTTPException(404, "Nothing to show: Serena has no cached copy, and CollectionSpace isn't "
                                 "configured here.")
    stack = contextlib.ExitStack()
    try:
        client = cspace.get(tenant)
        if few:
            stack.enter_context(client.admin_slots)
        fetched = stack.enter_context(client.fetch_blob(csid, derivative) if by_blob
                                      else client.fetch(csid, derivative))
    except Exception as error:
        stack.close()
        log.warning("no preview from CollectionSpace", extra={"museum": tenant, "error": type(error).__name__})
        raise HTTPException(404, NO_CACHE_CSPACE_DOWN) from error
    too_large = fetched.content_length is not None and limit and fetched.content_length > limit
    problem = None
    if fetched.status == 404:
        problem = "Nothing to show: CollectionSpace has no file at this size."
    elif fetched.status != 200:
        problem = f"Nothing to show: CollectionSpace didn't return the file (it answered {fetched.status})."
    elif too_large:
        problem = f"Nothing to show: the file is over the size limit ({limit // (1024 * 1024):,} MB)."
    elif fetched.content_type not in PREVIEW_TYPES:
        problem = _not_previewable(fetched.content_type)
    if problem is not None:
        stack.close()
        raise HTTPException(404, problem)

    def chunks() -> Iterator[bytes]:
        sent = 0
        try:
            for chunk in fetched.chunks():
                sent += len(chunk)
                if limit and sent > limit:
                    return
                yield chunk
        finally:
            stack.close()

    return StreamingResponse(chunks(), media_type=fetched.content_type, headers=PREVIEW_HEADERS)
