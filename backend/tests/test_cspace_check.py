"""The cspace error dialog on Past requests (MON-74): a cspace error's details from the log, and Check with
CollectionSpace now. Every CSID, path and host here is synthetic."""
import json
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from conftest import TENANTS, add_blob
from fakecspace.app import USERS, stores
from fakecspace.app import store as fake
from fastapi.testclient import TestClient
from test_admin import Clock, make_app, sign_in
from test_requests_log import served, unserved, write

from serena import requests_log
from serena.requests_log import FileReader, QueryKind, Requests
from serena.store import Store

BLOB = "0f1e2d3c-4b5a-6978-8a9b-0c1d2e3f4a5b"
MEDIA = "1a2b3c4d-5e6f-4a7b-8c9d-0e1f2a3b4c5d"
PATH = f"/pahma/imageserver/blobs/{BLOB}/derivatives/Medium/content"
CHECK = "/admin/v1/museums/pahma/requests/cspace-check"
DETAILS = {"request_id": "Root=1-67a1b2c3-0123456789abcdef01234567", "referrer": "https://portal.example.edu",
           "client": "Safari", "route": "apache", "build": "2026-12-09.1", "cspace_step": "file",
           "cspace_status": 500, "cspace_seconds": 0.412, "cspace_type": "text/html", "cspace_length": 2312,
           "cspace_first_line": "HTTP Status 500 - Internal Server Error", "cspace_print": "7c41e09a",
           "media": MEDIA, "failed_at": "2026-12-07T19:12:57Z"}


@pytest.fixture(autouse=True)
def reset_fake() -> Iterator[None]:
    stores.reset()
    yield
    stores.reset()


@pytest.fixture
def log_file(tmp_path: Path) -> Path:
    return tmp_path / "serena.log"


@pytest.fixture
def app(store: Store, s3: Any, secretsmanager: Any, log_file: Path) -> Any:
    ids = {tenant: f"serena/test/{tenant}/cspace" for tenant in TENANTS}
    login = next(iter(USERS.items()))  # the simulator's made-up account
    for secret_id in ids.values():
        secretsmanager.create_secret(Name=secret_id, SecretString=json.dumps(
            {"username": login[0], "password": login[1]}))
    built = make_app(store, s3, secretsmanager, cspace_secret_ids=ids, cspace_retries=1)
    built.state.admin.sessions.clock = Clock()
    for tenant in TENANTS:  # no waiting between retries in the tests
        built.state.fetcher.clients.get(tenant).sleep = lambda seconds: None
    built.state.requests_log = Requests(FileReader(log_file))
    return built


@pytest.fixture
def client(app: Any) -> TestClient:
    return TestClient(app, base_url="http://testserver")


def test_only_a_cspace_errors_line_has_its_details(client: TestClient, log_file: Path) -> None:
    now = datetime.now(UTC)
    write(log_file, [{**unserved(now - timedelta(minutes=2), "cspace_error"), **DETAILS},
                     {**unserved(now - timedelta(minutes=1), "cspace_error"), **DETAILS, "remembered": True},
                     {**served(now - timedelta(seconds=30)), "request_id": "Root=1-x", "referrer": ""},
                     {**unserved(now - timedelta(seconds=20), "not_listed"), "client": "Chrome"}])
    sign_in(client)
    lines = client.get("/admin/v1/museums/pahma/requests").json()["lines"]
    assert ["details" in ln for ln in lines] == [False, False, True, True]  # newest first
    first = lines[3]["details"]
    assert first["cspace_status"] == "500" and first["cspace_first_line"] == DETAILS["cspace_first_line"]
    assert first["referrer"] == "https://portal.example.edu" and first["route"] == "apache"
    assert "remembered" not in first and lines[2]["details"]["remembered"] == "true"


def test_the_task_comes_from_the_log_stream() -> None:
    rows: dict[QueryKind, list[dict[str, str]]] = {kind: [] for kind in QueryKind}
    rows[QueryKind.LINES] = [{"time": "t", "message": "unserved", "reason": "cspace_error", "path": PATH,
                              "cspace_status": "500", "@logStream": "serena/app/0a1b2c3d4e5f"},
                             {"time": "t", "message": "unserved", "reason": "not_listed", "path": PATH,
                              "@logStream": "serena/app/0a1b2c3d4e5f"}]
    now = datetime.now(UTC)
    report = requests_log.build("pahma", "24h", now, now, rows)
    assert report.lines[0].details == {"cspace_status": "500", "task": "0a1b2c3d4e5f"}
    assert report.lines[1].details == {}
    assert "@logStream" in requests_log.query_text(QueryKind.LINES, "pahma")


def test_check_with_collectionspace_now(client: TestClient, store: Any) -> None:
    add_blob(store, "pahma", BLOB, MEDIA)
    fake.add(MEDIA, blob=BLOB)
    fake.fail(f"/media/{MEDIA}/blob/derivatives/Medium/content", 500, times=1)
    assert client.get(CHECK, params={"path": PATH}).status_code == 401
    sign_in(client)
    body = client.get(CHECK, params={"path": PATH}).json()
    assert (body["media_csid"], body["blob_csid"]) == (MEDIA, BLOB)  # from the servable list
    assert body["media"]["status"] == 200 and body["media"]["state"] == "exists"
    assert body["blob"] == {"status": 200}
    statuses = {s["size"]: s["status"] for s in body["sizes"]}
    assert statuses == {"Thumbnail": 200, "Small": 200, "Medium": 500, "FullHD": 200, "OriginalJpeg": 200,
                        "original": 200}
    assert (body["verdict"], body["failing"]) == ("some_fail", ["Medium"])
    again = client.get(CHECK, params={"path": PATH})
    assert again.status_code == 429 and "Try again in 10 seconds" in again.json()["detail"]


def test_a_staff_requests_path_is_checked_too(client: TestClient, store: Any) -> None:
    """MON-129: a cspace error on a staff request opens the same check."""
    add_blob(store, "pahma", BLOB, MEDIA)
    fake.add(MEDIA, blob=BLOB)
    sign_in(client)
    body = client.get(CHECK, params={"path": PATH.replace("imageserver", "staffimages")}).json()
    assert (body["media_csid"], body["blob_csid"]) == (MEDIA, BLOB)


def test_a_path_serena_cant_check(client: TestClient, store: Any) -> None:
    sign_in(client)
    for path in ("/bampfa/imageserver/blobs/x/content", "/pahma/imageserver/blobs/not-a-csid/content", PATH):
        assert client.get(CHECK, params={"path": path}).status_code == 422  # the last: not in the servable list


def test_a_museum_without_a_collectionspace_account(app: Any, client: TestClient, store: Any) -> None:
    add_blob(store, "pahma", BLOB, MEDIA)
    app.state.admin_recalls.cspace = None
    sign_in(client)
    answer = client.get(CHECK, params={"path": PATH})
    assert answer.status_code == 503 and "isn't configured" in answer.json()["detail"]


def test_collectionspace_unreachable(client: TestClient, store: Any) -> None:
    add_blob(store, "pahma", BLOB, MEDIA)
    fake.add(MEDIA, blob=BLOB)
    fake.fail(f"/media/{MEDIA}", 503, times=10)
    sign_in(client)
    answer = client.get(CHECK, params={"path": PATH})
    assert answer.status_code == 503 and "can't be reached" in answer.json()["detail"]
