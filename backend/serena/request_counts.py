"""Daily request counts by museum (issue #96): for each UTC day, the served requests answered from the cache (hits)
and those that needed a fetch from CollectionSpace (misses), and the unserved requests by reason.

The app's log is kept only log_retention_days (30 in AWS), so the worker counts each day once it's over and keeps the
count in the request-counts table for good (one item per museum per day: pk <museum>, sk <YYYY-MM-DD>). Weeks (ISO,
Monday start), months and years are sums of days, all in UTC. Once an hour until it succeeds, and then once a UTC
day, it counts every day still in the log that has no item yet: so its first run backfills the days the log still
holds, and a day missed while the worker was down is counted on its next run. Each count is two Logs Insights queries
for a museum, however many days they cover; a day already counted is never counted again.

Since MON-73 each day also keeps where its requests came from: its DAY_TOP_SITES referring sites with the most
requests, the rest as OTHER_SITES, and its requests by client. A day counted before that has none: while the log
still holds it, the next count adds them (once, like the count); after that, its requests are not recorded.

The admin app's Past requests page reads them by day, ISO week, month or year (summary(), and origins() for where
they came from): the stored days, and the days not counted yet (today, and yesterday until the worker has counted it)
tallied from the log as the page asks, each museum's days kept LIVE_CACHE_SECONDS."""
from __future__ import annotations

import logging
import threading
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, time, timedelta
from typing import Any

from . import request_origin, tables
from .requests_log import NONE, NOT_RECORDED, FreshReads, LogUnavailable, Reader, Tally, TooSlow
from .store import Store

log = logging.getLogger("serena.request_counts")

# A day is counted this long after it ends, so the log has every line of it (CloudWatch Logs can take minutes).
SETTLE = timedelta(hours=1)
# Days whose oldest lines are this close to the log's retention aren't counted: part of them may be gone already.
RETENTION_MARGIN_DAYS = 2
# The page's summaries are kept this long per museum, so reloads and the Day / Week / Month / Year switch don't start
# new queries of the log (as D108 for the rest of the page).
LIVE_CACHE_SECONDS = 60.0
# How many periods the page lists, newest first: 31 days, 13 weeks, 12 months, 10 years.
SHOWN = {"day": 31, "week": 13, "month": 12, "year": 10}
# Where a day's requests came from (MON-73): its referring sites with the most requests are kept by name, and the rest
# together as OTHER_SITES, so a site outside a day's top reads a little low over a week, month or year. The page's
# rows keep as many, the rest as Other sites too.
DAY_TOP_SITES = 20
OTHER_SITES = "(other sites)"
CLIENT_TYPES = ("browser", "crawler", "script", "other", "none")


def kept_sites(sites: dict[str, int], requests: int | None = None) -> dict[str, int]:
    """A day's (or a period's) sites, its DAY_TOP_SITES named ones with the most requests and the rest as OTHER_SITES,
    with NONE and NOT_RECORDED as they are. Given the day's requests, Other sites is at least what the named sites,
    NONE and NOT_RECORDED leave of them, in case the log's answer left out rows of the least-requested sites."""
    named = sorted(((key, n) for key, n in sites.items() if key not in (NONE, NOT_RECORDED, OTHER_SITES) and n),
                   key=lambda pair: (-pair[1], pair[0]))
    kept = dict(named[:DAY_TOP_SITES])
    other = sum(n for _, n in named[DAY_TOP_SITES:]) + sites.get(OTHER_SITES, 0)
    if requests is not None:
        other = max(other, requests - sum(kept.values()) - sites.get(NONE, 0) - sites.get(NOT_RECORDED, 0))
    for key, n in ((OTHER_SITES, other), (NONE, sites.get(NONE, 0)), (NOT_RECORDED, sites.get(NOT_RECORDED, 0))):
        if n:
            kept[key] = n
    return kept


def client_type(key: str) -> str:
    """A client key's type: NONE (no User-Agent) is "none"."""
    return "none" if key == NONE else request_origin.client_type(key)


def _added(into: dict[str, int], counts: dict[str, int]) -> None:
    for key, n in counts.items():
        into[key] = into.get(key, 0) + n


