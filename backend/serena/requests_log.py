"""What Serena served and couldn't serve, read from its log, for the admin app's Past requests page (design: The
Past requests page; decided October 12, 2026, D100 to D113).

The app logs one line per request: "served" (with the path, kind, cache hit or miss and whether a signed link was
used) or "unserved" (with the reason and the path). Paths never carry the PDF link suffix or a query string, and no
line holds an IP address, a signed link's uid or sig, or an email address. A report runs eight fixed queries for one
museum over one range: the lines, newest first (at most MAX_LINES), served requests by day, unserved requests by day
and reason, the most-requested paths, served requests by size (Richard, October 14, 2026), served requests by
cache, hit or miss (issue #96), and requests by referring site and by client (MON-73). A tally, for the
worker's daily request counts (issue #96), runs two more: served requests by day and cache (hit or miss), and unserved
requests by day and reason.

In AWS, CloudWatchReader runs them with CloudWatch Logs Insights on the app's log group. Locally and in tests,
FileReader runs the same queries in Python over the JSON lines the app also writes to a file (SERENA_LOG_FILE).
Logs Insights can't limit a query to one museum; the museum filter in every query does, and the museum in it always
comes from Serena's list of museums."""
from __future__ import annotations

import json
import logging
import math
import re
import threading
import time
from collections import Counter
from collections.abc import Callable, Iterable, Iterator
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from enum import StrEnum
from pathlib import Path
from typing import Any, Protocol, TypeVar

log = logging.getLogger("serena.requests_log")

RANGES = {"1h": timedelta(hours=1), "24h": timedelta(hours=24), "7d": timedelta(days=7)}  # D106
DEFAULT_RANGE = "24h"
MAX_LINES = 10_000  # the most a Logs Insights query returns (D107)
TOP_PATHS = 10  # Most requested (issue #95)
TOP_SITES = 10  # Top referring sites (MON-73): the rest are counted together as Other sites
CACHE_SECONDS = 60.0  # D108: reloads within a minute don't start new queries
FRESH_SECONDS = 10.0  # issue #100: Refresh reads the log again at most once per museum in this time
WAIT_SECONDS = 30.0  # D108: past this, the queries are stopped and the admin is asked for a shorter range
LOGGERS = {"served": "serena.imageserver", "unserved": "serena.unserved"}
# A cspace error's line also carries where the request came from and what CollectionSpace answered (MON-74): the
# Past requests page's cspace error dialog shows them. Logs Insights leaves out a field a line doesn't have.
DETAILS = ("request_id", "referrer", "client", "route", "build", "cspace_step", "cspace_status", "cspace_seconds",
           "cspace_type", "cspace_length", "cspace_first_line", "cspace_print", "media", "failed_at", "remembered")
# A staff request's mark (MON-129): staff, its portal when its link was valid, and internal when the file served was.
STAFF = ("staff", "portal", "internal")
TASK = "task"  # the web task that answered: the end of its log stream's name, in AWS
CSPACE_ERROR = "cspace_error"
_MUSEUM = re.compile(r"^[a-z]+$")


class QueryKind(StrEnum):
    LINES = "lines"
    SERVED_BY_DAY = "served_by_day"
    UNSERVED_BY_DAY = "unserved_by_day"
    TOP_PATHS = "top_paths"
    SERVED_BY_SIZE = "served_by_size"
    SERVED_BY_CACHE = "served_by_cache"
    SITES = "sites"  # MON-73
    CLIENTS = "clients"  # MON-73


class LogUnavailable(Exception):
    """The log couldn't be read: not configured here, a failed query, or one that took too long."""


class TooSlow(LogUnavailable):
    pass


@dataclass(frozen=True)
class Line:
    at: str  # ISO time, UTC
    outcome: str  # served or unserved
    reason: str  # unserved only; "" when served
    path: str
    kind: str  # "" when not known (an unserved request)
    cache: str  # hit or miss; "" when unserved
    signed: bool
    details: dict[str, str] = field(default_factory=dict)  # a cspace error's (MON-74); empty for any other line
    # Where the request came from (MON-74, D318): referrer, client and route, as logged ("" for a referrer or client
    # the request didn't send). None for a line logged before that build: not recorded, which isn't "none".
    origin: dict[str, str] | None = None
    staff: bool = False  # asked for on the staff paths (MON-129), whatever its link
    portal: str = ""  # the portal whose valid staff link it came with
    internal: bool = False  # it was served an internal image, not a public one


