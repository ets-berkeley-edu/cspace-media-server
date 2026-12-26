"""Reads the viewing record: which signed-in staff member was sent which internal image (design: The viewing record;
MON-129). ./serena aws viewing-record runs it on AWS, and ./serena viewing-record on the local stack. It needs the AWS
CLI and only Python's standard library, and saves nothing.

A person is a code in the record: the HMAC-SHA256 of their CollectionSpace username, made with a key only the portal
has. The code is worked out here, from what is typed at the prompts, so neither the username nor the key goes to AWS,
into the shell's history or into another program's arguments."""
from __future__ import annotations

import argparse
import base64
import getpass
import hashlib
import hmac
import json
import os
import re
import subprocess
import sys
import time
from typing import Any

CSID = re.compile(r"[A-Za-z0-9-]{1,64}")
CODE = re.compile(r"[A-Za-z0-9_-]{43}")


def code_of(username: str, key: str) -> str:
    """The person's code, as the portal makes it."""
    return base64.urlsafe_b64encode(hmac.new(key.encode(), username.encode(), hashlib.sha256).digest()).decode()[:43]


def aws(args: argparse.Namespace, *command: str, env: dict[str, str] | None = None) -> Any:
    """One AWS CLI call's answer. With `env` (the reader role's credentials), not with the profile."""
    options = ["--region", args.region, "--output", "json"]
    if args.profile and env is None:
        options += ["--profile", args.profile]
    if args.endpoint_url:
        options += ["--endpoint-url", args.endpoint_url]
    done = subprocess.run(["aws", *options, *command], capture_output=True, text=True, check=False,  # noqa: S603, S607
                          env={**{name: value for name, value in os.environ.items() if name != "AWS_PROFILE" or not env},
                               "AWS_PAGER": "", **(env or {})})
    if done.returncode != 0:
        sys.exit(f"{done.stderr.strip()}\nCouldn't read the viewing record. In AWS, only the people named in "
                 "VIEWING_RECORD_READERS may (deploy/README.md, The viewing record).")
    return json.loads(done.stdout)


def reader(args: argparse.Namespace) -> dict[str, str] | None:
    """The reader role's credentials, for this run only."""
    if not args.role_arn:
        return None
    found = aws(args, "sts", "assume-role", "--role-arn", args.role_arn, "--role-session-name", "viewing-record",
                "--duration-seconds", "900")["Credentials"]
    return {"AWS_ACCESS_KEY_ID": found["AccessKeyId"], "AWS_SECRET_ACCESS_KEY": found["SecretAccessKey"],
            "AWS_SESSION_TOKEN": found["SessionToken"]}


def query(args: argparse.Namespace, attribute: str, value: str, now: float) -> list[dict[str, str]]:
    """The records with this value, oldest first, without those whose time is up: DynamoDB can take a few days to delete
    one."""
    index = ["--index-name", "by_person"] if attribute == "person" else []
    answer = aws(args, "dynamodb", "query", "--table-name", args.table, *index,
                 "--key-condition-expression", f"{attribute} = :v",
                 "--expression-attribute-values", json.dumps({":v": {"S": value}}), env=reader(args))
    records = [{name: next(iter(typed.values())) for name, typed in item.items()} for item in answer["Items"]]
    return sorted((r for r in records if int(r["expires_at"]) > now), key=lambda r: r["sk"])


def main() -> None:
    parser = argparse.ArgumentParser(prog="viewing-record", description="Who was sent an internal image, or which ones "
                                     "a person was sent.")
    parser.add_argument("museum")
    what = parser.add_mutually_exclusive_group(required=True)
    what.add_argument("--blob", metavar="CSID", help="who was sent this image, by its Blob CSID")
    what.add_argument("--person", action="store_true", help="what a person was sent; asks for the username and the key")
    what.add_argument("--code", help="what the person with this code was sent")
    parser.add_argument("--people", metavar="FILE", help="with --blob: a file of CollectionSpace usernames, one a line, "
                        "to show names instead of codes; asks for the key")
    for name in ("--table", "--region"):
        parser.add_argument(name, required=True, help=argparse.SUPPRESS)
    for name in ("--role-arn", "--profile", "--endpoint-url"):
        parser.add_argument(name, default="", help=argparse.SUPPRESS)
    args = parser.parse_args()
    if args.people and not args.blob:
        parser.error("--people goes with --blob")
    if args.blob and not CSID.fullmatch(args.blob):
        parser.error("that isn't a Blob CSID")
    names: dict[str, str] = {}
    if args.people:
        with open(args.people, encoding="utf-8") as file:
            usernames = [line.strip() for line in file if line.strip()]
        key = getpass.getpass("The portal's key for people's codes (not shown): ")
        names = {code_of(username, key): username for username in usernames}
    if args.blob:
        attribute, value = "pk", f"{args.museum}#{args.blob}"
    else:
        code = args.code
        if args.person:
            username = getpass.getpass("The CollectionSpace username, as the portal has it (not shown): ")
            code = code_of(username, getpass.getpass("The portal's key for people's codes (not shown): "))
        if not CODE.fullmatch(code):
            parser.error("that isn't a person's code (43 characters)")
        attribute, value = "person", f"{args.museum}#{code}"

    records = query(args, attribute, value, time.time())
    if not records:
        print("No records.")
        return
    print("\t".join(("time (UTC)", "portal", "size", "Blob CSID", "Media CSID", "person")))
    for record in records:
        person = record["person"].split("#", 1)[1]
        print("\t".join((record["at"], record["portal"], record["size"], record["pk"].split("#", 1)[1],
                         record.get("media_csid", "none"), names.get(person, person))))
    print(f"{len(records)} records. Each is an image a page asked for, thumbnails included, not proof it was looked at.",
          file=sys.stderr)


if __name__ == "__main__":
    main()
