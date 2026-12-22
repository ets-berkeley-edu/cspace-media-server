"""Recalling Media records by identification number (MON-118). Every number, CSID and file is synthetic."""
# ruff: noqa: F811 (the fixtures imported from test_recalls)
import json
import logging
import threading
import time
from datetime import UTC, datetime
from typing import Any
from urllib.parse import parse_qs, urlsplit
from xml.sax.saxutils import escape

import httpx
import pytest
from conftest import add_blob
from csids import csid
from fakecspace.app import store as fake
from fastapi.testclient import TestClient
from test_admin import CHANGES, sign_in
from test_recalls import (
    BLOB,
    BLOB_2,
    MEDIA,
    MEDIA_2,
    UNKNOWN,
    URL,
    alerts_of,
    app,  # noqa: F401 (fixtures)
    client,  # noqa: F401
    reset_fake,  # noqa: F401
    summary,
)

from serena import recalls
from serena.audit import Audit
from serena.store import Recall, Store

SHARED = [f"2b3c4d5e-6f7a-4b8c-9d0e-1f2a3b4c5d6{n}" for n in range(5)]


def shared_blob(n: int) -> str:
    return f"3c4d5e6f-7a8b-4c9d-8e1f-2a3b4c5d6e7{n}"


@pytest.fixture
def numbers(store: Store) -> None:
    """1-55479 is one record's, 3-23071 four records', and 4-8121, 4-8122 one record's that names two objects."""
    add_blob(store, "pahma", BLOB, MEDIA)
    fake.add(MEDIA, blob=BLOB, identification_number="1-55479")
    add_blob(store, "pahma", BLOB_2, MEDIA_2)
    fake.add(MEDIA_2, blob=BLOB_2, identification_number="4-8121, 4-8122")
    for n in range(4):
        fake.add(SHARED[n], blob=shared_blob(n), identification_number="3-23071").title = f"Title & {n}"
    add_blob(store, "pahma", shared_blob(2), SHARED[2])  # the only one Serena serves


def entries(store: Store, action: str) -> list[Any]:
    return [e for e in Audit(store).since("pahma", datetime(2026, 1, 1, tzinfo=UTC)) if e.action == action]


def confirm(client: TestClient, text: str, numbers: list[tuple[str, list[str], list[str]]] = [],  # noqa: B006
            to_recall: list[str] | None = None, reason: str = "a complaint") -> Any:
    return client.post(URL, headers=CHANGES, json={
        "text": text, "reason": reason, "to_recall": to_recall or [],
        "numbers": [{"number": n, "shown": shown, "chosen": chosen} for n, shown, chosen in numbers]})


# --- reading the list

def test_a_line_is_one_number_unless_it_holds_a_csid_or_a_path() -> None:
    assert recalls.parse("4-8454, 4-9029\n  MH 380/2 \n\n1-5\t1-6\r\n1-5") == [
        "4-8454, 4-9029", "MH 380/2", "1-5", "1-6"]
    assert recalls.parse(f"{MEDIA}, 1-5 {BLOB}") == [MEDIA, "1-5", BLOB]
    path = f"/pahma/imageserver/blobs/{BLOB}/content"
    assert recalls.parse(f"{path} {MEDIA}\nhttps://example.edu{path}") == [path, MEDIA, f"https://example.edu{path}"]


def test_at_most_100_numbers() -> None:
    hundred = "\n".join(f"1-{n}" for n in range(100))
    assert len(recalls.parse(f"{hundred}\n{MEDIA}")) == 101  # CSIDs don't count
    with pytest.raises(ValueError, match="more than 100 identification numbers: give Media CSIDs for the rest"):
        recalls.parse(f"{hundred}\n1-100")


def test_entries_that_are_never_searched_for(client: TestClient, caplog: pytest.LogCaptureFixture) -> None:
    sign_in(client)
    given = ["someone@example.edu", "x" * 101, "1-\x075", '1-"5', "1-\\5"]
    with caplog.at_level(logging.DEBUG, logger="serena"):
        body = summary(client, "\n".join(given))
    assert [n["why"] for n in body["not_found"]] == ["email", "too_long", "control", "unsearchable", "unsearchable"]
    assert fake.searches == []
    assert "someone" not in caplog.text