@dataclass(frozen=True)
class Day:
    day: str  # YYYY-MM-DD, UTC
    served: int
    unserved: dict[str, int]  # by reason


NONE = "(none)"  # a filter's value for requests that sent no referrer, or no User-Agent (MON-73)
NOT_RECORDED = "(not recorded)"  # and for lines logged before Serena recorded where requests came from


@dataclass
class OriginCount:
    """The range's requests from one referring site or one client (MON-73), served and unserved (by reason). `kind` is
    "site" or "client"; "other" for the sites past the top TOP_SITES, counted together (`others` of them); "none" for
    requests that sent none; "not_recorded" for lines logged before Serena recorded where requests came from."""
    kind: str
    key: str = ""  # the site or client family; "" for the other kinds
    served: int = 0
    unserved: dict[str, int] = field(default_factory=dict)
    no_referrer: int = 0  # requests that sent no referrer (Requests by client); 0 when not recorded
    others: int = 0

    @property
    def requests(self) -> int:
        return self.served + sum(self.unserved.values())

    def add(self, other: OriginCount) -> None:
        self.served += other.served
        self.no_referrer += other.no_referrer
        for reason, n in other.unserved.items():
            self.unserved[reason] = self.unserved.get(reason, 0) + n


@dataclass
class Tally:
    """One museum's requests in one UTC day (issue #96): served requests by cache, unserved requests by reason; and
    since MON-73 its requests by referring site and by client, each keyed by the value, NONE or NOT_RECORDED."""
    hits: int = 0
    misses: int = 0
    unserved: dict[str, int] = field(default_factory=dict)
    sites: dict[str, int] = field(default_factory=dict)
    clients: dict[str, int] = field(default_factory=dict)

    @property
    def served(self) -> int:
        return self.hits + self.misses


@dataclass(frozen=True)
class Report:
    museum: str
    range: str
    start: datetime
    end: datetime
    days: list[Day]
    top_paths: list[tuple[str, int]]
    lines: list[Line]
    by_size: dict[str, int] = field(default_factory=dict)  # served requests; "" for a line logged without its size
    by_cache: dict[str, int] = field(default_factory=dict)  # served requests: hit or miss (issue #96)
    sites: list[OriginCount] = field(default_factory=list)  # MON-73: the top sites, other, none, not recorded
    clients: list[OriginCount] = field(default_factory=list)  # MON-73: most requests first, then none, not recorded

    @property
    def truncated(self) -> bool:
        return len(self.lines) >= MAX_LINES


Row = dict[str, str]
K = TypeVar("K", bound=str)  # a query's name: a QueryKind, or a tally's "served" or "unserved"


class Reader(Protocol):
    def run(self, museum: str, start: datetime, end: datetime) -> dict[QueryKind, list[Row]]: ...

    def tally(self, museum: str, start: datetime, end: datetime) -> dict[str, Tally]: ...


def _checked(museum: str) -> str:
    if not _MUSEUM.match(museum):
        raise ValueError("a museum key is lowercase letters only")
    return museum


def _base(museum: str) -> str:
    return (f'filter museum = "{_checked(museum)}" and '
            f'((message = "served" and logger = "{LOGGERS["served"]}") or '
            f'(message = "unserved" and logger = "{LOGGERS["unserved"]}"))')


