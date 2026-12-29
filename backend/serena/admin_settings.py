"""The admin app's Settings page (design: Admin web app, Records; decided October 12, 2026, D86 to D90, D97).

Each museum's settings have default values (the starting values in its YAML file); an admin's value, stored in the
Settings table, overrides one until it's removed ("Use default"). Every change needs a reason and is audited with the
value before and after. A change to the delta threshold or the audit log's retention also raises an alert, which the
worker emails: both weaken a protection. The app and the worker read the settings again within about a minute.

Where the placeholder image comes from is a setting too (decided October 14, 2026, D166 to D172; December 16, 2026,
D329 to D333): a Media record, a Blob, or an image the admin uploads. Serena checks it before saving it, and stores
every size again, indexing them under the placeholder's Blob only if all of them pass; "Use default" goes back to the
generic picture."""
from __future__ import annotations

import asyncio
import hashlib
import logging
import os
import re
import tempfile
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Annotated, Any, Literal
from urllib.parse import unquote

from fastapi import APIRouter, Depends, Header, HTTPException, Request
from fastapi.responses import Response, StreamingResponse
from pydantic import BaseModel, Field, ValidationError

from . import cache_index, placeholder, uploads
from .admin_api import SignedIn, changes, services
from .admin_recalls import PREVIEW_HEADERS, placeholder_preview
from .alerts import Alert, Alerts, Kind
from .audit import Action, Audit
from .csid import is_csid
from .cspace.client import CSpaceError, MediaRecord, MediaState
from .fetch import FetchedSizes, Fetcher
from .museum import (
    AUDIT_RETENTION_DAYS,
    SERVED_KINDS,
    SIZE_LIMIT_MB,
    Museum,
    PlaceholderSource,
    StartingSettings,
    UploadedImage,
)
from .museum_settings import MuseumSettings
from .museum_settings import merged as merge_settings
from .refreshes import PACIFIC
from .servability import placeholder_record
from .store import ServabilityRecord, Store

log = logging.getLogger("serena.admin")


# How people read each kind (D151; the admin app's KIND_WORDS): a label names "catalog card", never the raw "card".
# "audio", not the app's "audio file": the label goes on with "file".
KIND_WORDS = {"image": "image", "card": "catalog card", "3D": "3D model", "pdf": "PDF", "audio": "audio"}


@dataclass(frozen=True)
class Setting:
    name: str  # as in the API's path: a StartingSettings field, or size_limit_mb.<kind>
    group: str
    label: str
    alerted: bool = False  # weakening it weakens a protection: the team is emailed (D89, D97)


SETTINGS = (
    Setting("watchdog_deadline", "watchdog", "Deadline for today's refresh (HH:MM, Pacific)"),
    Setting("etl_poll_interval_seconds", "etl", "ETL poll interval (seconds)"),
    Setting("etl_step_timeout_seconds", "etl", "ETL step timeout (seconds)"),
    Setting("delta_threshold_percent", "check", "Delta threshold (%)", alerted=True),
    *(Setting(f"size_limit_mb.{kind}", "size_limits", f"Largest {KIND_WORDS[kind]} file fetched (MB)")
      for kind in SERVED_KINDS),
    Setting("audit_retention_days", "audit", "How long the audit log is kept (days)", alerted=True),
    Setting("placeholder_image", "placeholder", "Placeholder image"),
)
PLACEHOLDER = "placeholder_image"
# How it's stored: one of the first three, and the Media record's identification number with it (D329).
PLACEHOLDER_FIELDS = ("placeholder_media_csid", "placeholder_source_blob_csid", "placeholder_upload",
                      "placeholder_identification_number")
FILE_NAME = re.compile(r"[^\w .()-]")  # what an uploaded file's name may not keep
BY_NAME = {setting.name: setting for setting in SETTINGS}


@dataclass(frozen=True)
class Rule:
    """What a setting's value must be (D88), in a form the admin app checks before sending it and says in words when
    it isn't (decided October 20, 2026, D219 to D221). The bounds come from StartingSettings, so they can't drift."""
    kind: str  # whole (a whole number), number, time (HH:MM), choice (one of a list) or placeholder
    low: float | None = None
    high: float | None = None

    def words(self) -> str:
        if self.kind == "whole":
            return f"a whole number from {self.low:,g} to {self.high:,g}"
        if self.kind == "number":
            return f"a number from {self.low:,g} to {self.high:,g}"
        if self.kind == "time":
            return "a time as HH:MM, from 00:00 to 23:59"
        if self.kind == "choice":
            return f"one of {', '.join(f'{days:,}' for days in AUDIT_RETENTION_DAYS)}"
        return "a Media CSID, a Blob CSID or an image"