@dataclass(frozen=True)
class DayCount:
    day: str  # YYYY-MM-DD, UTC
    hits: int = 0
    misses: int = 0
    unserved: dict[str, int] = field(default_factory=dict)  # by reason
    counted_at: str = ""  # ISO time, UTC
    live: bool = False  # tallied from the log just now, not stored: today, or a day the worker hasn't counted yet
    # Where its requests came from (MON-73), keyed as Tally's, the sites as kept_sites() keeps them; origins is False
    # for a day counted before Serena kept them, and origins_at when they were counted (later than counted_at for a
    # day counted before).
    sites: dict[str, int] = field(default_factory=dict)
    clients: dict[str, int] = field(default_factory=dict)
    origins: bool = False
    origins_at: str = ""

    @property
    def served(self) -> int:
        return self.hits + self.misses

    @property
    def requests(self) -> int:
        return self.served + sum(self.unserved.values())

    def where_from(self) -> tuple[dict[str, int], dict[str, int]]:
        """Its sites and clients; for a day without origins, every request not recorded."""
        if self.origins:
            return self.sites, self.clients
        return ({NOT_RECORDED: self.requests},) * 2 if self.requests else ({}, {})

    @property
    def hit_rate(self) -> float | None:
        """Hits / served; None when nothing was served."""
        return self.hits / self.served if self.served else None

    def item(self, tenant: str) -> dict[str, Any]:
        item = {"pk": {"S": tenant}, "sk": {"S": self.day}, "hits": {"N": str(self.hits)},
                "misses": {"N": str(self.misses)},
                "unserved": {"M": {reason: {"N": str(n)} for reason, n in sorted(self.unserved.items())}},
                "counted_at": {"S": self.counted_at}}
        return {**item, **self.origin_attributes()} if self.origins else item

    def origin_attributes(self) -> dict[str, Any]:
        return {"sites": _numbers(self.sites), "clients": _numbers(self.clients), "origins_at": {"S": self.origins_at}}

    @classmethod
    def of(cls, item: dict[str, Any]) -> DayCount:
        def numbers(name: str) -> dict[str, int]:
            return {key: int(n["N"]) for key, n in item.get(name, {}).get("M", {}).items()}

        return cls(item["sk"]["S"], int(item.get("hits", {}).get("N", "0")), int(item.get("misses", {}).get("N", "0")),
                   numbers("unserved"), item.get("counted_at", {}).get("S", ""), sites=numbers("sites"),
                   clients=numbers("clients"), origins="origins_at" in item,
                   origins_at=item.get("origins_at", {}).get("S", ""))


def _numbers(counts: dict[str, int]) -> dict[str, Any]:
    return {"M": {key: {"N": str(n)} for key, n in sorted(counts.items())}}


def counted(day: str, tally: Tally, counted_at: str = "", live: bool = False) -> DayCount:
    """A day's count from its tally, with where its requests came from."""
    requests = tally.served + sum(tally.unserved.values())
    return DayCount(day, tally.hits, tally.misses, dict(tally.unserved), counted_at, live,
                    kept_sites(tally.sites, requests), dict(tally.clients), True, counted_at)


def latest_countable(now: datetime) -> date:
    """The latest UTC day that's over and settled."""
    return (now.astimezone(UTC) - SETTLE).date() - timedelta(days=1)


def earliest_countable(now: datetime, retention_days: int) -> date:
    """The earliest UTC day the log still holds in full."""
    return now.astimezone(UTC).date() - timedelta(days=retention_days - RETENTION_MARGIN_DAYS)


def _midnight(day: date) -> datetime:
    return datetime.combine(day, time(), tzinfo=UTC)


@dataclass(frozen=True)
class PeriodCount:
    period: str  # "2026-10-25", "2026-W43", "2026-10" or "2026"
    first_day: str  # the period's first and last days (a whole week, month or year)
    last_day: str
    hits: int
    misses: int
    unserved: int
    live: bool  # holds a day not counted yet: today's period, so far
    partial: bool  # the first period counted, and counting began after its first day


@dataclass(frozen=True)
class Summary:
    period: str
    today: str
    since: str | None  # the first day counted; None before any count
    hits: int  # every day counted, and the live days
    misses: int
    unserved: int
    rows: list[PeriodCount]  # newest first, SHOWN[period] at most
    live_unavailable: str | None = None  # why today's (and any uncounted day's) counts couldn't be read
    read_at: str = ""  # when today's (and any uncounted day's) counts were read from the log, ISO, UTC (issue #100)
    try_again_in: int | None = None  # a refused fresh read (issue #100): the seconds until the next one