def query_text(kind: QueryKind, museum: str) -> str:
    """The Logs Insights query. `museum` comes from Serena's list of museums and is checked again here, so nothing
    an admin types can change a query."""
    base = _base(museum)
    if kind is QueryKind.LINES:
        return (f"fields time, message, reason, path, kind, cache, signed, {', '.join(STAFF + DETAILS)}, "
                "@logStream "
                f"| {base} "
                f"| sort @timestamp desc | limit {MAX_LINES}")
    if kind is QueryKind.SERVED_BY_DAY:
        return f'{base} | filter message = "served" | stats count(*) as requests by datefloor(@timestamp, 1d) as day'
    if kind is QueryKind.UNSERVED_BY_DAY:
        return (f'{base} | filter message = "unserved" '
                "| stats count(*) as requests by datefloor(@timestamp, 1d) as day, reason")
    if kind is QueryKind.SERVED_BY_SIZE:
        return f'{base} | filter message = "served" | stats count(*) as requests by size'
    if kind is QueryKind.SERVED_BY_CACHE:
        return f'{base} | filter message = "served" | stats count(*) as requests by cache'
    # MON-73: a line with a route was logged with its origin (every line since MON-74's build has one); a line without
    # one is counted as not recorded. Serena logs "" for a referrer or client the request didn't send.
    if kind is QueryKind.SITES:
        return (f"{base} | stats count(*) as requests by referrer, message, reason, ispresent(route) as recorded "
                f"| sort requests desc | limit {MAX_LINES}")
    if kind is QueryKind.CLIENTS:
        return (f"{base} | stats count(*) as requests by client, message, reason, ispresent(route) as recorded, "
                f"isblank(referrer) as no_referrer | sort requests desc | limit {MAX_LINES}")
    return f"{base} | stats count(*) as requests by path | sort requests desc | limit {TOP_PATHS}"


def tally_texts(museum: str) -> dict[str, str]:
    """The tally's four Logs Insights queries: served requests by day and cache, and unserved requests by day and
    reason (the same query as the report's), issue #96; and requests by day and referring site, and by day and
    client, each with whether the line has a route (MON-73). The sites' rows are sorted by requests, so the rows a
    10,000-row answer leaves out are the least-requested sites, which the counts keep only as Other sites."""
    base = _base(museum)
    return {"served": f'{base} | filter message = "served" '
                      f"| stats count(*) as requests by datefloor(@timestamp, 1d) as day, cache",
            "unserved": query_text(QueryKind.UNSERVED_BY_DAY, museum),
            "sites": (f"{base} | stats count(*) as requests by datefloor(@timestamp, 1d) as day, referrer, "
                      f"ispresent(route) as recorded | sort requests desc | limit {MAX_LINES}"),
            "clients": (f"{base} | stats count(*) as requests by datefloor(@timestamp, 1d) as day, client, "
                        f"ispresent(route) as recorded | sort requests desc | limit {MAX_LINES}")}


def _origin_key(row: Row, field_name: str) -> str:
    """A sites or clients row's key: the value, NONE when the request sent none, NOT_RECORDED without a route."""
    if not _true(row.get("recorded")):
        return NOT_RECORDED
    return row.get(field_name) or NONE


def tallies(served: Iterable[Row], unserved: Iterable[Row], sites: Iterable[Row] = (),
            clients: Iterable[Row] = ()) -> dict[str, Tally]:
    """The tally's rows, by UTC day (YYYY-MM-DD). A served line's cache is hit or miss; any other is left out."""
    days: dict[str, Tally] = {}
    for row in served:
        tally = days.setdefault(_day(row.get("day", "")), Tally())
        if row.get("cache") == "hit":
            tally.hits += int(row.get("requests", "0"))
        elif row.get("cache") == "miss":
            tally.misses += int(row.get("requests", "0"))
    for row in unserved:
        tally = days.setdefault(_day(row.get("day", "")), Tally())
        reason = row.get("reason", "")
        tally.unserved[reason] = tally.unserved.get(reason, 0) + int(row.get("requests", "0"))
    for rows, field_name, counted in ((sites, "referrer", "sites"), (clients, "client", "clients")):
        for row in rows:
            by_key: dict[str, int] = getattr(days.setdefault(_day(row.get("day", "")), Tally()), counted)
            key = _origin_key(row, field_name)
            by_key[key] = by_key.get(key, 0) + int(row.get("requests", "0"))
    return days


