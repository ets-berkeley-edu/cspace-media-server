import httpx
import pytest

from serena import request_origin
from serena.cspace.client import FIRST_LINE_MAX, describe, first_line

# All made up: example hosts and a sample trace ID.
TRACE = "Root=1-67a1b2c3-0123456789abcdef01234567"


def test_the_request_id_is_the_load_balancers_trace_id() -> None:
    assert request_origin.request_id({"x-amzn-trace-id": TRACE}) == TRACE
    assert request_origin.request_id({}) == ""
    assert request_origin.request_id({"x-amzn-trace-id": "Root=1-<script>"}) == ""  # not a trace ID


@pytest.mark.parametrize("referer, expected", [
    ("https://portal.example.edu/search?q=a+name&page=2", "https://portal.example.edu"),  # no path or query string
    ("HTTPS://Portal.Example.EDU/", "https://portal.example.edu"),
    ("http://portal.example.edu:8080/x", "http://portal.example.edu:8080"),
    ("https://portal.example.edu:443/x", "https://portal.example.edu"),
    ("https://someone:secret@portal.example.edu/x", "https://portal.example.edu"),  # no user name or password
    ("https://192.0.2.7/page", request_origin.IP_HOST),  # never an IP address
    ("http://[2001:db8::1]/page", request_origin.IP_HOST),
    ("android-app://com.example.app/", ""),
    ("not a url", ""),
    ("https://bad_host!.example/", ""),
    ("", ""),
])
def test_the_referrer_is_only_its_scheme_and_host(referer: str, expected: str) -> None:
    assert request_origin.referrer({"referer": referer}) == expected


@pytest.mark.parametrize("agent, expected", [
    ("Mozilla/5.0 (Macintosh) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/18.1 Safari/605.1.15", "Safari"),
    ("Mozilla/5.0 (Windows NT 10.0) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36", "Chrome"),
    ("Mozilla/5.0 (Windows NT 10.0) AppleWebKit/537.36 Chrome/131.0 Safari/537.36 Edg/131.0", "Edge"),
    ("Mozilla/5.0 (X11; Linux x86_64; rv:133.0) Gecko/20100101 Firefox/133.0", "Firefox"),
    ("Mozilla/5.0 (compatible; Googlebot/2.1; +http://www.google.com/bot.html)", "Googlebot"),
    ("Mozilla/5.0 AppleWebKit/537.36 (KHTML, like Gecko; compatible; bingbot/2.0) Chrome/116.0 Safari/537.36",
     "Bingbot"),
    ("Mozilla/5.0 (compatible; SomeCrawler/1.0)", "another crawler"),
    ("curl/8.7.1", "a script (curl)"),
    ("python-requests/2.32.3", "a script (Python)"),
    ("Something/1.0", "other"),
    ("", ""),
])
def test_the_client_is_a_family_never_the_whole_user_agent(agent: str, expected: str) -> None:
    assert request_origin.client({"user-agent": agent}) == expected


def test_the_route() -> None:
    assert request_origin.route({"x-forwarded-host": "webapps.example.edu"}) == "apache"
    assert request_origin.route({"x-forwarded-server": "webapps.example.edu"}) == "apache"
    assert request_origin.route({"x-forwarded-for": "192.0.2.7"}) == "direct"  # the load balancer adds this one


def test_the_first_line_of_an_html_error_is_its_title() -> None:
    page = (b"<!doctype html><html><head><title>HTTP Status 500 \xe2\x80\x93 Internal Server Error</title>"
            b"<style>h1 {color: red}</style></head><body><h1>HTTP Status 500</h1><p>stack trace</p></body></html>")
    assert first_line(page, "text/html;charset=utf-8") == "HTTP Status 500 \u2013 Internal Server Error"
    assert first_line(b"<html><body><style>x{}</style><h1>Oops &amp; more</h1></body></html>",
                      "text/html") == "Oops & more"


def test_the_first_line_of_a_text_error_is_scrubbed_and_bounded() -> None:
    assert first_line(b"\n\n  Failed   for someone@example.edu  \nsecond line", "text/plain") == "Failed for [removed]"
    long = first_line(b"x" * 1000, "text/plain")
    assert len(long) == FIRST_LINE_MAX and long.endswith("…")
    assert first_line(b"a\x00b\x1bc", "text/plain") == "abc"  # no control characters in a log line
    assert first_line(b"", "text/plain") == ""


def test_an_error_answer_is_described_not_kept() -> None:
    body = b"<html><head><title>Internal Server Error</title></head><body>details</body></html>"
    answer = describe(httpx.Headers({"content-type": "text/html", "content-length": str(len(body))}), body)
    assert answer.content_type == "text/html" and answer.length == len(body)
    assert answer.first_line == "Internal Server Error"
    assert len(answer.fingerprint) == 8
    assert describe(httpx.Headers({"content-type": "text/html"}), body).fingerprint == answer.fingerprint
    assert describe(httpx.Headers({}), b"").fingerprint == ""  # nothing to fingerprint


def test_each_family_has_a_type() -> None:
    assert [request_origin.client_type(f) for f in ("Chrome", "Googlebot", "another crawler", "a script (Python)",
                                                     "other", "")] == [
        "browser", "crawler", "crawler", "script", "other", "none"]