def _bounds(field: str) -> tuple[float, float]:
    """A StartingSettings field's ge and le."""
    low: float | None = None
    high: float | None = None
    for constraint in StartingSettings.model_fields[field].metadata:
        low = getattr(constraint, "ge", low)
        high = getattr(constraint, "le", high)
    if low is None or high is None:
        raise ValueError(f"{field} has no bounds")
    return low, high


RULES = {
    "watchdog_deadline": Rule("time"),
    "etl_poll_interval_seconds": Rule("whole", *_bounds("etl_poll_interval_seconds")),
    "etl_step_timeout_seconds": Rule("whole", *_bounds("etl_step_timeout_seconds")),
    "delta_threshold_percent": Rule("number", *_bounds("delta_threshold_percent")),
    **{f"size_limit_mb.{kind}": Rule("whole", *SIZE_LIMIT_MB) for kind in SERVED_KINDS},
    "audit_retention_days": Rule("choice"),
    PLACEHOLDER: Rule("placeholder"),
}


@dataclass
class SettingsServices:
    museum_settings: MuseumSettings
    store: Store
    alerts: Alerts  # the app's: records alerts; the worker emails them
    audit: Audit
    clock: Callable[[], datetime] = lambda: datetime.now(UTC)
    fetcher: Fetcher | None = None  # the placeholder image's files, and CollectionSpace through its clients


def settings_services(request: Request) -> SettingsServices:
    found: SettingsServices = request.app.state.admin_settings
    return found


Settings_ = Annotated[SettingsServices, Depends(settings_services)]


class Change(BaseModel):
    value: str | int | float
    reason: str = Field(min_length=1, max_length=500)


class PlaceholderChange(BaseModel):
    source: Literal["media", "blob"]
    csid: str = Field(min_length=1, max_length=100)
    reason: str = Field(min_length=1, max_length=500)


class Reason(BaseModel):
    reason: str = Field(min_length=1, max_length=500)


def placeholder_value(settings: StartingSettings) -> dict[str, Any] | None:
    """Where the placeholder image comes from, as the Settings page shows it (D329); None: the generic picture."""
    source = settings.placeholder
    if source is None:
        return None
    if source.upload is not None:
        return {"source": "upload", **source.upload.model_dump(exclude={"kept_sha256"})}
    number = settings.placeholder_identification_number if source.kind == "media" else None
    return {"source": source.kind, "csid": source.csid, "identification_number": number}


def value_of(settings: StartingSettings, name: str) -> Any:
    if name == PLACEHOLDER:
        return placeholder_value(settings)
    if name.startswith("size_limit_mb."):
        return settings.size_limit_mb[name.split(".", 1)[1]]  # type: ignore[index]
    return getattr(settings, name)


def merged(museum: Museum, overrides: dict[str, Any]) -> StartingSettings:
    return merge_settings(museum.settings, overrides)


def with_value(museum: Museum, overrides: dict[str, Any], name: str, value: Any) -> dict[str, Any]:
    """The admin's values with `name` set to `value`; a value equal to the starting value removes the admin's."""
    updated = dict(overrides)
    starting = museum.settings
    if name.startswith("size_limit_mb."):
        kind = name.split(".", 1)[1]
        limits = {**starting.size_limit_mb, **(updated.get("size_limit_mb") or {})}
        limits[kind] = value
        if limits == dict(starting.size_limit_mb):
            updated.pop("size_limit_mb", None)
        else:
            updated["size_limit_mb"] = limits
    elif value == getattr(starting, name):
        updated.pop(name, None)
    else:
        updated[name] = value
    return updated


def _listed(names: tuple[str, ...]) -> str:
    return names[0] if len(names) == 1 else f"{', '.join(names[:-1])} or {names[-1]}"


def _clean(text: str) -> str:
    return " ".join(text.split())