class CloudWatchReader:
    """Runs the eight queries with CloudWatch Logs Insights, at the same time, and waits for them (D108)."""

    def __init__(self, client: Any, log_group: str, wait_seconds: float = WAIT_SECONDS, poll_seconds: float = 1.0,
                 sleep: Callable[[float], None] = time.sleep, monotonic: Callable[[], float] = time.monotonic):
        self.client = client
        self.log_group = log_group
        self.wait_seconds = wait_seconds
        self.poll_seconds = poll_seconds
        self.sleep = sleep
        self.monotonic = monotonic

    def run(self, museum: str, start: datetime, end: datetime) -> dict[QueryKind, list[Row]]:
        return self._queries(museum, start, end, {
            # the API's limit, not the query's, decides how many rows come back (issue #95)
            kind: (query_text(kind, museum), TOP_PATHS if kind is QueryKind.TOP_PATHS else MAX_LINES)
            for kind in QueryKind})

    def tally(self, museum: str, start: datetime, end: datetime) -> dict[str, Tally]:
        """Requests by UTC day from start (inclusive) to end (exclusive): a day starting at end is left out, and the
        day end falls in is kept when end is later than its midnight (today, so far)."""
        texts = {name: (text, MAX_LINES) for name, text in tally_texts(museum).items()}
        rows = self._queries(museum, start, end, texts)
        return {day: tally for day, tally in tallies(rows["served"], rows["unserved"], rows["sites"],
                                                     rows["clients"]).items()
                if start.date().isoformat() <= day <= (end - timedelta(microseconds=1)).date().isoformat()}

    def _queries(self, museum: str, start: datetime, end: datetime,
                 texts: dict[K, tuple[str, int]]) -> dict[K, list[Row]]:
        ids: dict[K, str] = {}
        try:
            for name, (text, limit) in texts.items():
                ids[name] = self.client.start_query(
                    logGroupName=self.log_group, startTime=int(start.timestamp()), endTime=int(end.timestamp()),
                    queryString=text, limit=limit)["queryId"]
            return self._wait(ids)
        except LogUnavailable:
            raise
        except Exception as error:
            log.warning("could not query the log", extra={"museum": museum, "error": type(error).__name__})
            self._stop(ids)
            raise LogUnavailable("Serena couldn't read its log just now. Try again in a minute.") from error

    def _wait(self, ids: dict[K, str]) -> dict[K, list[Row]]:
        deadline = self.monotonic() + self.wait_seconds
        done: dict[K, list[Row]] = {}
        while True:
            for kind, query_id in ids.items():
                if kind in done:
                    continue
                answer = self.client.get_query_results(queryId=query_id)
                status = answer["status"]
                if status == "Complete":
                    done[kind] = [{cell["field"]: cell["value"] for cell in row} for row in answer["results"]]
                elif status not in ("Scheduled", "Running"):
                    self._stop({k: v for k, v in ids.items() if k not in done})
                    raise LogUnavailable(f"A query of the log ended {status.lower()}. Try again in a minute.")
            if len(done) == len(ids):
                return done
            if self.monotonic() >= deadline:
                self._stop({k: v for k, v in ids.items() if k not in done})
                raise TooSlow("Reading the log took too long. Choose a shorter range, or try again in a minute.")
            self.sleep(self.poll_seconds)

    def _stop(self, ids: dict[K, str]) -> None:
        for query_id in ids.values():
            try:
                self.client.stop_query(queryId=query_id)
            except Exception as error:  # it may have finished in the meantime
                log.info("could not stop a query of the log", extra={"error": type(error).__name__})