@dataclass(frozen=True)
class OriginPeriod:
    """Where one period's requests came from (MON-73)."""
    period: str
    first_day: str
    last_day: str
    requests: int  # the sum of its sites
    sites: dict[str, int]  # kept_sites(): DAY_TOP_SITES by name, OTHER_SITES, NONE, NOT_RECORDED
    clients: dict[str, int]  # by family, NONE (no User-Agent) and NOT_RECORDED
    live: bool
    partial: bool

    @property
    def types(self) -> dict[str, int]:
        """Its requests by client type, the not recorded ones left out."""
        types = dict.fromkeys(CLIENT_TYPES, 0)
        for key, n in self.clients.items():
            if key != NOT_RECORDED:
                types[client_type(key)] += n
        return types


@dataclass(frozen=True)
class OriginSummary:
    period: str
    today: str
    since: str | None  # the first day with a recorded origin
    counted_since: str | None  # the first day counted, as Summary's since (for a partial period)
    requests: int  # every request with a recorded origin, in every day counted and the live days
    top_site: tuple[str, int] | None  # the named site with the most of them
    no_referrer: int
    types: dict[str, int]
    not_recorded: int
    rows: list[OriginPeriod]
    live_unavailable: str | None = None
    read_at: str = ""
    try_again_in: int | None = None


