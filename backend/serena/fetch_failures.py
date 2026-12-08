"""The fetch failures a web task remembers, written where Media look up can read them (design: Image fetch,
Remembering a failure; MON-64, decided December 8, 2026).

Each web task keeps its own memory of a failed fetch, and serving reads only that. Media look up runs in whichever
task answers it, so the fetcher also writes each remembered failure here, keyed like the cache index
(<tenant>#<blob CSID>#<derivative>), with its reason, when it failed and until when the task won't ask CollectionSpace
again. DynamoDB deletes an item some time after it expires (its TTL), so a reader compares `until` with the time
itself. Nothing here is ever needed to serve a file: a write that fails is logged and the request goes on."""
from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import datetime, timedelta

from . import cache_index, tables
from .store import Store
from .unserved import Reason

log = logging.getLogger("serena.fetch_failures")
STAMP = cache_index.STAMP


@dataclass(frozen=True)
class Failure:
    reason: Reason
    failed_at: str  # UTC, as STAMP
    until: str


def record(store: Store, tenant: str, blob_csid: str, derivative: str | None, reason: Reason, now: datetime,
           seconds: float) -> None:
    until = now + timedelta(seconds=seconds)
    try:
        store.client.put_item(TableName=store.table(tables.FETCH_FAILURES), Item={
            "pk": {"S": cache_index.key(tenant, blob_csid, derivative)}, "reason": {"S": reason.value},
            "failed_at": {"S": now.strftime(STAMP)}, "until": {"S": until.strftime(STAMP)},
            "expires_at": {"N": str(int(until.timestamp()))}})
    except Exception as error:
        log.warning("fetch failure not recorded for Media look up", extra={"museum": tenant,
                                                                           "error": type(error).__name__})


def lookup(store: Store, tenant: str, blob_csid: str, derivative: str | None, now: datetime) -> Failure | None:
    """The failure a web task still remembers for this file at `now`, if any. One that can't be read is logged and
    taken as none: Media look up then says what it said before MON-64."""
    try:
        item = store.client.get_item(TableName=store.table(tables.FETCH_FAILURES),
                                     Key={"pk": {"S": cache_index.key(tenant, blob_csid, derivative)}}).get("Item")
    except Exception as error:
        log.warning("fetch failure not read for Media look up", extra={"museum": tenant,
                                                                       "error": type(error).__name__})
        return None
    if item is None or item["until"]["S"] <= now.strftime(STAMP):
        return None
    try:
        reason = Reason(item["reason"]["S"])
    except ValueError:
        return None
    return Failure(reason, item["failed_at"]["S"], item["until"]["S"])