class FileReader:
    """Local development and tests (D109): the same eight queries, in Python, over the JSON lines the app writes to
    a file (and its one rotated copy, <file>.1)."""

    def __init__(self, path: str | Path):
        self.path = Path(path)

    def entries(self) -> Iterator[dict[str, Any]]:
        for file in (Path(f"{self.path}.1"), self.path):
            if not file.exists():
                continue
            with file.open(encoding="utf-8") as lines:
                for text in lines:
                    try:
                        entry = json.loads(text)
                    except ValueError:
                        continue
                    if isinstance(entry, dict):
                        yield entry

    def _chosen(self, museum: str, start: datetime, end: datetime,
                inclusive: bool = True) -> list[tuple[datetime, dict[str, Any]]]:
        """The museum's served and unserved lines from start to end, newest first."""
        _checked(museum)
        chosen = []
        for entry in self.entries():
            message = entry.get("message")
            if entry.get("museum") != museum or LOGGERS.get(str(message)) != entry.get("logger"):
                continue
            try:
                at = datetime.fromisoformat(str(entry["time"]))
            except (KeyError, ValueError):
                continue
            if start <= at and (at <= end if inclusive else at < end):
                chosen.append((at, entry))
        chosen.sort(key=lambda pair: pair[0], reverse=True)
        return chosen

    def tally(self, museum: str, start: datetime, end: datetime) -> dict[str, Tally]:
        served: Counter[tuple[str, str]] = Counter()
        unserved: Counter[tuple[str, str]] = Counter()
        sites: Counter[tuple[str, str, str]] = Counter()
        clients: Counter[tuple[str, str, str]] = Counter()
        for at, entry in self._chosen(museum, start, end, inclusive=False):
            day = at.astimezone(UTC).date().isoformat()
            if entry["message"] == "served":
                served[(day, _text(entry.get("cache")))] += 1
            else:
                unserved[(day, _text(entry.get("reason")))] += 1
            recorded = "1" if entry.get("route") is not None else "0"
            sites[(day, _text(entry.get("referrer")), recorded)] += 1
            clients[(day, _text(entry.get("client")), recorded)] += 1
        return tallies([{"day": day, "cache": cache, "requests": str(n)} for (day, cache), n in served.items()],
                       [{"day": day, "reason": reason, "requests": str(n)} for (day, reason), n in unserved.items()],
                       [{"day": day, "referrer": site, "recorded": recorded, "requests": str(n)}
                        for (day, site, recorded), n in sites.items()],
                       [{"day": day, "client": client, "recorded": recorded, "requests": str(n)}
                        for (day, client, recorded), n in clients.items()])

    def run(self, museum: str, start: datetime, end: datetime) -> dict[QueryKind, list[Row]]:
        chosen = self._chosen(museum, start, end)
        lines = [{key: _text(entry.get(key)) for key in ("time", "message", "reason", "path", "kind", "cache",
                                                          "signed", *STAFF, *DETAILS) if entry.get(key) is not None}
                 for _, entry in chosen[:MAX_LINES]]
        served: Counter[str] = Counter()
        unserved: Counter[tuple[str, str]] = Counter()
        paths: Counter[str] = Counter()
        sizes: Counter[str] = Counter()
        caches: Counter[str] = Counter()
        sites: Counter[tuple[str, str, str, str]] = Counter()
        clients: Counter[tuple[str, str, str, str, str]] = Counter()
        for at, entry in chosen:
            recorded = "1" if entry.get("route") is not None else "0"  # Logs Insights' ispresent(route)
            reason = _text(entry.get("reason"))
            sites[(_text(entry.get("referrer")), entry["message"], reason, recorded)] += 1
            no_referrer = "1" if not entry.get("referrer") else "0"  # isblank(referrer): missing or ""
            clients[(_text(entry.get("client")), entry["message"], reason, recorded, no_referrer)] += 1
            day = f"{at.astimezone(UTC).date().isoformat()} 00:00:00.000"
            if entry["message"] == "served":
                served[day] += 1
                sizes[_text(entry.get("size"))] += 1
                caches[_text(entry.get("cache"))] += 1
            else:
                unserved[(day, _text(entry.get("reason")))] += 1
            paths[_text(entry.get("path"))] += 1
        return {
            QueryKind.LINES: lines,
            QueryKind.SERVED_BY_DAY: [{"day": day, "requests": str(n)} for day, n in served.items()],
            QueryKind.UNSERVED_BY_DAY: [{"day": day, "reason": reason, "requests": str(n)}
                                        for (day, reason), n in unserved.items()],
            QueryKind.TOP_PATHS: [{"path": path, "requests": str(n)}
                                  for path, n in sorted(paths.items(), key=lambda p: (-p[1], p[0]))[:TOP_PATHS]],
            QueryKind.SERVED_BY_SIZE: [{"size": size, "requests": str(n)} for size, n in sizes.items()],
            QueryKind.SERVED_BY_CACHE: [{"cache": cache, "requests": str(n)} for cache, n in caches.items()],
            QueryKind.SITES: [{"referrer": site, "message": message, "reason": reason, "recorded": recorded,
                               "requests": str(n)} for (site, message, reason, recorded), n in sites.items()],
            QueryKind.CLIENTS: [{"client": client, "message": message, "reason": reason, "recorded": recorded,
                                 "no_referrer": no_referrer, "requests": str(n)}
                                for (client, message, reason, recorded, no_referrer), n in clients.items()],
        }


def _text(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, bool):
        return "true" if value else "false"
    return str(value)