# --- finding the records

@pytest.mark.usefixtures("numbers")
def test_one_record(client: TestClient) -> None:
    sign_in(client)
    body = summary(client, f"4-8121, 4-8122\n1-55479\n{BLOB}")
    two, one = body["records"]
    assert (two["media_csid"], two["entered"], two["given_number"]) == (MEDIA_2, ["4-8121, 4-8122"], "4-8121, 4-8122")
    assert (one["media_csid"], sorted(one["entered"])) == (MEDIA, sorted(["1-55479", BLOB]))  # named twice: one row
    assert (one["identification_number"], one["number_matches"], one["kind"]) == ("1-55479", 1, "image")
    assert one["served_today"] is True and one["source"] == "serena"
    assert body["shared"] == [] and body["not_found"] == []


@pytest.mark.usefixtures("numbers")
def test_a_shared_number_lists_its_records_to_choose_from(client: TestClient, store: Store) -> None:
    store.put_recall(Recall("pahma", SHARED[1], (shared_blob(1),), "admin2", "2026-12-20T10:00:00+00:00", "x"))
    sign_in(client)
    body = summary(client, f"3-23071\n{SHARED[3]}")
    (shared,) = body["shared"]
    assert (shared["number"], shared["matches"]) == ("3-23071", 4)
    assert shared["records"][0]["media_csid"] == SHARED[2]  # served today first
    by = {r["media_csid"]: r for r in shared["records"]}
    assert by[SHARED[2]]["title"] == "Title & 2" and by[SHARED[2]]["blob_csids"] == [shared_blob(2)]
    assert [m for m in SHARED[:4] if by[m]["recalled"]] == [SHARED[1]]
    assert [m for m in SHARED[:4] if by[m]["in_list"]] == [SHARED[3]]
    (row,) = body["records"]  # given by its CSID: its number, and how many share it, are read
    assert (row["identification_number"], row["number_matches"], row["given_number"]) == ("3-23071", 4, None)


@pytest.mark.usefixtures("numbers")
def test_numbers_that_find_nothing_to_recall(client: TestClient) -> None:
    fake.add(SHARED[4], blob=None, identification_number="9-1")
    for n in range(56):
        fake.add(csid(f"many-{n}"), blob=csid(f"many-blob-{n}"), identification_number="2-12921")
    sign_in(client)
    body = summary(client, "1-99999\n1-55479, 9-9\nmh-csc\n9-1\n2-12921")
    said = {n["csid"]: (n["why"], n["message"]) for n in body["not_found"]}
    none = "Not found: no Media record has this identification number."
    assert said["1-99999"] == ("number_not_found", none)
    assert said["1-55479, 9-9"][1] == (f"{none} It's matched whole: if this line is more than one number, put each on "
                                       "its own line.")
    assert said["mh-csc"][1] == f"{none} Letters must be in the same case as in CollectionSpace."
    assert said["9-1"] == ("no_file", "Its Media record has no file: nothing to recall.")
    assert said["2-12921"][1].startswith("56 Media records have this identification number: too many to choose from "
                                         "here (at most 50).")
    assert [n["csid"] for n in body["not_found"]] == ["1-99999", "1-55479, 9-9", "mh-csc", "9-1", "2-12921"]


def listing(total: int, *items: dict[str, str]) -> str:
    rows = "".join("<list-item>" + "".join(f"<{k}>{escape(v)}</{k}>" for k, v in i.items()) + "</list-item>"
                   for i in items)
    return f'<ns2:abstract-common-list xmlns:ns2="x"><totalItems>{total}</totalItems>{rows}</ns2:abstract-common-list>'


def answer_with(app: Any, handler: Any) -> list[str]:
    """PAHMA's CollectionSpace answers with `handler`, for what the simulator doesn't list (a workflow state, say)."""
    asked: list[str] = []

    def answer(request: httpx.Request) -> httpx.Response:
        asked.append(str(request.url))
        return handler(request)  # type: ignore[no-any-return]

    app.state.fetcher.clients.get("pahma").http = httpx.Client(transport=httpx.MockTransport(answer))
    return asked


