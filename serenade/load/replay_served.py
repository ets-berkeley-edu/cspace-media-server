"""Replays another Serena's (production's) requests against QA, for files QA has cached already: the load test of QA
with real images and real traffic (D338). The replay with the simulator (replay.py) is the one that tries fetching.

Run it through `./serena aws replay --events ... --cached ...` (deploy/aws.sh), which refuses any environment but QA,
sets the address, and reads the services' CPU and memory from CloudWatch afterwards. On its own it only plans.

`--events` is the other Serena's log messages (as for served_list.py), and `--cached` the list `./serena aws
fill-cache` saves of the files QA has. Only requests for those files are sent, in their order and spacing, `--speed`
times faster: a request for any other would send QA to PAHMA QA's CollectionSpace. If more than STOP_SHARE of the
answers aren't a stored file, it stops, since something isn't as expected. Redirects aren't followed, except one in
`--follow`.

Python's standard library only. Neither file is ever in this repository."""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
import time
from collections import Counter
from collections.abc import Iterable
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from serenade.load.replay import Outcome, replay, report

PACIFIC = ZoneInfo("America/Los_Angeles")
ORIGINAL = "original"
STOP_SHARE, STOP_FROM = 0.02, 200
Request = tuple[datetime, str]


def read_cached(path: str | Path) -> set[tuple[str, str]]:
    lines = Path(path).read_text(encoding="utf-8").splitlines()
    if not lines or lines[0] != "blob_csid\tsize":
        raise ValueError(f"{path} isn't a list of cached files saved by ./serena aws fill-cache")
    return {(row[0], row[1]) for row in (line.split("\t") for line in lines[1:])}


def requests_for(messages: Iterable[str], museum: str, cached: set[tuple[str, str]]) -> tuple[list[Request], int]:
    """The public's served requests for files QA has, in order, and how many there were in all. Staff requests are left
    out (MON-129): their files may be internal, and QA would refuse their links."""
    pattern = re.compile(rf"/{re.escape(museum)}/imageserver/blobs/([^/]+)/(?:derivatives/([^/]+)/)?content")
    found, served = [], 0
    for message in messages:
        try:
            line = json.loads(message)
        except ValueError:
            continue
        if not isinstance(line, dict) or line.get("message") != "served" or line.get("museum") != museum:
            continue
        if line.get("staff") or line.get("internal"):
            continue
        served += 1
        path = str(line.get("path") or "")
        match = pattern.fullmatch(path)
        if match and line.get("signed") is False and (match[1], match[2] or ORIGINAL) in cached:
            found.append((datetime.fromisoformat(line["time"].replace("Z", "+00:00")).astimezone(PACIFIC), path))
    return sorted(found), served


def busiest_hour(requests: list[Request]) -> datetime:
    counts = Counter(at.replace(minute=0, second=0, microsecond=0) for at, _ in requests)
    return max(counts, key=lambda hour: (counts[hour], -hour.timestamp()))


class Failing:
    """replay()'s `stop`: whether too many answers so far weren't a stored file. Each outcome is counted once."""

    def __init__(self) -> None:
        self.seen = self.bad = 0

    def __call__(self, outcomes: list[Outcome]) -> bool:
        self.bad += sum(o.answer != "served" for o in outcomes[self.seen:])
        self.seen = len(outcomes)
        return self.seen >= STOP_FROM and self.bad > STOP_SHARE * self.seen


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Replay another Serena's requests against QA (./serena aws replay).")
    parser.add_argument("--events", required=True, help="the other Serena's log messages, a JSON list")
    parser.add_argument("--cached", required=True, help="the files QA has, saved by ./serena aws fill-cache")
    which = parser.add_mutually_exclusive_group(required=True)
    which.add_argument("--busiest", choices=("hour",), help="the busiest hour, counting the files QA has")
    which.add_argument("--from", dest="start", help="the slice's start, Pacific time (2026-12-20T10:00)")
    parser.add_argument("--minutes", type=float, default=60.0, help="the slice's length (default 60)")
    parser.add_argument("--speed", type=float, default=1.0, help="1 is the real rate; 20 twenty times faster")
    parser.add_argument("--concurrency", type=int, default=128, help="at most this many requests in flight")
    parser.add_argument("--follow", type=int, default=0, help="follow one redirect in N (default none)")
    parser.add_argument("--museum", default="pahma")
    parser.add_argument("--url", help="QA's address (./serena aws replay sets it)")
    parser.add_argument("--env", help="the environment's name (./serena aws replay sets it)")
    parser.add_argument("--summary", help="write the run's figures here as JSON")
    parser.add_argument("--dry-run", action="store_true", help="only print the slice")
    args = parser.parse_args(argv)
    if args.speed <= 0 or args.minutes <= 0 or args.concurrency < 1 or args.follow < 0:
        parser.error("--speed and --minutes must be above 0, --concurrency at least 1, --follow 0 or more")
    try:
        cached = read_cached(args.cached)
    except ValueError as error:
        parser.error(str(error))
    everything, served = requests_for(json.loads(Path(args.events).read_text(encoding="utf-8")), args.museum, cached)
    if not everything:
        parser.error("no request in the log is for a file QA has")
    start = busiest_hour(everything) if args.busiest else datetime.fromisoformat(args.start)
    start = start if start.tzinfo else start.replace(tzinfo=PACIFIC)
    end = start + timedelta(minutes=args.minutes)
    chosen = [(at, path) for at, path in everything if start <= at < end]
    if not chosen:
        parser.error("no request for a file QA has in that time")
    seconds = args.minutes * 60 / args.speed
    print(f"The log's requests for files QA has: {len(everything):,} of {served:,}")
    print(f"Slice: {start:%Y-%m-%d %H:%M %Z} for {args.minutes:g} minutes: {len(chosen):,} requests for "
          f"{len({path for _, path in chosen}):,} files")
    print(f"  at speed {args.speed:g}: about {seconds / 60:.1f} minutes, {len(chosen) / seconds:.1f} requests a second")
    if args.dry_run:
        return 0
    if os.environ.get("SERENA_REPLAY_QA") != "true" or not args.url:
        print("This sends requests only through ./serena aws replay, to QA.", file=sys.stderr)
        return 2
    print(f"Replaying against {args.url} ...", flush=True)
    began, t = datetime.now().astimezone(), time.monotonic()
    planned = [((at - start).total_seconds(), "GET", path, path, args.museum) for at, path in chosen]
    outcomes = replay(args.url, planned, speed=args.speed, concurrency=args.concurrency, follow=args.follow,
                      progress=lambda line: print(line, flush=True), stop=Failing())
    figures = report(outcomes, time.monotonic() - t)
    figures["window"] = {"start": began.isoformat(), "end": datetime.now().astimezone().isoformat()}
    figures["slice"] = {"start": start.isoformat(), "minutes": args.minutes, "speed": args.speed,
                        "planned": len(chosen)}
    print(json.dumps(figures, indent=2))
    if args.summary:
        Path(args.summary).write_text(json.dumps(figures), encoding="utf-8")
    if len(outcomes) < len(chosen):
        print("STOPPED: too many answers weren't a stored file. Look at the answers above before running it again.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