def _day(value: str) -> str:
    return value[:10]  # "2026-10-12 00:00:00.000" from datefloor


def _details(row: Row) -> dict[str, str]:
    """A cspace error line's details (MON-74), with the web task from its log stream (ECS names a stream
    <prefix>/<container>/<task ID>); nothing for any other line."""
    if row.get("reason") != CSPACE_ERROR:
        return {}
    found = {key: row[key] for key in DETAILS if row.get(key)}
    stream = row.get("@logStream", "")
    if stream:
        found[TASK] = stream.rsplit("/", 1)[-1]
    return found


def _origin(row: Row) -> dict[str, str] | None:
    """A line's origin (MON-74): None when it was logged without one (before that build), which a route shows."""
    if not row.get("route"):
        return None
    return {"referrer": row.get("referrer", ""), "client": row.get("client", ""), "route": row["route"]}


def _true(value: str | None) -> bool:
    return (value or "").lower() in ("1", "true")


def _origin_counts(rows: Iterable[Row], field_name: str, kind: str) -> dict[tuple[str, str], OriginCount]:
    """The SITES or CLIENTS query's rows (MON-73), added up by (kind, key): a site or client, "none", "not_recorded"."""
    counts: dict[tuple[str, str], OriginCount] = {}
    for row in rows:
        key = row.get(field_name, "")
        which = (kind, key) if _true(row.get("recorded")) and key else (
            ("none", "") if _true(row.get("recorded")) else ("not_recorded", ""))
        count = counts.setdefault(which, OriginCount(kind=which[0], key=which[1]))
        n = int(row.get("requests", "0"))
        if row.get("message") == "served":
            count.served += n
        else:
            reason = row.get("reason", "")
            count.unserved[reason] = count.unserved.get(reason, 0) + n
        if which[0] != "not_recorded" and _true(row.get("no_referrer")):
            count.no_referrer += n
    return counts


def _by_requests(counts: Iterable[OriginCount]) -> list[OriginCount]:
    return sorted(counts, key=lambda c: (-c.requests, c.key))


def top_sites(rows: Iterable[Row]) -> list[OriginCount]:
    """Top referring sites (MON-73): the TOP_SITES sites with the most requests, then the rest as one "other", then
    requests that sent none, then those not recorded."""
    counts = _origin_counts(rows, "referrer", "site")
    named = _by_requests(c for c in counts.values() if c.kind == "site")
    shown = named[:TOP_SITES]
    if rest := named[TOP_SITES:]:
        other = OriginCount(kind="other", others=len(rest))
        for count in rest:
            other.add(count)
        shown.append(other)
    return shown + [counts[k] for k in (("none", ""), ("not_recorded", "")) if k in counts]


def by_client(rows: Iterable[Row]) -> list[OriginCount]:
    """Requests by client (MON-73): each family, most requests first, then requests with no User-Agent, then those not
    recorded."""
    counts = _origin_counts(rows, "client", "client")
    return (_by_requests(c for c in counts.values() if c.kind == "client")
            + [counts[k] for k in (("none", ""), ("not_recorded", "")) if k in counts])


def build(museum: str, range_: str, start: datetime, end: datetime, rows: dict[QueryKind, list[Row]]) -> Report:
    days: dict[str, tuple[int, dict[str, int]]] = {}
    for row in rows[QueryKind.SERVED_BY_DAY]:
        day = _day(row.get("day", ""))
        served, unserved = days.get(day, (0, {}))
        days[day] = (served + int(row.get("requests", "0")), unserved)
    for row in rows[QueryKind.UNSERVED_BY_DAY]:
        day = _day(row.get("day", ""))
        served, unserved = days.get(day, (0, {}))
        reason = row.get("reason", "")
        unserved[reason] = unserved.get(reason, 0) + int(row.get("requests", "0"))
        days[day] = (served, unserved)
    lines = [Line(
        at=row.get("time", ""), outcome=row.get("message", ""), reason=row.get("reason", ""),
        path=row.get("path", ""), kind=row.get("kind", ""), cache=row.get("cache", ""),
        # "signed" is logged for a staff link too; here it means a reader's link to a restricted file (D105)
        signed=_true(row.get("signed")) and not _true(row.get("staff")), details=_details(row), origin=_origin(row),
        staff=_true(row.get("staff")), portal=row.get("portal", ""), internal=_true(row.get("internal")))
        for row in rows[QueryKind.LINES]]
    return Report(
        museum=museum, range=range_, start=start, end=end,
        days=[Day(day, served, dict(sorted(unserved.items()))) for day, (served, unserved) in sorted(days.items(),
                                                                                                   reverse=True)],
        top_paths=[(row.get("path", ""), int(row.get("requests", "0")))
                   for row in rows[QueryKind.TOP_PATHS][:TOP_PATHS]],
        lines=lines,
        by_size={row.get("size", ""): int(row.get("requests", "0")) for row in rows.get(QueryKind.SERVED_BY_SIZE, [])},
        by_cache={row.get("cache", ""): int(row.get("requests", "0"))
                  for row in rows.get(QueryKind.SERVED_BY_CACHE, [])},
        sites=top_sites(rows.get(QueryKind.SITES, [])),
        clients=by_client(rows.get(QueryKind.CLIENTS, [])))