def test_the_search_and_soft_deleted_records(app: Any, client: TestClient, store: Store) -> None:
    """A soft-deleted record is listed only while Serena's ETL list has it; the most recently changed come first."""
    add_blob(store, "pahma", shared_blob(1), SHARED[1])
    items = [{"csid": SHARED[n], "blobCsid": shared_blob(n), "title": f"T{n}",
              "updatedAt": f"2026-12-0{n + 1}T00:00:00Z", "workflowState": "deleted" if n < 2 else "project"}
             for n in range(4)]
    asked = answer_with(app, lambda request: httpx.Response(200, text=listing(4, *items)))
    sign_in(client)
    (shared,) = summary(client, "O'Neil 3&4")["shared"]
    # Served first, then the newest.
    assert [r["media_csid"] for r in shared["records"]] == [SHARED[1], SHARED[3], SHARED[2]]
    assert shared["matches"] == 2  # the live ones
    query = parse_qs(urlsplit(asked[0]).query)
    assert query == {"as": ['media_common:identificationNumber="O\'Neil 3&4"'], "pgSz": ["51"]}


def test_more_than_50_counts_the_live_ones(app: Any, client: TestClient) -> None:
    """With more than 50 in all, the live ones are asked for alone."""
    dead = [{"csid": csid(f"dead-{n}"), "workflowState": "deleted"} for n in range(51)]
    live = [{"csid": SHARED[n], "blobCsid": shared_blob(n), "workflowState": "project"} for n in range(2)]

    def answer(request: httpx.Request) -> httpx.Response:
        alone = "wf_deleted=false" in str(request.url)
        return httpx.Response(200, text=listing(2, *live) if alone else listing(60, *dead))

    answer_with(app, answer)
    sign_in(client)
    (shared,) = summary(client, "2-1")["shared"]
    assert len(shared["records"]) == 2


@pytest.mark.parametrize(("status", "why"), [(401, "number_no_access"), (403, "number_no_access"),
                                             (400, "number_failed"), (500, "number_failed")])
def test_an_answer_that_isnt_a_list(app: Any, client: TestClient, status: int, why: str,
                                    caplog: pytest.LogCaptureFixture) -> None:
    answer_with(app, lambda request: httpx.Response(status))
    sign_in(client)
    assert [n["why"] for n in summary(client, "1-secretnumber")["not_found"]] == [why]
    assert "secretnumber" not in caplog.text


@pytest.mark.usefixtures("numbers")
def test_when_collectionspace_cant_be_reached(app: Any, client: TestClient, caplog: pytest.LogCaptureFixture
                                              ) -> None:
    """Every number says so, after asking about only the first; the CSIDs Serena knows still work; no number is
    logged."""
    asked = answer_with(app, lambda request: httpx.Response(503))
    sign_in(client)
    body = summary(client, f"1-first\n1-second\n1-third\n{BLOB}")
    assert [n["why"] for n in body["not_found"]] == ["number_unreachable"] * 3
    assert [r["media_csid"] for r in body["records"]] == [MEDIA] and body["records"][0]["number_read"] is False
    assert sum("1-first" in url for url in asked) == 2 and not any("1-second" in url for url in asked)  # one retry
    assert "1-first" not in caplog.text


def test_an_outage_part_way_stops_the_asking(app: Any, client: TestClient) -> None:
    asked = answer_with(app, lambda request: httpx.Response(200, text=listing(0)) if "1-0%22" in str(request.url)
                        else httpx.Response(503))
    sign_in(client)
    body = summary(client, "\n".join(f"1-{n}" for n in range(30)))
    assert [n["why"] for n in body["not_found"]] == ["number_not_found"] + ["number_unanswered"] * 29
    assert len(asked) <= 1 + 2 * (recalls.MAX_FAILURES + 1)


# --- confirming

