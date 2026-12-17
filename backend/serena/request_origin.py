"""Where a file request came from, for its "served" and "unserved" log lines (MON-74; design: The Past requests page,
Lines). Nothing here identifies a visitor: no IP address, no whole User-Agent, no referring page's path or query string
(which can carry search terms), only:

- `request_id`: the load balancer's X-Amzn-Trace-Id, which every request has in AWS, so a line can be matched with the
  app's other lines for the same request; "" without one (local development, tests);
- `referrer`: the Referer header cut down to its scheme and host ("" without one, or when it isn't an http(s) URL);
  a host that is an IP address is replaced by "(an IP address)";
- `client`: a short family from User-Agent ("Chrome", "Googlebot", "a script (curl)"; "other" for one not known,
  "" without one);
- `route`: "apache" for a request a museum's Apache host reverse-proxied to Serena (it adds X-Forwarded-Host and
  X-Forwarded-Server, which the load balancer doesn't), otherwise "direct", which includes a request the webapps load
  balancer redirected (D311): the browser then asks Serena itself."""
from __future__ import annotations

import ipaddress
import re
from collections.abc import Mapping
from urllib.parse import urlsplit

_TRACE_ID = re.compile(r"^[A-Za-z0-9=;:.\-]{1,200}$")
_HOST = re.compile(r"^[a-z0-9]([a-z0-9.-]{0,251}[a-z0-9])?$")
IP_HOST = "(an IP address)"
# Checked in order: crawlers first (they often also say "Chrome" or "Safari"), then scripts, then browsers, Edge and
# Opera before Chrome and Chrome before Safari, since each also names the next.
_CLIENT_PATTERNS = (
    (r"googlebot|google-inspectiontool|googleother", "Googlebot"),
    (r"bingbot", "Bingbot"),
    (r"applebot", "Applebot"),
    (r"bot\b|bot/|crawler|spider|slurp", "another crawler"),
    (r"\bcurl/", "a script (curl)"),
    (r"\bwget/", "a script (Wget)"),
    (r"python-requests|python-httpx|python-urllib|aiohttp", "a script (Python)"),
    (r"\bedg(e|a|ios)?/", "Edge"),
    (r"\bopr/|\bopera\b", "Opera"),
    (r"firefox/|fxios/", "Firefox"),
    (r"chrome/|crios/|chromium/", "Chrome"),
    (r"safari/", "Safari"),
)
_CLIENTS = tuple((re.compile(pattern, re.IGNORECASE), name) for pattern, name in _CLIENT_PATTERNS)


def request_id(headers: Mapping[str, str]) -> str:
    value = headers.get("x-amzn-trace-id", "").strip()
    return value if _TRACE_ID.match(value) else ""


def referrer(headers: Mapping[str, str]) -> str:
    value = headers.get("referer", "").strip()
    if not value:
        return ""
    try:
        parts = urlsplit(value)
        host = (parts.hostname or "").lower()
        port = parts.port
    except ValueError:
        return ""
    if parts.scheme not in ("http", "https") or not host:
        return ""
    try:
        ipaddress.ip_address(host)
    except ValueError:
        pass
    else:
        return IP_HOST
    if not _HOST.match(host):
        return ""
    default = 443 if parts.scheme == "https" else 80
    return f"{parts.scheme}://{host}" + (f":{port}" if port and port != default else "")


def client(headers: Mapping[str, str]) -> str:
    agent = headers.get("user-agent", "")
    if not agent.strip():
        return ""
    for pattern, name in _CLIENTS:
        if pattern.search(agent):
            return name
    return "other"


# The kind of client each family is, for the Past requests page's Requests by client (MON-73). A family not here
# ("other") is "other"; no User-Agent at all ("") is "none".
CLIENT_TYPES = {"Googlebot": "crawler", "Bingbot": "crawler", "Applebot": "crawler", "another crawler": "crawler",
                "a script (curl)": "script", "a script (Wget)": "script", "a script (Python)": "script",
                "Edge": "browser", "Opera": "browser", "Firefox": "browser", "Chrome": "browser", "Safari": "browser"}


def client_type(family: str) -> str:
    """"browser", "crawler", "script", "other" or "none" (no User-Agent) for a `client` family."""
    return CLIENT_TYPES.get(family, "other" if family else "none")


def route(headers: Mapping[str, str]) -> str:
    return "apache" if "x-forwarded-host" in headers or "x-forwarded-server" in headers else "direct"


def origin(headers: Mapping[str, str]) -> dict[str, str]:
    """The referrer, client and route, for a log line's `extra`. The request ID isn't among them: the image paths'
    route sets it for every line logged while answering the request (logs.REQUEST_ID)."""
    return {"referrer": referrer(headers), "client": client(headers), "route": route(headers)}
