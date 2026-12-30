"""Requests answered with the unavailable image (design: Requests Serena doesn't serve).

Each one is logged with the museum, its reason and the path (with the PDF link suffix removed), where the request came
from (request_origin.py: its request ID, referring host, client family and route; MON-74) and, for a cspace error, what
CollectionSpace answered (fetch.py): never an IP address, a whole header or an email address. The admin app's Past
requests page reads these lines from the log (requests_log.py; decided October 12, 2026, D102, which replaced the
Unserved requests table). Tests may pass a recorder
(MemoryRecorder) to see each one as it happens."""
from __future__ import annotations

import logging
import threading
from collections import Counter, deque
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from enum import StrEnum
from typing import Any, Protocol

log = logging.getLogger("serena.unserved")


class Reason(StrEnum):
    UNKNOWN_MUSEUM = "unknown_museum"
    UNKNOWN_PATH = "unknown_path"
    BAD_CSID = "bad_csid"
    DERIVATIVE_NOT_SERVED = "derivative_not_served"
    # Servability (design: The steps, step 2)
    NOT_LISTED = "not_listed"  # not in the servable list of the last servability update
    KIND_NOT_SERVED = "kind_not_served"  # video, for now
    RESTRICTED = "restricted"  # access restricted, without a signed link or of a kind without signed access
    SIGNATURE_INVALID = "signature_invalid"  # a signed link that is malformed, has an unknown key ID or doesn't match
    SIGNATURE_EXPIRED = "signature_expired"  # a signed link that has expired, or expires too far ahead
    RECALLED = "recalled"
    NO_DERIVATIVES_FOR_KIND = "no_derivatives_for_kind"  # a derivative of a 3D, PDF or audio Blob
    ORIGINAL_NOT_SERVED = "original_not_served"  # an image's original where the museum doesn't serve it
    # The museum's placeholder image while no Media record is named for it: the generic picture (D168)
    PLACEHOLDER_NOT_SET = "placeholder_not_set"
    # Not given any more, but in earlier log lines: a size the museum watermarks, before Serena made those copies, and
    # then for staff only, until the Garden said staff should see the watermark too (December 28, 2026)
    WATERMARK_NOT_BUILT = "watermark_not_built"
    # A miss (design: Image fetch): the light check, then the fetch and its checks
    MEDIA_GONE = "media_gone"  # the Media record isn't in CollectionSpace (404)
    MEDIA_DELETED = "media_deleted"  # the Media record is soft-deleted
    # A staff request for a file that isn't public: the Media record Serena knew of no longer names its Blob, nor does
    # any other (the image was replaced, or the record is gone)
    NO_MEDIA_RECORD = "no_media_record"
    NO_FILE = "no_file"  # the Media record exists, but CollectionSpace has no such file or size (404)
    CSPACE_UNAVAILABLE = "cspace_unavailable"  # no answer, or 429 or 5xx after the retries
    # 401 or 403, or no account or no answer Serena can read: Serena's account or configuration (decided November 6,
    # 2026: a 500 for one file isn't a sign of that, so it has its own reason and alarm)
    CSPACE_REFUSED = "cspace_refused"
    CSPACE_ERROR = "cspace_error"  # any other unexpected status, a 500 included (not retried): that record or file
    WRONG_CONTENT_TYPE = "wrong_content_type"  # not a type the kind allows, or a "PDF" without %PDF-
    TOO_LARGE = "too_large"  # over the museum's size limit for the kind
    NOT_DECODABLE = "not_decodable"  # an image or card that doesn't decode
    WATERMARK_FAILED = "watermark_failed"  # fetched, but its watermarked copy couldn't be made
    FETCH_BUSY = "fetch_busy"  # not enough local disk to fetch it now
    # Servable and stored, but there is no way to deliver it: no CloudFront signer (an AWS environment before image
    # delivery is set up, pull request 18)
    DELIVERY_NOT_SET_UP = "delivery_not_set_up"
    # A signed link at a museum that allows signed access, but Serena has no usable signing key for it: no secret in
    # SERENA_SIGNING_KEY_SECRET_IDS, or one with no usable key (decided October 21, 2026, D239)
    SIGNING_NOT_SET_UP = "signing_not_set_up"
    INTERNAL_ERROR = "internal_error"


@dataclass(frozen=True)
class Unserved:
    museum: str | None  # None: a museum Serena doesn't serve
    reason: Reason
    path: str  # already cleaned by paths.log_path()
    at: datetime


class Recorder(Protocol):
    def record(self, entry: Unserved) -> None: ...


class MemoryRecorder:
    """The most recent unserved requests and a count per museum and reason, in this task's memory."""

    def __init__(self, keep: int = 1000):
        self._lock = threading.Lock()
        self.recent: deque[Unserved] = deque(maxlen=keep)
        self.counts: Counter[tuple[str | None, Reason]] = Counter()

    def record(self, entry: Unserved) -> None:
        with self._lock:
            self.recent.append(entry)
            self.counts[(entry.museum, entry.reason)] += 1


def report(recorder: Recorder | None, museum: str | None, reason: Reason, path: str, kind: str | None = None,
           more: Mapping[str, Any] | None = None) -> None:
    """Log one unserved request, and hand it to the recorder if there is one (tests). `path` must come from
    paths.log_path(). The kind, when Serena found the Blob in its servable list (a recalled or restricted file, say),
    so Past requests' Kind column is blank only for a file Serena doesn't know. `more`: the request's origin and, for
    a cspace error, its details (MON-74)."""
    extra: dict[str, Any] = {**(more or {}), "museum": museum, "reason": reason.value, "path": path}
    if kind:
        extra["kind"] = kind
    log.info("unserved", extra=extra)
    if recorder is None:
        return
    try:
        recorder.record(Unserved(museum, reason, path, datetime.now(UTC)))
    except Exception:
        # A failure to record never changes the answer.
        log.exception("could not record an unserved request", extra={"reason": reason.value})