@pytest.mark.usefixtures("numbers")
def test_recalls_those_chosen(client: TestClient, store: Store) -> None:
    sign_in(client)
    done = confirm(client, f"3-23071\n1-55479\n{MEDIA_2}\n1-99999\nsomeone@example.edu\n"
                           f"/cinefiles/imageserver/blobs/{UNKNOWN}/content/linked_pdf:someone@example.edu",
                   [("3-23071", SHARED[:4], SHARED[1:3]), ("1-55479", [MEDIA], [MEDIA])],
                   [MEDIA, MEDIA_2, *SHARED[1:3]])
    assert done.status_code == 200, done.text
    assert set(done.json()["recalled"]) == {MEDIA, MEDIA_2, SHARED[1], SHARED[2]}
    assert done.json()["recalled_meanwhile"] == []
    assert store.recall("pahma", SHARED[0]) is None and store.recall("pahma", SHARED[3]) is None
    kept = store.recall("pahma", SHARED[1])
    assert kept is not None and (kept.identification_number, kept.blob_csids) == ("3-23071", (shared_blob(1),))
    details = {e.target: e.details for e in entries(store, "recall")}
    assert details[SHARED[1]] == {"blob_csids": [shared_blob(1)], "reason": "a complaint",
                                  "found_in": "collectionspace", "identification_number": "3-23071",
                                  "given_as": "identification number",
                                  "records_with_number": 4, "chosen": 2}
    assert "given_as" not in details[MEDIA_2] and details[MEDIA_2]["identification_number"] == "4-8121, 4-8122"
    (rest,) = entries(store, "recall_not_recalled")
    assert (rest.admin, rest.target) == ("admin", "3 entries")
    assert rest.details == {"entries": ["1-99999: not found",
                                        "An entry that looks like an email address: not searched, and not kept in "
                                        "this log",
                                        f"/cinefiles/imageserver/blobs/{UNKNOWN}/…: another museum's path"],
                            "with_the_recall_of": "4 Media records", "reason": "a complaint"}
    assert "someone" not in json.dumps([e.details for e in entries(store, "recall_not_recalled")])


@pytest.mark.usefixtures("numbers")
def test_no_entry_for_the_rest_when_there_is_none_or_nothing_is_recalled(client: TestClient,
                                                                         store: Store) -> None:
    sign_in(client)
    assert confirm(client, "1-99999\n3-23071", [("3-23071", SHARED[:4], [])]).json()["recalled"] == []
    assert entries(store, "recall_not_recalled") == [] and alerts_of(store, "recall") == []
    assert confirm(client, "1-55479", [("1-55479", [MEDIA], [MEDIA])]).json()["recalled"] == [MEDIA]
    assert entries(store, "recall_not_recalled") == []
    # Recalled when the preview was made: in the audit log's entry, not among those recalled meanwhile.
    more = confirm(client, f"1-55479\n{MEDIA_2}", [("1-55479", [MEDIA], [])], [MEDIA_2]).json()
    assert more["recalled"] == [MEDIA_2] and more["recalled_meanwhile"] == []
    (rest,) = entries(store, "recall_not_recalled")
    assert rest.details["entries"] == ["1-55479: already recalled"]


@pytest.mark.usefixtures("numbers")
def test_a_change_in_collectionspace_stops_the_whole_recall(client: TestClient, store: Store) -> None:
    sign_in(client)
    given = [("3-23071", SHARED[:4], SHARED[:1]), ("1-55479", [MEDIA], [MEDIA])]
    fake.media[SHARED[3]].identification_number = "3-23072"
    answer = confirm(client, f"3-23071\n1-55479\n{MEDIA_2}", given)
    assert answer.status_code == 409
    assert answer.json()["detail"] == ("CollectionSpace changed since your preview: 3-23071 now has 3 Media records. "
                                       "Check your choices, then recall again.")
    assert len(answer.json()["summary"]["shared"][0]["records"]) == 3
    assert store.recalls("pahma") == [] and entries(store, "recall") == []
    # Another record in its place: as many as before, but not the same.
    fake.add(SHARED[4], blob=shared_blob(4), identification_number="3-23071")
    detail = confirm(client, "3-23071", given[:1]).json()["detail"]
    assert "3-23071 now has other Media records." in detail
    # A number the preview didn't find that is found now, and one that's gone.
    assert "1-55479 now has 1 Media record." in confirm(client, "1-55479").json()["detail"]
    fake.media[MEDIA].identification_number = "x"
    assert "1-55479 now has 0 Media records." in confirm(client, "1-55479", given[1:]).json()["detail"]
    assert store.recalls("pahma") == []