class RequestCounts:
    def __init__(self, store: Store, reader: Reader | None, retention_days: int,
                 clock: Callable[[], datetime] = lambda: datetime.now(UTC),
                 cache_seconds: float = LIVE_CACHE_SECONDS, fresh: FreshReads | None = None):
        self.store = store
        self.reader = reader
        self.retention_days = retention_days
        self.clock = clock
        self.cache_seconds = cache_seconds
        self.fresh = fresh or FreshReads()  # Past requests' Refresh (issue #100), as for its report
        self._cache: dict[str, tuple[datetime, list[DayCount], str | None, datetime]] = {}
        self._lock = threading.Lock()
        # One read of a museum's days at a time (MON-73): the page's two cards ask at once, and the second waits for
        # the first's days instead of reading the log again.
        self._reading: dict[str, threading.Lock] = {}

    def summary(self, tenant: str, period: str, fresh: bool = False) -> Summary:
        """The museum's counts by period for the Past requests page, newest first, with the totals of every day. A
        fresh summary (Refresh, issue #100) reads the days not counted yet from the log again, at most once per
        museum every FRESH_SECONDS; inside that, the kept one stands, with the seconds until the next."""
        now, wait, days, unavailable, read_at = self._read(tenant, period, fresh)
        rows: dict[str, list[DayCount]] = {}
        for count in days:
            rows.setdefault(period_of(count.day, period), []).append(count)
        since = days[0].day if days else None
        shown = [PeriodCount(key, *period_bounds(key, period), sum(d.hits for d in kept), sum(d.misses for d in kept),
                             sum(sum(d.unserved.values()) for d in kept), any(d.live for d in kept),
                             since is not None and period != "day" and since in {d.day for d in kept}
                             and since != period_bounds(key, period)[0])
                 for key, kept in sorted(rows.items(), reverse=True)][:SHOWN[period]]
        return Summary(period, now.astimezone(UTC).date().isoformat(), since, sum(d.hits for d in days),
                       sum(d.misses for d in days), sum(sum(d.unserved.values()) for d in days), shown, unavailable,
                       read_at.isoformat(), wait)

    def origins(self, tenant: str, period: str, fresh: bool = False) -> OriginSummary:
        """Where the museum's requests came from (MON-73), by period for the Past requests page, newest first, from the
        same days as summary(), with the totals of every day."""
        now, wait, days, unavailable, read_at = self._read(tenant, period, fresh)
        grouped: dict[str, list[DayCount]] = {}
        for count in days:
            grouped.setdefault(period_of(count.day, period), []).append(count)
        counted_since = days[0].day if days else None
        rows = []
        for key, kept in sorted(grouped.items(), reverse=True)[:SHOWN[period]]:
            sites: dict[str, int] = {}
            clients: dict[str, int] = {}
            for count in kept:
                day_sites, day_clients = count.where_from()
                _added(sites, day_sites)
                _added(clients, day_clients)
            first, last = period_bounds(key, period)
            rows.append(OriginPeriod(key, first, last, sum(sites.values()), kept_sites(sites), clients,
                                     any(d.live for d in kept), counted_since is not None and period != "day"
                                     and counted_since in {d.day for d in kept} and counted_since != first))
        sites, clients, since = {}, {}, None
        for count in days:
            day_sites, day_clients = count.where_from()
            if since is None and any(n for key, n in day_sites.items() if key != NOT_RECORDED):
                since = count.day
            _added(sites, day_sites)
            _added(clients, day_clients)
        named = [(key, n) for key, n in sites.items() if key not in (NONE, NOT_RECORDED, OTHER_SITES)]
        top = min(named, key=lambda pair: (-pair[1], pair[0])) if named else None
        not_recorded = sites.get(NOT_RECORDED, 0)
        totals = OriginPeriod("", "", "", 0, {}, clients, False, False).types
        return OriginSummary(period, now.astimezone(UTC).date().isoformat(), since, counted_since,
                             sum(sites.values()) - not_recorded, top, sites.get(NONE, 0), totals, not_recorded, rows,
                             unavailable, read_at.isoformat(), wait)

    def _read(self, tenant: str, period: str,
              fresh: bool) -> tuple[datetime, int | None, list[DayCount], str | None, datetime]:
        if period not in PERIODS:
            raise ValueError(f"period must be one of {', '.join(PERIODS)}")
        now = self.clock()
        wait = self.fresh.wait(tenant, now) if fresh else None
        days, unavailable, read_at = self._all_days(tenant, now, fresh and wait is None)
        return now, wait, days, unavailable, read_at

    def _all_days(self, tenant: str, now: datetime, fresh: bool = False) -> tuple[list[DayCount], str | None, datetime]:
        with self._lock:
            reading = self._reading.setdefault(tenant, threading.Lock())
        with reading:
            with self._lock:
                kept = self._cache.get(tenant)
                if kept is not None and kept[0] > now and not fresh:
                    return kept[1], kept[2], kept[3]
            return self._read_days(tenant, now)

    def _read_days(self, tenant: str, now: datetime) -> tuple[list[DayCount], str | None, datetime]:
        today = now.astimezone(UTC).date()
        stored = self.days(tenant, date(2000, 1, 1), today)
        # Not counted yet: today, and yesterday until the worker has counted it (an hour after it ends).
        first_live = today - timedelta(days=1)
        if stored and date.fromisoformat(stored[-1].day) >= first_live:
            first_live = date.fromisoformat(stored[-1].day) + timedelta(days=1)
        live: list[DayCount] = []
        unavailable = None
        try:
            if self.reader is None:
                raise LogUnavailable("The request log isn't available in this environment.")
            tallies = self.reader.tally(tenant, _midnight(first_live), now)
            for day in _each_day(first_live, today):
                tally = tallies.get(day.isoformat())
                if tally is not None or day == today or stored:  # a day before Serena ran here isn't shown
                    live.append(counted(day.isoformat(), tally or Tally(), live=True))
        except (LogUnavailable, TooSlow) as error:
            unavailable = str(error)
        days = stored + live
        with self._lock:
            self._cache[tenant] = (now + timedelta(seconds=self.cache_seconds), days, unavailable, now)
        return days, unavailable, now

    def days(self, tenant: str, first: date, last: date) -> list[DayCount]:
        """The stored counts from first to last (inclusive), oldest first. A day with no item isn't listed."""
        found: list[DayCount] = []
        start: dict[str, Any] | None = None
        while True:
            page = self.store.client.query(
                TableName=self.store.table(tables.REQUEST_COUNTS),
                KeyConditionExpression="pk = :t AND sk BETWEEN :first AND :last",
                ExpressionAttributeValues={":t": {"S": tenant}, ":first": {"S": first.isoformat()},
                                           ":last": {"S": last.isoformat()}},
                **({"ExclusiveStartKey": start} if start else {}))
            found += [DayCount.of(item) for item in page.get("Items", [])]
            start = page.get("LastEvaluatedKey")
            if not start:
                return found

    def count_missing(self, tenant: str) -> list[str]:
        """Counts the days still in the log that have no item yet, and adds where its requests came from to a day
        counted before Serena kept that (MON-73); returns those days. Raises LogUnavailable when the log can't be
        read."""
        if self.reader is None:
            raise LogUnavailable("The request log isn't available in this environment.")
        now = self.clock()
        first, last = earliest_countable(now, self.retention_days), latest_countable(now)
        if first > last:
            return []
        stored = {count.day: count for count in self.days(tenant, first, last)}
        missing = [day for day in _each_day(first, last) if day.isoformat() not in stored]
        without = [day for day in _each_day(first, last)
                   if day.isoformat() in stored and not stored[day.isoformat()].origins]
        needed = sorted(missing + without)
        if not needed:
            return []
        tallies = self.reader.tally(tenant, _midnight(needed[0]), _midnight(needed[-1] + timedelta(days=1)))
        counted_at = now.astimezone(UTC).isoformat(timespec="seconds")
        table = self.store.table(tables.REQUEST_COUNTS)
        written, added = [], []
        for day in missing:
            count = counted(day.isoformat(), tallies.get(day.isoformat(), Tally()), counted_at)
            try:
                self.store.client.put_item(TableName=table, Item=count.item(tenant),
                                           ConditionExpression="attribute_not_exists(pk)")
            except self.store.client.exceptions.ConditionalCheckFailedException:
                continue  # counted in the meantime
            written.append(count.day)
        for day in without:
            # The stored count stands; only where its requests came from is added, measured against its requests.
            kept, tally = stored[day.isoformat()], tallies.get(day.isoformat(), Tally())
            origins = DayCount(kept.day, sites=kept_sites(tally.sites, kept.requests), clients=dict(tally.clients),
                               origins=True, origins_at=counted_at).origin_attributes()
            try:
                self.store.client.update_item(
                    TableName=table, Key={"pk": {"S": tenant}, "sk": {"S": kept.day}},
                    UpdateExpression="SET sites = :sites, clients = :clients, origins_at = :at",
                    ConditionExpression="attribute_exists(pk) AND attribute_not_exists(origins_at)",
                    ExpressionAttributeValues={":sites": origins["sites"], ":clients": origins["clients"],
                                               ":at": origins["origins_at"]})
            except self.store.client.exceptions.ConditionalCheckFailedException:
                continue  # added in the meantime
            added.append(kept.day)
        log.info("requests counted", extra={"museum": tenant, "days": len(written), "origins_added": len(added),
                                            "first": needed[0].isoformat(), "last": needed[-1].isoformat()})
        return sorted(written + added)


