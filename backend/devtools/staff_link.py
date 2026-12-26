"""A staff link, as a museum's portal signs one (design: The signature, version 2), for trying the staff path by hand on
the local stack (testing checklist section 106). Local only: it reads the key the seed step made in the local stand-in
for Secrets Manager, and refuses without one. The person's code is synthetic.

    ./serena staff-link /pahma/staffimages/blobs/<blob CSID>/derivatives/Medium/content
"""
from __future__ import annotations

import argparse
import hashlib
import hmac
import re
import sys
import time
from typing import Any
from urllib.parse import urlencode

from serena.config import Settings, get_settings
from serena.secret_cache import SecretCache, secretsmanager_client
from serena.signed_links import encoded
from serena.staff_links import signature

_PATH = re.compile(r"/(?P<museum>[a-z]+)/staffimages/(?P<rest>blobs/[^?#]+)")
PERSON = encoded(hmac.new(b"local-only-synthetic", b"synthetic-staff-member", hashlib.sha256))


def link(settings: Settings, secretsmanager: Any, path: str, expires: int) -> str:
    """The path with its staff link's parameters, signed with the current key of the museum's first portal."""
    found = _PATH.fullmatch(path)
    if found is None:
        raise ValueError("the path starts with /<museum>/staffimages/blobs/")
    portals = settings.staff_key_secret_ids.get(found["museum"])
    if not portals:
        raise ValueError(f"{found['museum']} has no staff key here")
    current = SecretCache(secretsmanager, 0).get_json(portals[min(portals)])["current"]
    query = {"exp": str(expires), "uid": PERSON, "kid": current["kid"],
             "sig": signature(current["key"], found["museum"], found["rest"], str(expires), PERSON)}
    return f"{path}?{urlencode(query)}"


def main() -> None:
    parser = argparse.ArgumentParser(description="Print a staff link (the local stack only).")
    parser.add_argument("path")
    parser.add_argument("--public", default="", help="Serena's address, put before the path")
    parser.add_argument("--seconds", type=int, default=60, help="how long the link is good for (may be negative)")
    args = parser.parse_args()
    settings = get_settings()
    if not (settings.secretsmanager_endpoint and settings.dynamodb_endpoint):
        sys.exit("Only on the local stack: there's no local Secrets Manager here.")
    try:
        print(args.public + link(settings, secretsmanager_client(settings), args.path, int(time.time()) + args.seconds))
    except ValueError as error:
        sys.exit(str(error))


if __name__ == "__main__":
    main()