def create_router() -> APIRouter:
    router = APIRouter(prefix="/admin/v1/museums/{tenant}")

    def describe(st: SettingsServices, museum: Museum) -> dict[str, Any]:
        overrides, _ = st.store.settings_with_version(museum.key)
        try:
            current = merged(museum, overrides)
        except ValidationError:
            current = museum.settings  # as the app and worker do: an invalid admin value isn't used
        now = st.clock()
        removed = st.audit.count_before(museum.key, {days: now - timedelta(days=days) for days in AUDIT_RETENTION_DAYS})
        return {
            "settings": [{"name": s.name, "group": s.group, "label": s.label, "value": value_of(current, s.name),
                          "default": value_of(museum.settings, s.name),
                          "changed": value_of(current, s.name) != value_of(museum.settings, s.name),
                          # What the value must be (D219): the admin app checks it on Save and shows it as the hint.
                          "kind": RULES[s.name].kind, "min": RULES[s.name].low, "max": RULES[s.name].high}
                         for s in SETTINGS],
            # The Blob the museum's ETL lists for its placeholder image (its configuration), if it uses one, and what
            # an uploaded image may be (D331), which the page says and checks before sending one.
            "placeholder": {"blob_csid": museum.placeholder_blob_csid, "upload_max_mb": placeholder.UPLOAD_MAX_MB,
                            "upload_max_side": placeholder.MAX_SIDE},
            "audit_retention_choices": [{"days": days, "entries_removed": removed[days]}
                                        for days in AUDIT_RETENTION_DAYS]}

    def check_source(st: SettingsServices, museum: Museum, source: PlaceholderSource) -> MediaRecord | None:
        """D170, D330: the Media record must exist, not be soft-deleted, and have a file; a Blob must exist and not be
        soft-deleted. Returns the Media record (None for a Blob)."""
        if st.fetcher is None:
            raise HTTPException(503, "CollectionSpace isn't configured here, so this can't be checked.")
        what = "record" if source.kind == "media" else "Blob"
        try:
            client = st.fetcher.clients.get(museum.key)
            if source.kind == "blob":
                state, record = client.blob_state(source.csid or ""), None
            else:
                record = client.media_record(source.csid or "")
                state = record.state
        except CSpaceError as error:
            log.warning("placeholder image: CollectionSpace not asked", extra={
                "museum": museum.key, "error": type(error).__name__, "status": error.status})
            if error.status in (401, 403):
                raise HTTPException(422, f"CollectionSpace refused to let Serena's account read this {what}, so it "
                                         "can't be used.") from error
            raise HTTPException(503, f"CollectionSpace can't be reached right now, so the {what} can't be checked. "
                                     "Try again in a minute.") from error
        if source.kind == "blob":
            if state is MediaState.GONE:
                raise HTTPException(422, "CollectionSpace has no Blob with this CSID.")
            if state is MediaState.DELETED:
                raise HTTPException(422, "This Blob is soft-deleted in CollectionSpace.")
            return None
        if state is MediaState.GONE:
            raise HTTPException(422, "CollectionSpace has no Media record with this CSID.")
        if state is MediaState.DELETED:
            raise HTTPException(422, "This Media record is soft-deleted in CollectionSpace.")
        if record is None or not record.blob_csid:
            raise HTTPException(422, "This Media record has no file in CollectionSpace.")
        return record

    def set_placeholder(request: Request, session: Any, st: SettingsServices, source: PlaceholderSource | None,
                        reason: str) -> dict[str, Any]:
        """Chooses where the placeholder image comes from (D329), or with None goes back to the generic picture. In
        this order, so a source that won't do, or another admin's change meanwhile, leaves the current picture as it
        is: the source is checked, every size is stored, the setting is saved, and only then is the new picture
        indexed, so served (D172)."""
        museum = services(request).museums[session.tenant]
        overrides, version = st.store.settings_with_version(museum.key)
        try:
            current = merged(museum, overrides)
        except ValidationError:
            current = museum.settings
        before = current.placeholder
        updated = {name: value for name, value in overrides.items() if name not in PLACEHOLDER_FIELDS}
        details: dict[str, Any] = {"before": before.words() if before else None,
                                   "after": source.words() if source else None, "reason": reason}
        warning, note, fetched = None, None, None
        blob = museum.placeholder_blob_csid
        if source is None:
            details["default_value"] = True
        elif source.upload is not None:
            updated["placeholder_upload"] = source.upload.model_dump()
            details.update(file_name=source.upload.file_name, content_type=source.upload.content_type,
                           bytes=source.upload.bytes, sha256=source.upload.sha256)
        else:
            record = check_source(st, museum, source)
            theirs = source.csid if record is None else record.blob_csid
            if blob is not None and theirs != blob:
                subject = "This Blob" if record is None else f"This Media record's Blob ({theirs})"
                warning = (f"{subject} isn't the one the ETL lists for the placeholder image ({blob}). Serena serves "
                           f"this {'Blob' if record is None else 'record'}'s picture anyway.")
            if record is None:
                updated["placeholder_source_blob_csid"] = source.csid
            else:
                updated["placeholder_media_csid"] = source.csid
                if record.identification_number:
                    updated["placeholder_identification_number"] = record.identification_number
                    details["identification_number"] = record.identification_number
        if source is not None and blob is not None:  # otherwise nothing lists a placeholder for this museum yet
            fetched = store_sizes(st, museum, blob, source)
            details["fetched"] = [size or "original" for size in fetched.entries]
            if fetched.made and source.upload is None:
                details["made_from_original"] = list(fetched.made)
                note = (f"CollectionSpace has no {_listed(fetched.made)} of this image, so Serena made "
                        f"{'it' if len(fetched.made) == 1 else 'them'} from the original.")
        if not st.store.put_settings_overrides(museum.key, updated, version):
            raise HTTPException(409, "Another admin changed this museum's settings just now: reload and try again.")
        if fetched is not None and blob is not None and st.fetcher is not None:
            st.fetcher.index_all(museum, blob, fetched)
        st.museum_settings.forget(museum.key)
        st.audit.record(museum.key, session.user, Action.SETTINGS_CHANGE, PLACEHOLDER, details)
        log.info("setting changed", extra={"museum": museum.key, "setting": PLACEHOLDER,
                                           "source": source.kind if source else None})
        answer = describe(st, museum)
        if warning:
            answer["warning"] = warning
        if note:
            answer["note"] = note
        return answer

    def store_sizes(st: SettingsServices, museum: Museum, blob: str, source: PlaceholderSource) -> FetchedSizes:
        """Every size the museum serves, the original included if it serves it (D172)."""
        if st.fetcher is None:
            raise HTTPException(503, "CollectionSpace isn't configured here, so this can't be checked.")
        sizes: list[str | None] = [None, *museum.derivatives] if museum.original else list(museum.derivatives)
        record = placeholder_record(ServabilityRecord(museum.key, blob, None, "image", "public"), source)
        fetched = st.fetcher.fetch_all(museum, record, sizes)
        if isinstance(fetched, tuple):
            size, why = fetched
            raise HTTPException(422, f"Its {size or 'original'} file can't be served ({why.value.replace('_', ' ')}), "
                                     "so the setting wasn't changed.")
        return fetched

    def keep_upload(request: Request, session: Any, st: SettingsServices, received: uploads.ReceivedFile,
                    file_name: str, reason: str) -> dict[str, Any]:
        """Checks an uploaded image, keeps Serena's copy of it (D331, D332), and makes it the placeholder image."""
        if st.fetcher is None or session.tenant not in st.fetcher.buckets:
            raise HTTPException(503, "Serena has no bucket for this museum.")
        handle, copy = tempfile.mkstemp(prefix="upload-", dir=services(request).settings.upload_dir)
        os.close(handle)
        try:
            try:
                kept = placeholder.keep_copy(received.path, copy)
            except placeholder.NotUsable as error:
                raise HTTPException(422, str(error)) from error
            with open(copy, "rb") as file:
                kept_sha256 = hashlib.file_digest(file, "sha256").hexdigest()
            st.fetcher.keep_upload(session.tenant, copy, kept_sha256, kept.content_type)
        finally:
            os.unlink(copy)
        upload = UploadedImage(file_name=file_name, content_type=kept.content_type, bytes=received.size,
                               sha256=received.sha256, width=kept.width, height=kept.height, kept_sha256=kept_sha256,
                               uploaded_at=st.clock().astimezone(UTC).strftime(cache_index.STAMP))
        return set_placeholder(request, session, st, PlaceholderSource("upload", upload=upload), reason)

    def change(request: Request, session: Any, st: SettingsServices, name: str, value: Any, reason: str,
               to_default: bool) -> dict[str, Any]:
        admin = services(request)
        setting = BY_NAME.get(name)
        if setting is None:
            raise HTTPException(404, "No such setting.")
        if name == PLACEHOLDER:
            return set_placeholder(request, session, st, None, reason)  # put_placeholder takes the other values
        museum = admin.museums[session.tenant]
        overrides, version = st.store.settings_with_version(museum.key)
        try:
            before = value_of(merged(museum, overrides), name)
        except ValidationError:
            before = value_of(museum.settings, name)
        if to_default:
            value = value_of(museum.settings, name)
        updated = with_value(museum, overrides, name, value)
        try:
            after = value_of(merged(museum, updated), name)
        except ValidationError:
            # In words, not pydantic's (D221): "Delta threshold (%): give a number from 0.1 to 100."
            raise HTTPException(422, f"{setting.label}: give {RULES[name].words()}.") from None
        updated = with_value(museum, overrides, name, after)  # stored as the validated value (a number, not text)
        if not st.store.put_settings_overrides(museum.key, updated, version):
            raise HTTPException(409, "Another admin changed this museum's settings just now: reload and try again.")
        st.museum_settings.forget(museum.key)
        details = {"before": before, "after": after, "reason": reason}
        if to_default:
            details["default_value"] = True
        st.audit.record(museum.key, session.user, Action.SETTINGS_CHANGE, name, details)
        if setting.alerted and before != after:
            at = st.clock().astimezone(UTC).isoformat(timespec="seconds")
            st.alerts.raise_(Alert(museum.key, st.clock().astimezone(PACIFIC).date().isoformat(),
                                   Kind.SETTING_CHANGED, name,
                                   f"An admin changed a setting for {museum.name}: {setting.label}, from {before} "
                                   f"to {after}. Reason: {reason}", instance=at))
        log.info("setting changed", extra={"museum": museum.key, "setting": name})
        return describe(st, museum)

    @router.get("/settings")
    def get_settings(request: Request, session: SignedIn, st: Settings_) -> dict[str, Any]:
        return describe(st, services(request).museums[session.tenant])

    @router.put("/settings/placeholder_image", dependencies=[Depends(changes)])
    def put_placeholder(body: PlaceholderChange, request: Request, session: SignedIn,
                        st: Settings_) -> dict[str, Any]:
        """The placeholder image from a Media record or a Blob in the museum's CollectionSpace (D329)."""
        csid = body.csid.strip()
        if not is_csid(csid):
            raise HTTPException(422, f"Give a {'Media' if body.source == 'media' else 'Blob'} CSID.")
        return set_placeholder(request, session, st, PlaceholderSource(body.source, csid), _clean(body.reason))

    @router.put("/settings/placeholder_image/upload", dependencies=[Depends(changes)])
    async def upload_placeholder(request: Request, session: SignedIn, st: Settings_,
                                 x_file_name: Annotated[str, Header(max_length=600)] = "",
                                 x_reason: Annotated[str, Header(max_length=1600)] = "") -> dict[str, Any]:
        """The placeholder image from a file the admin uploads: the body is the file itself (D329, D331). The name and
        the reason are sent URL-encoded, since a header carries only ASCII."""
        reason = _clean(unquote(x_reason))
        if not reason or len(reason) > 500:
            raise HTTPException(422, "Give a reason, up to 500 characters.")
        name = FILE_NAME.sub("", os.path.basename(unquote(x_file_name)))[:120].strip() or "the image"
        most = placeholder.UPLOAD_MAX_MB * placeholder.MB
        too_large = HTTPException(413, f"This file is over {placeholder.UPLOAD_MAX_MB} MB.")
        length = request.headers.get("content-length", "")
        if length.isdigit() and int(length) > most:
            raise too_large
        try:
            received = await uploads.receive_file(request.stream(), max_bytes=most,
                                                  directory=services(request).settings.upload_dir)
        except uploads.TooLarge:
            raise too_large from None
        try:
            return await asyncio.to_thread(keep_upload, request, session, st, received, name, reason)
        finally:
            os.unlink(received.path)

    @router.get("/settings/placeholder_image/preview")
    def preview_placeholder(request: Request, session: SignedIn, st: Settings_) -> Response:
        """The placeholder image as it's served now, small, for the Settings page: Serena's cached copy, or, while the
        museum's ETL lists no placeholder, from where it will come. Never cached."""
        museum = services(request).museums[session.tenant]
        settings = st.museum_settings.get(museum)
        if st.fetcher is None or settings.placeholder is None:
            raise HTTPException(404, "No picture is chosen for the placeholder image.")
        size = "Small" if "Small" in museum.derivatives else museum.derivatives[-1]
        blob = museum.placeholder_blob_csid
        entry = cache_index.lookup(st.store, museum.key, blob, museum.copy_of(size)) if blob else None
        if entry is None:
            return placeholder_preview(st.fetcher.clients, st.fetcher.s3, st.fetcher.buckets, museum, settings, size)
        obj = st.fetcher.s3.get_object(Bucket=st.fetcher.buckets[museum.key], Key=entry.key)
        return StreamingResponse(obj["Body"].iter_chunks(), media_type=entry.content_type, headers=PREVIEW_HEADERS)

    @router.put("/settings/{name}", dependencies=[Depends(changes)])
    def put_setting(name: str, body: Change, request: Request, session: SignedIn, st: Settings_) -> dict[str, Any]:
        value = body.value.strip() if isinstance(body.value, str) else body.value
        return change(request, session, st, name, value, _clean(body.reason), to_default=False)

    @router.post("/settings/{name}/reset", dependencies=[Depends(changes)])
    def reset_setting(name: str, body: Reason, request: Request, session: SignedIn, st: Settings_) -> dict[str, Any]:
        """"Use default" (D90): removes the admin's value for this setting."""
        return change(request, session, st, name, None, _clean(body.reason), to_default=True)

    return router