class FreshReads:
    """Past requests' Refresh (issue #100): it reads the log again now, skipping the minute a report is kept, at most
    once per museum every FRESH_SECONDS in this web task, so repeated clicks can't flood Logs Insights. Inside that
    time the kept answer stands, and the page says when to try again."""

    def __init__(self, seconds: float = FRESH_SECONDS):
        self.seconds = seconds
        self._last: dict[str, datetime] = {}
        self._lock = threading.Lock()

    def wait(self, museum: str, now: datetime) -> int | None:
        """None: read the log again now (the time is noted); otherwise the whole seconds until the next fresh read."""
        with self._lock:
            last = self._last.get(museum)
            if last is not None and (left := self.seconds - (now - last).total_seconds()) > 0:
                return max(1, math.ceil(left))
            self._last[museum] = now
            return None


@dataclass
class Requests:
    """Reports by museum and range, each kept CACHE_SECONDS so reloads don't start new queries (D108). A report is as
    of its `end`, when Serena read the log."""

    reader: Reader | None
    clock: Callable[[], datetime] = field(default=lambda: datetime.now(UTC))
    cache_seconds: float = CACHE_SECONDS
    fresh: FreshReads = field(default_factory=FreshReads)
    _cache: dict[tuple[str, str], tuple[datetime, Report]] = field(default_factory=dict)
    _lock: threading.Lock = field(default_factory=threading.Lock)

    def report(self, museum: str, range_: str) -> Report:
        return self.read(museum, range_)[0]

    def read(self, museum: str, range_: str, fresh: bool = False) -> tuple[Report, int | None]:
        """The museum's report for the range, and, for a fresh read refused by the limit, the seconds until the next
        one (issue #100). A fresh read skips the kept report and replaces it."""
        if self.reader is None:
            raise LogUnavailable("The request log isn't available in this environment.")
        if range_ not in RANGES:
            raise ValueError(f"range must be one of {', '.join(RANGES)}")
        now = self.clock()
        wait = self.fresh.wait(museum, now) if fresh else None
        if not fresh or wait is not None:
            with self._lock:
                kept = self._cache.get((museum, range_))
                if kept is not None and kept[0] > now:
                    return kept[1], wait
        start = now - RANGES[range_]
        report = build(museum, range_, start, now, self.reader.run(museum, start, now))
        with self._lock:
            self._cache[(museum, range_)] = (now + timedelta(seconds=self.cache_seconds), report)
        return report, wait


def origin_value(line: Line, field_name: str) -> str:
    """A line's referrer or client as a filter names it (MON-73): the value, NONE or NOT_RECORDED."""
    if line.origin is None:
        return NOT_RECORDED
    return line.origin.get(field_name) or NONE


def lines_matching(report: Report, outcome: str | None, reason: str | None, site: str | None = None,
                   client: str | None = None) -> Iterable[Line]:
    """The lines a filter on the page shows (D113): by outcome (served or unserved), by reason, and by referring site
    and client (MON-73)."""
    for line in report.lines:
        if outcome and line.outcome != outcome:
            continue
        if reason and line.reason != reason:
            continue
        if site and origin_value(line, "referrer") != site:
            continue
        if client and origin_value(line, "client") != client:
            continue
        yield line
