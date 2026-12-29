"""Fills Serena QA's cache with files another Serena (production) has already served, so that QA can be load-tested with
real images: PAHMA QA's CollectionSpace has the records but not the files.

`./serena aws fill-cache` runs it, once, as a task in QA made from the web app's own task definition, so it has the
app's image, settings and permissions and nothing is deployed. It isn't part of Serena: the command puts this file and
the list (served_list.py) in QA's bucket, and the task checks this file's hash before running it.

For each file on the list, in order:
- one QA has cached already is skipped, so running it again carries on where it stopped;
- one QA wouldn't serve the public (not listed, restricted, recalled, a size the museum doesn't serve), or in a size the
  museum watermarks (Serena makes that copy itself), is skipped;
- the other Serena is asked for it as a visitor would, at most --per-second a second. Only a redirect to a stored file
  (/<museum>/objects/<sha256>) counts: its unavailable image is never stored;
- the file is stored as Serena stores one it fetched (objects/<sha256>, then the cache index), and only if its bytes
  have that hash.

It only reads from the other Serena, and stops after STOP_AFTER failures in a row, so it doesn't keep asking a Serena
that has trouble. At the end it writes the list of files QA has (cached.tsv, beside the list), which the replay of the
other Serena's requests needs (replay_served.py). It writes only where QA's settings say, and refuses to run with any
other environment's."""
from __future__ import annotations

import argparse
import hashlib
import re
import sys
import tempfile
import threading
import time
from collections import Counter
from collections.abc import Callable, Iterable
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from typing import Any
from urllib.parse import urlsplit

import boto3
import httpx
from botocore.exceptions import ClientError
from serena import cache_index, museum, paths, servability
from serena.config import Settings, get_settings
from serena.fetch import ALLOWED_TYPES
from serena.museum import Museum
from serena.store import Store, dynamodb_client

QA_PREFIX = "serena-qa"  # QA's SERENA_TABLE_PREFIX: the only environment this writes to
STOP_AFTER = 20
MAX_BYTES = 500 * 1024 * 1024
AGENT = "serena-cache-fill"
STORED, CACHED = "stored", "already cached"
# Outcomes that say the other Serena, or the way to it, has trouble
FAILURES = frozenset({"no answer", "not a stored file", "download failed", "wrong bytes", "error"})


class Pace:
    """At most `per_second` starts a second, over all the workers."""

    def __init__(self, per_second: float, clock: Callable[[], float] = time.monotonic,
                 sleep: Callable[[float], None] = time.sleep):
        self.gap, self.clock, self.sleep = 1 / per_second, clock, sleep
        self._next = 0.0
        self._guard = threading.Lock()

    def wait(self) -> None:
        with self._guard:
            now = self.clock()
            start = max(now, self._next)
            self._next = start + self.gap
        if start > now:
            self.sleep(start - now)


class Filler:
    def __init__(self, configured: Museum, store: Store, s3: Any, bucket: str, http: httpx.Client, source: str,
                 pace: Pace):
        self.museum, self.store, self.s3, self.bucket = configured, store, s3, bucket
        self.http, self.source, self.pace = http, source.rstrip("/"), pace
        self.outcomes: Counter[str] = Counter()
        self.cached: list[tuple[str, str]] = []  # the files QA has: stored now, or before
        self.bytes = 0
        self.stopped = False
        self._in_a_row = 0
        self._guard = threading.Lock()

    def run(self, files: Iterable[tuple[str, str]], workers: int = 4, every: int = 100) -> None:
        def one(file: tuple[str, str]) -> None:
            if self.stopped:
                return
            try:
                outcome, size = self.fill(*file)
            except Exception as error:  # one file's trouble doesn't end the run; many in a row do
                print(f"{file[0]} {file[1]}: {type(error).__name__}", flush=True)
                outcome, size = "error", 0
            with self._guard:
                self.outcomes[outcome] += 1
                self.bytes += size
                if outcome in (STORED, CACHED):
                    self.cached.append(file)
                if outcome in FAILURES:
                    self._in_a_row += 1
                elif outcome == STORED:
                    self._in_a_row = 0
                self.stopped = self.stopped or self._in_a_row >= STOP_AFTER
                if sum(self.outcomes.values()) % every == 0:
                    print(self.summary(), flush=True)

        with ThreadPoolExecutor(workers) as pool:
            for _ in pool.map(one, files):
                pass

    def summary(self) -> str:
        counts = ", ".join(f"{name} {n:,}" for name, n in self.outcomes.most_common())
        return f"{sum(self.outcomes.values()):,} files: {counts or 'none'}; {self.bytes / 1e6:,.1f} MB stored"

    def fill(self, blob: str, size: str) -> tuple[str, int]:
        """What happened to one file, and the bytes stored."""
        rest = f"blobs/{blob}/content" if size == cache_index.ORIGINAL else f"blobs/{blob}/derivatives/{size}/content"
        request = paths.parse(self.museum, rest)
        if not isinstance(request, paths.BlobRequest) or self.museum.watermark_of(request.derivative):
            return "not served by QA", 0
        decision = servability.decide(self.museum, request, self.store)
        if decision.record is None or not decision.servable or decision.record.placeholder is not None:
            return "not servable in QA", 0
        if cache_index.lookup(self.store, self.museum.key, blob, request.derivative) is not None:
            return CACHED, 0
        self.pace.wait()
        try:
            answer = self.http.get(f"{self.source}/{self.museum.key}/imageserver/{rest}")
        except httpx.HTTPError:
            return "no answer", 0
        location = answer.headers.get("location", "")
        stored = re.fullmatch(rf"/{self.museum.key}/objects/([0-9a-f]{{64}})", urlsplit(location).path)
        if answer.status_code != 302 or stored is None or not location.startswith("https://"):
            return "not a stored file", 0
        return self._copy(location, stored[1], blob, request.derivative, decision.record.kind)

    def _copy(self, url: str, sha256: str, blob: str, derivative: str | None, kind: str) -> tuple[str, int]:
        with tempfile.NamedTemporaryFile(prefix="fill-") as file:
            digest, size = hashlib.sha256(), 0
            try:
                with self.http.stream("GET", url) as answer:  # the signed URL is never printed
                    if answer.status_code != 200:
                        return "download failed", 0
                    content_type = answer.headers.get("content-type", "").split(";")[0].strip().lower()
                    if content_type not in ALLOWED_TYPES[kind]:
                        return "wrong content type", 0
                    for chunk in answer.iter_bytes():
                        size += len(chunk)
                        if size > MAX_BYTES:
                            return "too large", 0
                        digest.update(chunk)
                        file.write(chunk)
            except httpx.HTTPError:
                return "download failed", 0
            if digest.hexdigest() != sha256:
                return "wrong bytes", 0
            file.flush()
            key = f"objects/{sha256}"
            if not self._has(key):
                self.s3.upload_file(file.name, self.bucket, key, ExtraArgs={"ContentType": content_type})
        # Indexed last, so that nothing is ever indexed that isn't stored.
        cache_index.record(self.store, self.museum.key, blob, derivative, cache_index.Entry(
            sha256, content_type, size, datetime.now(UTC).strftime(cache_index.STAMP)))
        return STORED, size

    def _has(self, key: str) -> bool:
        try:
            self.s3.head_object(Bucket=self.bucket, Key=key)
        except ClientError as error:
            if error.response.get("Error", {}).get("Code") not in ("404", "NoSuchKey", "NotFound"):
                raise
            return False
        return True


