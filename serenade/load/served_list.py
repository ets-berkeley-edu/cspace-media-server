"""Makes the list of files a Serena has already served, most requested first, from its log's "served" lines. It's the
allowlist for `./serena aws fill-cache` (cache_fill.py): a file on it is in that Serena's cache (cached files are never
deleted), so asking for it again makes that Serena fetch and store nothing new.

    python3 serenade/load/served_list.py --events events.json --museum pahma --out served.tsv

`events.json` is a JSON list of log messages, as `aws logs filter-log-events --query 'events[].message'` writes it.
The list holds only CSIDs, sizes and counts. Keep both files out of this repository, which is public.

Python's standard library only."""
from __future__ import annotations

import argparse
import json
import re
import sys
from collections import Counter
from collections.abc import Iterable
from pathlib import Path

HEADER = "blob_csid\tsize\trequests"
ORIGINAL = "original"


def served_files(messages: Iterable[str], museum: str) -> Counter[tuple[str, str]]:
    """(Blob CSID, size) -> requests, for the museum's public files served by Blob CSID. A file served on a signed link
    (restricted) is left out, and so are a staff request, whose file may be internal (MON-129), and a request by Media
    CSID, whose Blob the log doesn't name."""
    path = re.compile(rf"/{re.escape(museum)}/imageserver/blobs/([^/]+)/(?:derivatives/([^/]+)/)?content")
    found: Counter[tuple[str, str]] = Counter()
    for message in messages:
        try:
            line = json.loads(message)
        except ValueError:
            continue
        if not isinstance(line, dict) or line.get("message") != "served" or line.get("museum") != museum:
            continue
        if line.get("staff") or line.get("internal"):
            continue
        match = path.fullmatch(str(line.get("path") or ""))
        if match and line.get("signed") is False:
            found[(match[1], match[2] or ORIGINAL)] += 1
    return found


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="List the files a Serena has served, from its log.")
    parser.add_argument("--events", required=True, help="the log messages, a JSON list")
    parser.add_argument("--museum", required=True)
    parser.add_argument("--out", required=True, help="where to write the list (never in the repository)")
    args = parser.parse_args(argv)
    found = served_files(json.loads(Path(args.events).read_text(encoding="utf-8")), args.museum)
    rows = sorted(found.items(), key=lambda item: (-item[1], item[0]))
    Path(args.out).write_text("\n".join([HEADER, *(f"{b}\t{s}\t{n}" for (b, s), n in rows)]) + "\n", encoding="utf-8")
    sizes = ", ".join(f"{size} {n:,}" for size, n in Counter(size for _, size in found).most_common())
    blobs = len({blob for blob, _ in found})
    print(f"{len(rows):,} files of {blobs:,} Blobs, from {sum(found.values()):,} requests: {sizes}")
    return 0 if rows else 1


if __name__ == "__main__":
    sys.exit(main())