def _each_day(first: date, last: date) -> Iterable[date]:
    day = first
    while day <= last:
        yield day
        day += timedelta(days=1)


PERIODS = ("day", "week", "month", "year")


def period_of(day: str, period: str) -> str:
    """The period a UTC day is in: the day itself, its ISO week ("2026-W43", Monday start), month ("2026-10") or year
    ("2026")."""
    when = date.fromisoformat(day)
    if period == "day":
        return day
    if period == "week":
        year, week, _ = when.isocalendar()
        return f"{year}-W{week:02d}"
    if period == "month":
        return day[:7]
    if period == "year":
        return day[:4]
    raise ValueError(f"period must be one of {', '.join(PERIODS)}")


def period_bounds(key: str, period: str) -> tuple[str, str]:
    """A period's first and last days, from period_of()'s key."""
    if period == "day":
        return key, key
    if period == "week":
        year, _, week = key.partition("-W")
        monday = date.fromisocalendar(int(year), int(week), 1)
        return monday.isoformat(), (monday + timedelta(days=6)).isoformat()
    if period == "month":
        first = date.fromisoformat(f"{key}-01")
        following = date(first.year + first.month // 12, first.month % 12 + 1, 1)
        return first.isoformat(), (following - timedelta(days=1)).isoformat()
    if period == "year":
        return f"{key}-01-01", f"{key}-12-31"
    raise ValueError(f"period must be one of {', '.join(PERIODS)}")


def by_period(counts: Iterable[DayCount], period: str) -> list[DayCount]:
    """Days summed by period, oldest first; each sum's `day` is the period ("2026-W43", "2026-10", "2026")."""
    sums: dict[str, DayCount] = {}
    for count in counts:
        key = period_of(count.day, period)
        kept = sums.get(key, DayCount(key))
        unserved = dict(kept.unserved)
        for reason, n in count.unserved.items():
            unserved[reason] = unserved.get(reason, 0) + n
        sums[key] = DayCount(key, kept.hits + count.hits, kept.misses + count.misses, unserved)
    return [sums[key] for key in sorted(sums)]