def read_list(text: str) -> list[tuple[str, str]]:
    """served_list.py's list: (Blob CSID, size), in its order."""
    lines = text.splitlines()
    if not lines or lines[0].split("\t")[:2] != ["blob_csid", "size"]:
        raise SystemExit("Not a list made by served_list.py.")
    return [(row[0], row[1]) for row in (line.split("\t") for line in lines[1:] if line.strip())]


def check(settings: Settings, tenant: str, source: str) -> None:
    """Refuses any environment but QA, or a source that isn't another Serena's https address."""
    if settings.table_prefix != QA_PREFIX or not settings.buckets.get(tenant, "").startswith(f"{QA_PREFIX}-{tenant}-"):
        raise SystemExit("This runs only in QA. Nothing was changed.")
    url = urlsplit(source)
    if url.scheme != "https" or not url.hostname or url.path.strip("/") or url.query:
        raise SystemExit("--source must be the other Serena's address: https:// and its host name only.")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--museum", required=True)
    parser.add_argument("--list", required=True, help="the list's key in the museum's bucket")
    parser.add_argument("--source", required=True, help="the other Serena's address")
    parser.add_argument("--limit", type=int, default=0, help="only the list's first N files")
    parser.add_argument("--per-second", type=float, default=5.0)
    args = parser.parse_args(argv)
    settings = get_settings()
    check(settings, args.museum, args.source)
    if args.per_second <= 0 or args.limit < 0:
        raise SystemExit("--per-second must be more than 0, and --limit 0 or more.")
    configured = museum.load_all(settings.tenants)[args.museum]
    s3 = boto3.client("s3", region_name=settings.aws_region)
    bucket = settings.buckets[args.museum]
    files = read_list(s3.get_object(Bucket=bucket, Key=args.list)["Body"].read().decode())
    files = files[:args.limit] if args.limit else files
    print(f"{len(files):,} files to look at, at most {args.per_second:g} requests a second", flush=True)
    started = time.monotonic()
    with httpx.Client(timeout=60, follow_redirects=False, headers={"User-Agent": AGENT}) as http:
        filler = Filler(configured, Store(dynamodb_client(settings), settings.table_prefix), s3, bucket, http,
                        args.source, Pace(args.per_second))
        filler.run(files)
    rows = "".join(f"{blob}\t{size}\n" for blob, size in sorted(filler.cached))
    s3.put_object(Bucket=bucket, Key=args.list.rsplit("/", 1)[0] + "/cached.tsv",
                  Body=f"blob_csid\tsize\n{rows}".encode())
    print(f"{'STOPPED after repeated failures' if filler.stopped else 'Done'} in "
          f"{(time.monotonic() - started) / 60:.1f} minutes. {filler.summary()}", flush=True)
    return 1 if filler.stopped else 0


if __name__ == "__main__":
    sys.exit(main())
