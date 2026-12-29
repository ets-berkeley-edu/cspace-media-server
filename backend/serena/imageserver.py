"""The legacy imageserver paths, and the same keyed by Media CSID (design: Serving a request); and the staff paths
(design: Internal images for signed-in staff), which answer only a portal's staff link.

Every request is answered with a 302: to a signed URL when the file may be served, otherwise to the museum's
unavailable image with Cache-Control: no-store. Never an error page: when Serena can't decide, it doesn't serve."""
from __future__ import annotations

import asyncio
import contextlib
import logging
import re
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from importlib import resources

from botocore.exceptions import ClientError
from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import RedirectResponse, Response, StreamingResponse
from starlette.convertors import Convertor, register_url_convertor

from . import (
    cache_index,
    fetch,
    internal_images,
    logs,
    paths,
    request_origin,
    servability,
    signed_links,
    signing,
    staff_links,
    viewing,
)
from .cspace.client import CSpaceError
from .museum import Museum
from .unserved import Reason, Recorder, report

log = logging.getLogger("serena.imageserver")
class _AnyPath(Convertor[str]):
    """Starlette's `path`, but matching line breaks too (MON-61). Its `.*` stops at one, so a path with an encoded
    line break missed the image path route and got the plain 404, and one ending in a line break matched as the path
    without it (a regular expression's `$` matches before a final line break)."""

    regex = "(?s:.*)"

    def convert(self, value: str) -> str:
        return value

    def to_string(self, value: str) -> str:
        return value


register_url_convertor("anypath", _AnyPath())

router = APIRouter()

DEFAULT = "default"  # the unavailable image for a museum Serena doesn't serve
_SVG = resources.files("serena.static").joinpath("unavailable.svg").read_bytes()
# The generic "Image restricted" picture, served for a placeholder image that no source is chosen for (D168).
_PLACEHOLDER_SVG = resources.files("serena.static").joinpath("placeholder.svg").read_bytes()
# CORS (D205, decided December 7, 2026): every answer a viewer may read from script carries this, the 302s included,
# since a browser following a cross-origin redirect stops at a hop without it. Any origin, without credentials: the
# signed URLs carry the authorization and no cookie is involved, and after a cross-origin redirect the browser sends
# Origin: null, so no list of portals could match. CloudFront adds the same to the files it delivers (D205).
CORS = {"Access-Control-Allow-Origin": "*"}
NO_STORE = "no-store"
STAFF_NO_STORE = "private, no-store"  # every answer on the staff paths
# Staff requests are answered on threads of their own: one that isn't public waits for CollectionSpace each time, and a
# page of them must not hold the threads that answer the public.
STAFF_THREADS = 16
# Why a file isn't public, though staff may see it: not in the ETL list, listed as restricted, or recalled.
INTERNAL = frozenset({Reason.NOT_LISTED, Reason.RESTRICTED, Reason.RECALLED})


@dataclass(frozen=True)
class Staff:
    """A request on the staff paths. Its log lines say so ("staff": true), with the portal and key of a valid link;
    never the signature or the person's code, which only the viewing record gets."""
    kid: str | None = None
    portal: str | None = None
    person: str | None = field(default=None, repr=False)

    @property
    def mark(self) -> dict[str, object]:
        return {"staff": True, **({"portal": self.portal} if self.portal else {})}


_SVG_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    # An SVG opened on its own is a document: let it run nothing and load nothing.
    "Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'",
    **CORS,
}


def unavailable_url(base_url: str, tenant: str | None) -> str:
    """Where the museum's unavailable image is: <base>/<tenant>/unavailable.svg, served by CloudFront without a
    signature. With no base URL (local development, tests), Serena serves it itself at /unavailable/<tenant>.svg."""
    name = tenant or DEFAULT
    return f"{base_url}/{name}/unavailable.svg" if base_url else f"/unavailable/{name}.svg"


def placeholder_url(base_url: str) -> str:
    """Where the generic placeholder picture is (D168): <base>/default/placeholder.svg beside the unavailable images,
    served by CloudFront without a signature; locally, Serena serves it at /placeholder.svg."""
    return f"{base_url}/default/placeholder.svg" if base_url else "/placeholder.svg"


