"""Signed links for museum staff (design: Internal images for signed-in staff, The signature, version 2).

A portal that has checked a staff member's sign-in redirects to …/<tenant>/staffimages/blobs/… with exp, uid, kid and
sig. sig is HMAC-SHA256 over "v2\\nstaff\\n<tenant>\\n<path from blobs/ on>\\n<exp>\\n<uid>", in base64url without
padding, so it covers the size asked for. uid is a code for the person, never a name, an email address or an account
number.

The keys are apart from version 1's (signed_links.py, for restricted files): one Secrets Manager secret per museum and
portal, in the same form, so one portal's key can be rotated or withdrawn without touching another's. A museum with no
staff key serves nothing here. Keys, signatures and the person's code are never logged."""
from __future__ import annotations

import hashlib
import hmac
import logging
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field

from . import signed_links
from .secret_cache import SecretCache
from .signed_links import CLOCK_SKEW_SECONDS, PARAMETERS, SigningKeysUnavailable
from .unserved import Reason

log = logging.getLogger("serena.staff_links")

MAX_AHEAD_SECONDS = 5 * 60
# As version 1's, but for the uid: 43 characters of base64url, an HMAC-SHA256.
_FORMATS = {**signed_links.FORMATS, "uid": re.compile(r"[A-Za-z0-9_-]{43}")}


@dataclass(frozen=True)
class StaffVerdict:
    reason: Reason | None  # None: a valid staff link
    kid: str | None = None  # the key that signed a valid link; not secret
    portal: str | None = None  # and the portal that key belongs to
    # The person's code, for the viewing record only: left out of repr, so it can't reach a log
    person: str | None = field(default=None, repr=False)


def signed_string(tenant: str, path: str, exp: str, uid: str) -> bytes:
    return "\n".join(("v2", "staff", tenant, path, exp, uid)).encode()


def signature(key: str, tenant: str, path: str, exp: str, uid: str) -> str:
    """`path` is the request's path from blobs/ on: blobs/<blob CSID>/derivatives/<derivative>/content, say."""
    return signed_links.encoded(hmac.new(key.encode(), signed_string(tenant, path, exp, uid), hashlib.sha256))


def _no_key_yet(error: SigningKeysUnavailable) -> bool:
    """Whether the secret is there without a value, as a deploy makes it: ./serena aws staff-key sets the first one. A
    missing secret has the same code, but only an empty one's message names the staging label it has no value for."""
    answer = getattr(error.__cause__, "response", {}).get("Error", {})
    return answer.get("Code") == "ResourceNotFoundException" and "staging label" in answer.get("Message", "")


class StaffKeys:
    def __init__(self, secrets: SecretCache, secret_ids: Mapping[str, Mapping[str, str]]):
        self.secrets = secrets
        self.secret_ids = secret_ids  # museum -> portal -> the secret's ID

    def keys(self, tenant: str) -> tuple[dict[str, tuple[str, str]], bool]:
        """The museum's usable staff keys, key ID -> (portal, key), empty if it has none; and whether a portal's secret
        couldn't be read, which doesn't stop another portal's links. A key ID that two portals use is left out, since
        it wouldn't say who signed."""
        found: dict[str, tuple[str, str]] = {}
        shared: set[str] = set()
        unread = False
        for portal, secret_id in sorted(self.secret_ids.get(tenant, {}).items()):
            try:
                keys = signed_links.read_keys(self.secrets, secret_id, {"museum": tenant, "portal": portal})
            except SigningKeysUnavailable as error:  # already logged
                unread = unread or not _no_key_yet(error)
                continue
            for kid, key in keys.items():
                if kid in found:
                    shared.add(kid)
                found[kid] = (portal, key)
        for kid in shared:
            log.warning("two portals' staff keys have the same key ID: neither is used",
                        extra={"museum": tenant, "kid": kid})
            del found[kid]
        return found, unread


def verify(keys: StaffKeys, tenant: str, path: str, query: Mapping[str, Sequence[str]], now: int) -> StaffVerdict:
    """Whether the link vouches for a staff member asking for this path. `query` maps each parameter to all its values.
    The answers are version 1's (signed_links.verify): no parameters at all is `restricted`.
    Raises SigningKeysUnavailable if the key may be in a secret that can't be read."""
    values = {name: query.get(name, []) for name in PARAMETERS}
    if not any(values.values()):
        return StaffVerdict(Reason.RESTRICTED)
    usable, unread = keys.keys(tenant)
    if not usable:
        if unread:
            raise SigningKeysUnavailable(tenant)
        # Not a warning: a museum without staff images has no staff key, and anyone can send these parameters.
        return StaffVerdict(Reason.SIGNING_NOT_SET_UP)
    if any(len(found) != 1 or not _FORMATS[name].fullmatch(found[0]) for name, found in values.items()):
        return StaffVerdict(Reason.SIGNATURE_INVALID)
    exp, uid, kid, sig = (values[name][0] for name in PARAMETERS)
    if kid not in usable:
        if unread:
            raise SigningKeysUnavailable(tenant)
        return StaffVerdict(Reason.SIGNATURE_INVALID)
    portal, key = usable[kid]
    if not hmac.compare_digest(signature(key, tenant, path, exp, uid).encode(), sig.encode()):
        return StaffVerdict(Reason.SIGNATURE_INVALID)
    expires = int(exp)
    if now > expires + CLOCK_SKEW_SECONDS or expires > now + MAX_AHEAD_SECONDS + CLOCK_SKEW_SECONDS:
        return StaffVerdict(Reason.SIGNATURE_EXPIRED)
    return StaffVerdict(None, kid, portal, uid)
