"""Fetching a file on a cache miss (design: The steps, steps 4 and 5; Image fetch).

The light check first (the Media record exists and isn't soft-deleted), then the file through the Media service,
written to local disk while it's hashed and counted, checked for its kind, uploaded to objects/<sha256> in the
museum's bucket if it isn't there already, and indexed. Within a task, simultaneous requests for the same file wait on
one fetch. A failure that would repeat is remembered for a while, so CollectionSpace isn't asked again and again.

The museum's placeholder image may instead come from a Blob, or from an image an admin uploaded, whose copy is kept in
the museum's bucket under placeholder/ (D329 to D333): see Fetcher._placeholder.

For a size the museum watermarks, the watermarked copy is made on local disk and only it is stored (watermark.py).

An internal file, for a staff request (internal_images.py), is fetched and checked the same way, and stored apart."""
from __future__ import annotations

import hashlib
import logging
import os
import shutil
import tempfile
import threading
import time
from collections.abc import Callable, Iterator
from contextlib import AbstractContextManager, contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

import httpx
import pyvips
from botocore.exceptions import ClientError

from . import cache_index, fetch_failures, placeholder, watermark
from .cspace.client import Answer, CSpaceError, CSpaceUnavailable, Fetched, MediaState
from .cspace.clients import CSpaceClients
from .museum import Museum, PlaceholderSource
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
# What a content type is, for an internal file: no list gives its kind.
KIND_OF_TYPE = {content_type: kind for kind, types in ALLOWED_TYPES.items() if kind != "card" for content_type in types}
# Kept with an internal file's object, so whoever delivers it says so to the browser
INTERNAL_CACHE_CONTROL = "private, no-store"
PDF_MARKER, PDF_MARKER_WITHIN = b"%PDF-", 1024  # where PDF readers look for it
# Failures that would repeat if asked again at once. Not CollectionSpace being unavailable, or a full disk.
REMEMBERED = frozenset({Reason.MEDIA_GONE, Reason.MEDIA_DELETED, Reason.NO_FILE, Reason.CSPACE_REFUSED,
                        Reason.CSPACE_ERROR, Reason.NO_MEDIA_RECORD, Reason.NO_DERIVATIVES_FOR_KIND,
                        Reason.WRONG_CONTENT_TYPE, Reason.TOO_LARGE, Reason.NOT_DECODABLE,
                        Reason.WATERMARK_FAILED})


# For the placeholder image: CollectionSpace has no such derivative, so Serena makes it from the original (D333).
NOT_MADE = frozenset({Reason.NO_FILE, Reason.CSPACE_ERROR})


Details = dict[str, Any]
STEPS = {"the light check": "record", "the fetch": "file"}


