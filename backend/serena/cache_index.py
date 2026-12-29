"""The cache index (design: Storage): which stored object answers a Blob and derivative.

Keyed <tenant>#<blob CSID>#<derivative>, with "original" for the original file. Each entry names the object's
SHA-256 (its key is objects/<sha256> in the museum's bucket), content type, size, when it was fetched, and when it was
last served, to the day (decided October 13, 2026, D142): written when it's fetched, then on a request at most once a
day, so a file requested months apart still shows when, without a write on every request.

A copy Serena watermarked is keyed <tenant>#<blob CSID>#<derivative>#wm-<fingerprint> (Museum.copy_of; D346).

An internal file's entry (design: Internal images for signed-in staff) is keyed <tenant>#internal#<blob
CSID>#<derivative> and says "internal"; its object is internal/objects/<sha256>. Beside a Blob's entries is what
CollectionSpace last said of it (KnownBlob), <tenant>#internal#<blob CSID>#record. A public request never looks one
up."""
from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

from . import tables
from .store import Store

log = logging.getLogger("serena.cache_index")
ORIGINAL = "original"
LAST_SERVED_EVERY = timedelta(days=1)
STAMP = "%Y-%m-%dT%H:%M:%SZ"  # as fetched_at


@dataclass(frozen=True)
class Entry:
    sha256: str
    content_type: str
    size: int
    fetched_at: str
    last_served: str | None = None
    internal: bool = False

    @property
    def key(self) -> str:
        return object_key(self.sha256, self.internal)


def object_key(sha256: str, internal: bool = False) -> str:
    return f"internal/objects/{sha256}" if internal else f"objects/{sha256}"


def now_stamp() -> str:
    return datetime.now(UTC).strftime(STAMP)


def key(tenant: str, blob_csid: str, derivative: str | None, internal: bool = False) -> str:
    return f"{tenant}#{'internal#' if internal else ''}{blob_csid}#{derivative or ORIGINAL}"


def record(store: Store, tenant: str, blob_csid: str, derivative: str | None, entry: Entry) -> None:
    item: dict[str, Any] = {
        "pk": {"S": key(tenant, blob_csid, derivative, entry.internal)}, "sha256": {"S": entry.sha256},
        "content_type": {"S": entry.content_type}, "size": {"N": str(entry.size)},
        "fetched_at": {"S": entry.fetched_at}, "last_served": {"S": entry.last_served or entry.fetched_at}}
    if entry.internal:
        item["internal"] = {"BOOL": True}
    store.client.put_item(TableName=store.table(tables.CACHE_INDEX), Item=item)


def lookup(store: Store, tenant: str, blob_csid: str, derivative: str | None, internal: bool = False) -> Entry | None:
    item = store.client.get_item(TableName=store.table(tables.CACHE_INDEX),
                                 Key={"pk": {"S": key(tenant, blob_csid, derivative, internal)}}).get("Item")
    if item is None:
        return None
    return Entry(item["sha256"]["S"], item["content_type"]["S"], int(item["size"]["N"]), item["fetched_at"]["S"],
                 item.get("last_served", {}).get("S"), internal)


RECORD = "record"  # in a derivative's place: no derivative has this name


@dataclass(frozen=True)
class KnownBlob:
    """What CollectionSpace last said of an internal file's Blob."""
    media_csid: str | None  # the Media record that named it; None: it never had one, as far as Serena knows
    checked_at: str | None  # None: it said no, so ask again before serving any size


def known_blob(store: Store, tenant: str, blob_csid: str) -> KnownBlob | None:
    item = store.client.get_item(TableName=store.table(tables.CACHE_INDEX),
                                 Key={"pk": {"S": key(tenant, blob_csid, RECORD, internal=True)}}).get("Item")
    if item is None:
        return None
    return KnownBlob(item["media_csid"]["S"] or None, item["checked_at"]["S"] or None)


def record_known_blob(store: Store, tenant: str, blob_csid: str, known: KnownBlob) -> None:
    store.client.put_item(TableName=store.table(tables.CACHE_INDEX), Item={
        "pk": {"S": key(tenant, blob_csid, RECORD, internal=True)}, "internal": {"BOOL": True},
        "media_csid": {"S": known.media_csid or ""}, "checked_at": {"S": known.checked_at or ""}})


def served(store: Store, tenant: str, blob_csid: str, derivative: str | None, entry: Entry, now: datetime) -> None:
    """Records that a stored copy was served, at most once a day (D142). A failure is logged and never fails the
    request: the time is for Media look up only."""
    stamp = now.strftime(STAMP)
    cutoff = (now - LAST_SERVED_EVERY).strftime(STAMP)
    if entry.last_served is not None and entry.last_served > cutoff:
        return
    try:
        store.client.update_item(
            TableName=store.table(tables.CACHE_INDEX),
            Key={"pk": {"S": key(tenant, blob_csid, derivative, entry.internal)}},
            UpdateExpression="SET last_served = :now",
            ConditionExpression="attribute_exists(pk) AND (attribute_not_exists(last_served) OR last_served < :cutoff)",
            ExpressionAttributeValues={":now": {"S": stamp}, ":cutoff": {"S": cutoff}})
    except store.client.exceptions.ConditionalCheckFailedException:
        pass  # another task recorded it first
    except Exception as error:
        log.warning("last served not recorded", extra={"museum": tenant, "error": type(error).__name__})