def _log_path(request: Request) -> str:
    return paths.request_log_path(request.scope["path"], request.url.path)


def _unavailable(request: Request, tenant: str | None, reason: Reason, kind: str | None = None,
                 details: dict[str, object] | None = None, staff: Staff | None = None) -> RedirectResponse:
    """The unavailable image; for a placeholder image that no source is chosen for, the generic picture (D168).
    Either way no-store, so a change takes effect at once. `details`: a cspace error's, for its line (MON-74)."""
    report(_recorder(request), tenant, reason, _log_path(request), kind,
           {**request_origin.origin(request.headers), **(details or {}), **(staff.mark if staff else {})})
    base = request.app.state.settings.unavailable_base_url
    url = placeholder_url(base) if reason is Reason.PLACEHOLDER_NOT_SET else unavailable_url(base, tenant)
    return RedirectResponse(url, status_code=302,
                            headers={"Cache-Control": STAFF_NO_STORE if staff else NO_STORE, **CORS})


def _redirect(request: Request, tenant: str, entry: cache_index.Entry, signed_kid: str | None = None,
              kind: str | None = None, cache: str = "hit", size: str = "original",
              staff: Staff | None = None, record: Callable[[datetime], bool] | None = None) -> Response:
    """302 to a signed URL for the stored object (design: Signed URLs, Responses). The URL is never logged. A restricted
    file served on a portal's signed link gets Cache-Control: no-store, so the browser asks again next time.

    The "served" line is what the admin app's Past requests page reads (D103): the path (from paths.log_path(), so
    without the PDF link suffix or a query string), the size (a derivative, or "original"), the kind, the cache (hit,
    or miss when it was just fetched) and whether a signed link was used, and where the request came from (MON-74).

    `record` saves the viewing record of an internal file, which isn't sent without one (MON-129)."""
    signer: signing.Signer | None = request.app.state.signer
    if signer is None:
        log.warning("no signer configured: set SERENA_CDN_BASE_URL and SERENA_CLOUDFRONT_KEY_SECRET_ID")
        return _unavailable(request, tenant, Reason.DELIVERY_NOT_SET_UP, kind, staff=staff)
    now = datetime.now(UTC)
    expires = signing.internal_expiry(now) if entry.internal else signing.expiry(now)
    try:
        url = signer.url(tenant, entry.key, expires)
    except signing.KeyNotReady:
        log.warning("the CloudFront signing key has no key ID yet: ./serena aws cdn-key finishes it")
        return _unavailable(request, tenant, Reason.DELIVERY_NOT_SET_UP, kind, staff=staff)
    if entry.internal and (record is None or not record(now)):  # no internal image without its viewing record
        return _unavailable(request, tenant, Reason.INTERNAL_ERROR, kind, staff=staff)
    served = {**request_origin.origin(request.headers), "museum": tenant, "path": _log_path(request),
              "size": size, "kind": kind, "cache": cache, "signed": signed_kid is not None or staff is not None}
    if staff is not None:
        log.info("served", extra={**served, **staff.mark, "kid": staff.kid,
                                  **({"internal": True} if entry.internal else {})})
        return RedirectResponse(url, status_code=302, headers={"Cache-Control": STAFF_NO_STORE, **CORS})
    if signed_kid is not None:
        log.info("served", extra={**served, "kid": signed_kid})
        return RedirectResponse(url, status_code=302, headers={"Cache-Control": "no-store", **CORS})
    log.info("served", extra=served)
    max_age = max(expires - int(now.timestamp()), 0)
    return RedirectResponse(url, status_code=302, headers={"Cache-Control": f"private, max-age={max_age}", **CORS})


def _vouch(request: Request, tenant: str, blob_csid: str) -> Callable[[], signed_links.Verdict]:
    """Checks the request's signed link, when servability asks (design: Signed links). exp, uid and sig are never
    logged."""
    def check() -> signed_links.Verdict:
        keys: signed_links.SigningKeys = request.app.state.signing_keys
        return signed_links.verify(keys, tenant, blob_csid, _signature_parameters(request),
                                   int(datetime.now(UTC).timestamp()))
    return check