def refusal(step: str, status: int | None, context: dict[str, Any], *, answer: Answer | None = None,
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


def _measured(path: str, content_type: str) -> tuple[str, int, str]:
    """A local file's (sha256, size, content type)."""
    with open(path, "rb") as file:
        return hashlib.file_digest(file, "sha256").hexdigest(), os.path.getsize(path), content_type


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


@dataclass(frozen=True)
class FetchedSizes:
    """Every size of the placeholder image, stored but not yet indexed (fetch_all)."""
    entries: dict[str | None, cache_index.Entry]
    made: tuple[str, ...]  # the sizes Serena made, from the uploaded image or a Blob's original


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
        self.locks = _KeyedLocks()
        # A remembered failure: its reason, until when (this task's clock), and, for a cspace error, its details
        self._failures: dict[str, tuple[Reason, float, Details]] = {}
        self._failures_guard = threading.Lock()

    def get(self, museum: Museum, record: ServabilityRecord, derivative: str | None,
            details: Details | None = None) -> cache_index.Entry | Reason:
        """The cache entry for a servable Blob that missed, fetched and stored now, or the reason it can't be. For a
        cspace error, `details` (when given) gets what the request's "unserved" line carries (MON-74); one answered
        from a remembered failure gets that failure's, with `remembered`."""
        copy = museum.copy_of(derivative)
        index_key = cache_index.key(museum.key, record.blob_csid, copy)
        with self.locks.hold(index_key) as waited:
            if waited:  # another request fetched it (or failed) while this one waited
                entry = cache_index.lookup(self.store, museum.key, record.blob_csid, copy)
                if entry is not None:
                    return entry
            remembered = self.remembered(index_key)
            if remembered is not None:
                if details is not None and remembered[1]:
                    details.update(remembered[1], remembered=True)
                return remembered[0]
            found: Details = {}
            result = self._fetch(museum, record, derivative, details=found)
            if details is not None:
                details.update(found)
            if isinstance(result, Reason) and self.remember(index_key, result, found):
                fetch_failures.record(self.store, museum.key, record.blob_csid, copy, result, self.now(),
                                      self.failure_seconds)
            return result

    def fetch_all(self, museum: Museum, record: ServabilityRecord,
                  sizes: list[str | None]) -> FetchedSizes | tuple[str | None, Reason]:
        """Every size of a file fetched (or made) again now and stored, not indexed: the placeholder image, when an
        admin chooses where it comes from (D172). Returns them for index_all, or the first size that failed and why.
        The old copies stay in S3; nothing is deleted."""
        entries: dict[str | None, cache_index.Entry] = {}
        made: list[str] = []
        for size in sizes:
            with self.locks.hold(cache_index.key(museum.key, record.blob_csid, museum.copy_of(size))):
                result = self._fetch(museum, record, size, index=False, made=made)
            if isinstance(result, Reason):
                return size, result
            entries[size] = result
        return FetchedSizes(entries, tuple(made))

    def index_all(self, museum: Museum, blob_csid: str, fetched: FetchedSizes) -> None:
        """Serves what fetch_all stored from now on, once the admin's choice is saved."""
        for size, entry in fetched.entries.items():
            cache_index.record(self.store, museum.key, blob_csid, museum.copy_of(size), entry)
            with self._failures_guard:
                self._failures.pop(cache_index.key(museum.key, blob_csid, museum.copy_of(size)), None)

    def keep_upload(self, tenant: str, path: str, sha256: str, content_type: str) -> None:
        """Stores Serena's copy of an uploaded placeholder image (D332), apart from the cached copies: it's the only
        one, and every size is made from it."""
        self.s3.upload_file(path, self.buckets[tenant], f"placeholder/{sha256}",
                            ExtraArgs={"ContentType": content_type})

    def remember(self, index_key: str, reason: Reason, details: Details) -> bool:
        """Keeps a failure that would repeat, for this task. False for one that wouldn't."""
        if reason not in REMEMBERED:
            return False
        with self._failures_guard:
            self._failures[index_key] = (reason, self.clock() + self.failure_seconds, details)
        return True

    def remembered(self, index_key: str) -> tuple[Reason, Details] | None:
        with self._failures_guard:
            found = self._failures.get(index_key)
            if found is None:
                return None
            if self.clock() >= found[1]:
                del self._failures[index_key]
                return None
            return found[0], found[2]

    def _fetch(self, museum: Museum, record: ServabilityRecord, derivative: str | None, index: bool = True,
               details: Details | None = None, made: list[str] | None = None) -> cache_index.Entry | Reason:
        """Fetches, checks, stores and (with `index`) indexes one file. `made` gets the size if Serena made it itself
        (the placeholder image only)."""
        context = {"museum": museum.key, "blob": record.blob_csid, "derivative": derivative or cache_index.ORIGINAL}
        started = time.monotonic()
        with self._local_file() as path:
            if record.placeholder is not None:
                result = self._placeholder(museum, record, record.placeholder, derivative, path, context, details, made)
            else:
                result = self._from_collectionspace(museum, record, derivative, path, context, details)
            marking = museum.watermark_of(derivative)
            if marking is not None and not isinstance(result, Reason):
                result = self._watermarked(path, marking, context)
            if isinstance(result, Reason):
                return result
            sha256, size, content_type = result
            self._upload(museum.key, path, sha256, content_type, context)
            entry = cache_index.Entry(sha256, content_type, size, datetime.now(UTC).strftime(cache_index.STAMP))
            if index:
                cache_index.record(self.store, museum.key, record.blob_csid, museum.copy_of(derivative), entry)
            # The disk's figure is taken with this file (and any other being fetched) still on it (D336).
            log.info("fetched", extra={**context, "kind": record.kind, "size": size,
                                       "seconds": round(time.monotonic() - started, 3),
                                       "disk_used_percent": self._disk_used_percent()})
            return entry

    def fetch_internal(self, museum: Museum, blob_csid: str, media_csid: str | None, derivative: str | None,
                       context: dict[str, Any], details: Details) -> cache_index.Entry | Reason:
        """Fetches, checks, stores and indexes an internal file (internal_images.py, which has just checked its Media
        record, or the Blob itself if it has none, and holds the file's lock). Its kind comes from its content type. A
        size the museum watermarks is watermarked before it's stored, as a public file's is."""
        started = time.monotonic()
        with self._local_file() as path:
            client = self.clients.get(museum.key)
            opening = client.fetch(media_csid, derivative) if media_csid else client.fetch_blob(blob_csid, derivative)
            result = self._file(museum, opening, media_csid, None, derivative, path, context, details)
            marking = museum.watermark_of(derivative)
            if marking is not None and not isinstance(result, Reason):  # an image: other kinds have no derivatives
                result = self._watermarked(path, marking, context)
            if isinstance(result, Reason):
                return result
            sha256, size, content_type = result
            self._upload(museum.key, path, sha256, content_type, context, internal=True)
            entry = cache_index.Entry(sha256, content_type, size, cache_index.now_stamp(), internal=True)
            cache_index.record(self.store, museum.key, blob_csid, museum.copy_of(derivative), entry)
            log.info("fetched", extra={**context, "kind": KIND_OF_TYPE[content_type], "size": size,
                                       "seconds": round(time.monotonic() - started, 3),
                                       "disk_used_percent": self._disk_used_percent()})
            return entry

    def _disk_used_percent(self) -> float:
        """How full the disk that fetched files are written to is. In AWS a metric filter on this log field draws the
        dashboard's Disk graph (deploy/terraform/modules/core/alerts.tf)."""
        total = shutil.disk_usage(self.fetch_dir).total
        return round(100 * (1 - self.disk_free(self.fetch_dir) / total), 1)

    @contextmanager
    def _local_file(self) -> Iterator[str]:
        handle, path = tempfile.mkstemp(prefix="fetch-", dir=self.fetch_dir)
        os.close(handle)
        try:
            yield path
        finally:
            os.unlink(path)

    def _placeholder(self, museum: Museum, record: ServabilityRecord, source: PlaceholderSource,
                     derivative: str | None, path: str, context: dict[str, Any], details: Details | None,
                     made: list[str] | None) -> tuple[str, int, str] | Reason:
        """One size of the museum's placeholder image, from where an admin said (D329). An uploaded image's original is
        Serena's kept copy, and its sizes are made from it. From CollectionSpace, a size it doesn't have is made from
        the original (D333)."""
        if source.upload is not None:
            bucket = self.buckets[museum.key]
            if derivative is None:
                self.s3.download_file(bucket, source.upload.kept_key, path)
                return _measured(path, source.upload.content_type)
            with self._local_file() as original:
                self.s3.download_file(bucket, source.upload.kept_key, original)
                return self._made(original, path, derivative, context, made)
        result = self._from_collectionspace(museum, record, derivative, path, context, details)
        if derivative is None or not isinstance(result, Reason) or result not in NOT_MADE:
            return result
        with self._local_file() as original:
            whole = self._from_collectionspace(museum, record, None, original, context, None)
            if isinstance(whole, Reason):
                return result  # the size's own failure says more than the original's
            if details is not None:
                details.clear()  # the size's failure is no longer the answer
            return self._made(original, path, derivative, context, made)

    @staticmethod
    def _made(original: str, path: str, derivative: str, context: dict[str, Any],
              made: list[str] | None) -> tuple[str, int, str] | Reason:
        try:
            content_type = placeholder.make_size(original, path, derivative)
        except pyvips.Error:
            log.warning("the placeholder image's size can't be made", extra=context)
            return Reason.NOT_DECODABLE
        if made is not None:
            made.append(derivative)
        return _measured(path, content_type)

    def _watermarked(self, path: str, settings: watermark.Watermark,
                     context: dict[str, Any]) -> tuple[str, int, str] | Reason:
        """Puts the watermarked copy in the fetched file's place at `path`, so nothing after this can store or serve the
        file without its watermark. If it can't be made, the file isn't served at all."""
        with self._local_file() as marked:
            try:
                content_type = watermark.make(path, marked, settings)
            except pyvips.Error as error:
                log.warning("the watermarked copy can't be made", extra={**context, "error": type(error).__name__})
                return Reason.WATERMARK_FAILED
            shutil.copyfile(marked, path)
        return _measured(path, content_type)

    def _from_collectionspace(self, museum: Museum, record: ServabilityRecord, derivative: str | None, path: str,
                              context: dict[str, Any],
                              details: Details | None) -> tuple[str, int, str] | Reason:
        """The light check, then the file written to `path` and checked for its kind. Returns (sha256, size, content
        type) or the reason it can't be served."""
        tenant, kind = museum.key, record.kind
        blob = record.placeholder.csid if record.placeholder is not None and record.placeholder.kind == "blob" else None
        if record.media_csid is None and blob is None:
            log.warning("a servable Blob without a Media CSID", extra=context)
            return Reason.MEDIA_GONE
        asked = time.monotonic()
        try:
            client = self.clients.get(tenant)
            # By Media CSID, except a placeholder image chosen by Blob CSID (D330).
            state = client.blob_state(blob) if blob else client.media_state(record.media_csid or "")
        except CSpaceUnavailable:
            return Reason.CSPACE_UNAVAILABLE
        except CSpaceError as error:
            return refusal("the light check", error.status, context, answer=error.answer,
                           seconds=time.monotonic() - asked if error.status else None,
                           media_csid=record.media_csid, at=self._stamp(), details=details)
        if state is MediaState.GONE:
            return Reason.MEDIA_GONE
        if state is MediaState.DELETED:
            return Reason.MEDIA_DELETED

        opening = client.fetch_blob(blob, derivative) if blob else client.fetch(record.media_csid or "", derivative)
        return self._file(museum, opening, record.media_csid, kind, derivative, path, context, details)

    def _file(self, museum: Museum, opening: AbstractContextManager[Fetched], media_csid: str | None,
              kind: str | None, derivative: str | None, path: str, context: dict[str, Any],
              details: Details | None) -> tuple[str, int, str] | Reason:
        """The file (`opening`: the client's call for it, not made yet) written to `path` and checked for its kind.
        `kind` None: an internal file, whose kind its content type gives; there must be room for the largest."""
        limits = self.museum_settings.get(museum).size_limit_mb
        most = limits[kind] if kind is not None else max(limits.values())  # type: ignore[index]
        if self.disk_free(self.fetch_dir) < most * MB + self.free_margin:
            log.warning("not enough local disk to fetch",
                        extra={**context, "disk_used_percent": self._disk_used_percent()})
            return Reason.FETCH_BUSY
        allowed = ({t: limits[kind] * MB for t in ALLOWED_TYPES[kind]} if kind is not None  # type: ignore[index]
                   else {t: limits[k] * MB for t, k in KIND_OF_TYPE.items()})  # type: ignore[index]
        with open(path, "wb") as out:
            result = self._download(opening, media_csid, allowed, out, context, details)
        if isinstance(result, Reason):
            return result
        if kind is None:
            kind = KIND_OF_TYPE[result[2]]
            if derivative is not None and kind != "image":
                return Reason.NO_DERIVATIVES_FOR_KIND
        if kind == "pdf" and not is_pdf(path):
            log.info("refused: not a PDF", extra=context)
            return Reason.WRONG_CONTENT_TYPE
        if kind in ("image", "card") and not decodes(path):
            log.info("refused: the image doesn't decode", extra={**context, "content_type": result[2]})
            return Reason.NOT_DECODABLE
        return result

    def _stamp(self) -> str:
        return self.now().strftime(cache_index.STAMP)

    def _download(self, opening: AbstractContextManager[Fetched], media_csid: str | None,
                  allowed: dict[str, int], out: Any, context: dict[str, Any],
                  details: Details | None = None) -> tuple[str, int, str] | Reason:
        """Streams the file (`opening`: the client's call for it, not made yet) to `out`, hashing and counting it.
        `allowed`: the content types it may have, each with its size limit in bytes.
        Returns (sha256, size, content type) or a reason.

        The read timeout counts only the wait between bytes, so a file that arrives slowly but steadily is stopped
        once the fetch has run `max_seconds` (MON-35): `cspace_unavailable`, not remembered, so the next request
        tries again. The caller removes what was written."""
        asked = time.monotonic()
        deadline = self.clock() + self.max_seconds
        try:
            with opening as fetched:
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
                    return refusal("the fetch", fetched.status, context, answer=answer, seconds=seconds,
                                   media_csid=media_csid, at=self._stamp(), details=details)
                limit = allowed.get(fetched.content_type)
                if limit is None:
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

    def _upload(self, tenant: str, path: str, sha256: str, content_type: str, context: dict[str, Any],
                internal: bool = False) -> None:
        """objects/<sha256>, or internal/objects/<sha256> for an internal file, unless it's there already (the same
        bytes, fetched for another Blob or by another task)."""
        bucket, key = self.buckets[tenant], cache_index.object_key(sha256, internal)
        try:
            self.s3.head_object(Bucket=bucket, Key=key)
        except ClientError as error:
            if error.response.get("Error", {}).get("Code") not in ("404", "NoSuchKey", "NotFound"):
                raise
        else:
            log.info("already stored", extra=context)
            return
        # upload_file switches to a multipart upload for large files. The bucket's default encryption applies.
        extra = {"ContentType": content_type, **({"CacheControl": INTERNAL_CACHE_CONTROL} if internal else {})}
        self.s3.upload_file(path, bucket, key, ExtraArgs=extra)