@pytest.mark.usefixtures("numbers")
def test_a_request_out_of_step_with_the_preview_is_refused(client: TestClient, store: Store) -> None:
    sign_in(client)
    for text, given in [("3-23071", [("3-23071", SHARED[:4], [MEDIA])]),  # chosen, but never shown
                        ("1-55479", [("3-23071", SHARED[:4], SHARED[:1])]),  # a number that isn't in the list
                        ("3-23071", [("3-23071", SHARED[:4], []), ("3-23071", SHARED[:4], SHARED[:1])])]:
        answer = confirm(client, text, given)
        assert answer.status_code == 422 and "Nothing was recalled" in answer.json()["detail"]
    assert store.recalls("pahma") == []


@pytest.mark.usefixtures("numbers")
def test_when_collectionspace_goes_away_after_the_preview(app: Any, client: TestClient, store: Store) -> None:
    """The records the preview found are recalled by their CSIDs, and the audit log says the number wasn't checked."""
    sign_in(client)
    answer_with(app, lambda request: httpx.Response(503))
    done = confirm(client, "3-23071\n1-55479", [("3-23071", SHARED[:4], [SHARED[2], SHARED[0]]),
                                               ("1-55479", [MEDIA], [MEDIA])]).json()
    assert set(done["recalled"]) == {SHARED[2], MEDIA}  # those Serena's ETL list has: what it could serve
    details = {e.target: e.details for e in entries(store, "recall")}
    assert details[SHARED[2]]["not_checked_again"] is True
    assert details[SHARED[2]]["identification_number"] == "3-23071"
    (rest,) = entries(store, "recall_not_recalled")
    assert rest.details["entries"] == [f"{SHARED[0]}: CollectionSpace unreachable"]


@pytest.mark.usefixtures("numbers")
def test_records_recalled_meanwhile_are_named(client: TestClient, store: Store) -> None:
    sign_in(client)
    for media, blob in ((SHARED[2], shared_blob(2)), (MEDIA_2, BLOB_2)):
        store.put_recall(Recall("pahma", media, (blob,), "admin2", "2026-12-20T10:00:00+00:00", "x"))
    done = confirm(client, f"3-23071\n{MEDIA_2}", [("3-23071", SHARED[:4], SHARED[1:3])],
                   [MEDIA_2, *SHARED[1:3]]).json()
    assert done["recalled"] == [SHARED[1]]
    assert sorted(done["recalled_meanwhile"], key=str) == sorted(
        [{"media_csid": SHARED[2], "by": "admin2"}, {"media_csid": MEDIA_2, "by": "admin2"}], key=str)
    (rest,) = entries(store, "recall_not_recalled")
    assert sorted(rest.details["entries"]) == sorted(f"{m}: recalled meanwhile by another admin"
                                                     for m in (SHARED[2], MEDIA_2))


@pytest.mark.usefixtures("numbers")
def test_the_alert_names_the_number(client: TestClient, store: Store) -> None:
    sign_in(client)
    confirm(client, "1-55479", [("1-55479", [MEDIA], [MEDIA])])
    (alert,) = alerts_of(store, "recall")
    assert f"recalled Media record 1-55479 ({recalls.short(MEDIA)}) for PAHMA" in alert["message"]["S"]


def test_the_recall_form_leaves_calls_for_visitors(app: Any, client: TestClient) -> None:
    """At most 2 of the museum's 4 calls at once (MON-118)."""
    now, most, lock = 0, 0, threading.Lock()

    def answer(request: httpx.Request) -> httpx.Response:
        nonlocal now, most
        with lock:
            now += 1
            most = max(most, now)
        time.sleep(0.02)
        with lock:
            now -= 1
        return httpx.Response(200, text=listing(0))

    answer_with(app, answer)
    sign_in(client)
    assert len(summary(client, "\n".join(f"1-{n}" for n in range(12)))["not_found"]) == 12
    assert most == 2