def _signature_parameters(request: Request) -> dict[str, list[str]]:
    return {name: request.query_params.getlist(name) for name in signed_links.PARAMETERS}


def _recorder(request: Request) -> Recorder | None:
    recorder: Recorder | None = request.app.state.unserved
    return recorder


@router.api_route("/{tenant}/imageserver/{rest:anypath}", methods=["GET", "HEAD"], include_in_schema=False)
def imageserver(request: Request, tenant: str, rest: str) -> Response:
    # Every line logged while answering it carries its request ID (MON-74).
    token = logs.REQUEST_ID.set(request_origin.request_id(request.headers))
    try:
        return _answer(request, tenant, rest)
    finally:
        logs.REQUEST_ID.reset(token)


@router.api_route("/{tenant}/staffimages/{rest:anypath}", methods=["GET", "HEAD"], include_in_schema=False)
async def staffimages(request: Request, tenant: str, rest: str) -> Response:
    return await asyncio.get_running_loop().run_in_executor(request.app.state.staff_threads, _staffimages, request,
                                                            tenant, rest)


def _staffimages(request: Request, tenant: str, rest: str) -> Response:
    token = logs.REQUEST_ID.set(request_origin.request_id(request.headers))
    try:
        return _answer_staff(request, tenant, rest)
    finally:
        logs.REQUEST_ID.reset(token)


def _answer(request: Request, tenant: str, rest: str) -> Response:
    museums: dict[str, Museum] = request.app.state.museums
    museum = museums.get(tenant)
    if museum is None:
        return _unavailable(request, None, Reason.UNKNOWN_MUSEUM)
    # From here on the museum's name comes from its configuration, not the path: the same text, but no address Serena
    # redirects to (the unavailable image, a signed URL) is ever built from what the request says.
    tenant = museum.key
    try:
        parsed = paths.parse(museum, rest)
        if isinstance(parsed, paths.Refused):
            return _unavailable(request, tenant, parsed.reason)
        if isinstance(parsed, paths.MediaRequest):
            # By Media CSID (D174 to D177): its listed Blob, with the Blob request's checks; public files only.
            resolved, decision = servability.resolve(museum, parsed, request.app.state.store)
            kind = decision.record.kind if decision.record is not None else None
            if resolved is None or decision.reason is not None:
                return _unavailable(request, tenant, decision.reason or Reason.NOT_LISTED, kind)
            parsed = resolved  # the same cache entries as the Blob's own URL (D176)
        else:
            placeholder = request.app.state.museum_settings.get(museum).placeholder
            decision = servability.decide(museum, parsed, request.app.state.store,
                                          _vouch(request, tenant, parsed.blob_csid), placeholder)
            kind = decision.record.kind if decision.record is not None else None
            if decision.reason is not None:
                return _unavailable(request, tenant, decision.reason, kind)
        return _deliver(request, museum, parsed, decision)
    except signed_links.SigningKeysUnavailable:
        # Already logged, with the museum; fail closed (design: Signed links).
        return _unavailable(request, tenant, Reason.INTERNAL_ERROR)
    except Exception:
        log.exception("internal error", extra={"museum": tenant, "path": _log_path(request)})
        return _unavailable(request, tenant, Reason.INTERNAL_ERROR)


def _deliver(request: Request, museum: Museum, parsed: paths.BlobRequest, decision: servability.Decision,
             staff: Staff | None = None) -> Response:
    """A servable file: from its stored copy, or fetched now (design: The steps, steps 3 to 6)."""
    tenant = museum.key
    kind = decision.record.kind if decision.record is not None else None
    if staff is not None and museum.watermark_of(parsed.derivative):
        # Not settled yet: whether staff should see the watermark (design: Open questions).
        return _unavailable(request, tenant, Reason.WATERMARK_NOT_BUILT, kind, staff=staff)
    copy = museum.copy_of(parsed.derivative)  # the watermarked copy, for a size the museum watermarks
    entry = cache_index.lookup(request.app.state.store, tenant, parsed.blob_csid, copy)
    cache = "hit"
    if entry is None and decision.record is not None:
        # A miss: the light check, then fetch, check and store (design: The steps, steps 4 and 5).
        build = request.app.state.settings.build  # for a cspace error's line (MON-74)
        details: dict[str, object] = {"build": build} if build else {}
        share = _staff_share(request, tenant) if staff is not None else contextlib.nullcontext()
        with share:
            fetched = request.app.state.fetcher.get(museum, decision.record, parsed.derivative, details)
        if isinstance(fetched, Reason):
            return _unavailable(request, tenant, fetched, kind, details if fetched is Reason.CSPACE_ERROR else None,
                                staff)
        entry = fetched
        cache = "miss"
    if entry is None:
        return _unavailable(request, tenant, Reason.INTERNAL_ERROR, kind, staff=staff)
    if cache == "hit":
        cache_index.served(request.app.state.store, tenant, parsed.blob_csid, copy, entry, datetime.now(UTC))
    return _redirect(request, tenant, entry, decision.signed_kid, kind, cache, parsed.derivative or "original",
                     staff)


def _staff_share(request: Request, tenant: str) -> contextlib.AbstractContextManager[None]:
    """The staff's share of the museum's CollectionSpace calls, for a public file staff ask for first too."""
    try:
        share: contextlib.AbstractContextManager[None] = request.app.state.fetcher.clients.get(tenant).staff_slots
    except CSpaceError:  # the fetch says so
        return contextlib.nullcontext()
    return share


def _deliver_internal(request: Request, museum: Museum, parsed: paths.BlobRequest, decision: servability.Decision,
                      staff: Staff) -> Response:
    """A file that isn't public, for a valid staff request (design: Finding the file, steps 2 and 3)."""
    listed = decision.record
    kind = listed.kind if listed is not None else None
    if museum.watermark_of(parsed.derivative):
        return _unavailable(request, museum.key, Reason.WATERMARK_NOT_BUILT, kind, staff=staff)
    build = request.app.state.settings.build
    details: dict[str, object] = {"build": build} if build else {}
    images: internal_images.InternalImages = request.app.state.internal_images
    found = images.get(museum, parsed, listed.media_csid if listed is not None else None, details)
    if isinstance(found, Reason):
        return _unavailable(request, museum.key, found, kind, details if found is Reason.CSPACE_ERROR else None, staff)
    if found.cache == "hit":
        cache_index.served(request.app.state.store, museum.key, parsed.blob_csid, parsed.derivative, found.entry,
                           datetime.now(UTC))
    size, media_csid = parsed.derivative or "original", found.media_csid

    def record(now: datetime) -> bool:
        return staff.portal is not None and staff.person is not None and viewing.save(
            request.app.state.store, museum.key, staff.portal, staff.person, parsed.blob_csid, media_csid, size, now,
            request.app.state.settings.viewing_record_days)

    return _redirect(request, museum.key, found.entry, kind=kind or fetch.KIND_OF_TYPE.get(found.entry.content_type),
                     cache=found.cache, size=size, staff=staff, record=record)


def _answer_staff(request: Request, tenant: str, rest: str) -> Response:
    """A staff request: nothing without a valid staff link (design: Internal images for signed-in staff). With one, a
    public file as the public gets it, from the same stored copy, and otherwise an internal one."""
    museums: dict[str, Museum] = request.app.state.museums
    museum = museums.get(tenant)
    staff = Staff()
    if museum is None:
        return _unavailable(request, None, Reason.UNKNOWN_MUSEUM, staff=staff)
    tenant = museum.key  # as in _answer: never the request's text in an address
    try:
        parsed = paths.parse_staff(museum, rest)
        if isinstance(parsed, paths.Refused):
            return _unavailable(request, tenant, parsed.reason, staff=staff)
        verdict = staff_links.verify(request.app.state.staff_keys, tenant, rest, _signature_parameters(request),
                                     int(datetime.now(UTC).timestamp()))
        if verdict.reason is not None:
            return _unavailable(request, tenant, verdict.reason, staff=staff)
        staff = Staff(verdict.kid, verdict.portal, verdict.person)
        placeholder = request.app.state.museum_settings.get(museum).placeholder
        decision = servability.decide(museum, parsed, request.app.state.store, placeholder=placeholder, staff=True)
        if decision.reason in INTERNAL:
            return _deliver_internal(request, museum, parsed, decision, staff)
        if decision.reason is not None:
            kind = decision.record.kind if decision.record is not None else None
            return _unavailable(request, tenant, decision.reason, kind, staff=staff)
        return _deliver(request, museum, parsed, decision, staff)
    except signed_links.SigningKeysUnavailable:
        return _unavailable(request, tenant, Reason.INTERNAL_ERROR, staff=staff)  # already logged; fail closed
    except Exception:
        log.exception("internal error", extra={"museum": tenant, "path": _log_path(request), **staff.mark})
        return _unavailable(request, tenant, Reason.INTERNAL_ERROR, staff=staff)


@router.get("/unavailable/{name}.svg", include_in_schema=False)
def unavailable_image(request: Request, name: str) -> Response:
    """The unavailable image, for local development and tests only: in AWS, CloudFront serves it."""
    if name != DEFAULT and name not in request.app.state.museums:
        raise HTTPException(404)
    return Response(_SVG, media_type="image/svg+xml", headers={"Cache-Control": "public, max-age=300", **_SVG_HEADERS})


@router.get("/placeholder.svg", include_in_schema=False)
def placeholder_image() -> Response:
    """The generic placeholder picture, for local development and tests only: in AWS, CloudFront serves it."""
    return Response(_PLACEHOLDER_SVG, media_type="image/svg+xml",
                    headers={"Cache-Control": "public, max-age=300", **_SVG_HEADERS})


@router.get(signing.LocalSigner.PREFIX + "/{tenant}/internal/objects/{sha256}", include_in_schema=False)
def local_cdn_internal(request: Request, tenant: str, sha256: str, Expires: int = 0, Signature: str = "") -> Response:
    """local_cdn, for an internal file."""
    return local_cdn(request, tenant, sha256, Expires, Signature, internal=True)


@router.get(signing.LocalSigner.PREFIX + "/{tenant}/objects/{sha256}", include_in_schema=False)
def local_cdn_public(request: Request, tenant: str, sha256: str, Expires: int = 0, Signature: str = "") -> Response:
    return local_cdn(request, tenant, sha256, Expires, Signature)


def local_cdn(request: Request, tenant: str, sha256: str, Expires: int, Signature: str,
              internal: bool = False) -> Response:
    """Local development only (SERENA_LOCAL_CDN, which needs DynamoDB Local): stands in for CloudFront, checking
    the local signature and serving the object from the museum's bucket. In AWS this route answers 404."""
    signer = request.app.state.signer
    if not isinstance(signer, signing.LocalSigner) or tenant not in request.app.state.museums:
        raise HTTPException(404)
    key = cache_index.object_key(sha256, internal)
    if not signer.valid(tenant, key, Expires, Signature, datetime.now(UTC)):
        return Response(status_code=403)
    wanted = _byte_range(request.headers.get("range"))
    try:
        obj = request.app.state.s3.get_object(Bucket=request.app.state.settings.buckets[tenant], Key=key,
                                              **({"Range": wanted} if wanted else {}))
    except ClientError as error:
        if error.response.get("Error", {}).get("Code") == "InvalidRange":
            return Response(status_code=416, headers={"Accept-Ranges": "bytes", **CORS})
        raise
    headers = {"Cache-Control": obj.get("CacheControl") or "private, max-age=900", "Accept-Ranges": "bytes",
               "Content-Length": str(obj["ContentLength"]), **CORS}
    if wanted and obj.get("ContentRange"):
        return StreamingResponse(obj["Body"].iter_chunks(), status_code=206, media_type=obj.get("ContentType"),
                                 headers={**headers, "Content-Range": obj["ContentRange"]})
    return StreamingResponse(obj["Body"].iter_chunks(), media_type=obj.get("ContentType"), headers=headers)


_BYTE_RANGE = re.compile(r"bytes=(\d+-\d*|-\d+)")


def _byte_range(header: str | None) -> str | None:
    """One byte range, as CloudFront answers an audio player's Range requests (MON-60), so the local stack plays audio
    too; anything else (several ranges, another unit) is ignored and the whole file sent, as HTTP allows."""
    found = _BYTE_RANGE.fullmatch(header.strip()) if header else None
    return found.group(0) if found else None
