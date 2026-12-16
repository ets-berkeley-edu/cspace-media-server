"""The placeholder image from the Media record, Blob or uploaded image chosen on the Settings page, and Serena's
generic picture until one is (decided October 14, 2026, D166 to D173; December 16, 2026, D329 to D333, MON-81). Every
CSID here is synthetic; PAHMA's placeholder Blob CSID is from its configuration."""
import hashlib
import json
from collections.abc import Callable, Iterator
from datetime import UTC, datetime
from typing import Any
from urllib.parse import quote

import pytest
import pyvips
from conftest import TENANTS, add_blob
from fakecspace.app import USERS, stores
from fakecspace.app import store as fake
from fastapi.testclient import TestClient
from test_admin import CHANGES, Clock, make_app, sign_in

from serena import cache_index, placeholder, signing, tables
from serena.audit import Action, Audit
from serena.lookup import explain
from serena.museum import PlaceholderSource, load
from serena.museum_settings import merged
from serena.refreshes import Refreshes
from serena.store import Store

PAHMA = load("pahma")
PLACEHOLDER = "59a733dd-d641-4e1a-8552"
assert PAHMA.placeholder_blob_csid == PLACEHOLDER
RECORD = "3c4d5e6f-7081-4a92-8b3c-4d5e6f708192"
OTHER_BLOB = "4d5e6f70-8192-4aa3-9c4d-5e6f70819203"
URL = "/admin/v1/museums/pahma/settings/placeholder_image"
SIZES: list[str | None] = [None, *PAHMA.derivatives]


@pytest.fixture(autouse=True)
def reset_fake() -> Iterator[None]:
    stores.reset()
    yield
    stores.reset()


@pytest.fixture
def client(store: Store, s3: Any, secretsmanager: Any) -> TestClient:
    """The app with the CollectionSpace simulator as every museum's CollectionSpace."""
    ids = {tenant: f"serena/test/{tenant}/cspace" for tenant in TENANTS}
    login = next(iter(USERS.items()))
    for secret_id in ids.values():
        secretsmanager.create_secret(Name=secret_id, SecretString=json.dumps(
            {"username": login[0], "password": login[1]}))
    app = make_app(store, s3, secretsmanager, cspace_secret_ids=ids, cspace_retries=1)
    app.state.admin.sessions.clock = Clock()
    for tenant in TENANTS:  # no waiting between retries in the tests
        app.state.fetcher.clients.get(tenant).sleep = lambda seconds: None
    return TestClient(app, base_url="http://testserver", follow_redirects=False)


def put(client: TestClient, csid: str, reason: str = "PAHMA's own picture", source: str = "media") -> Any:
    return client.put(URL, headers=CHANGES, json={"source": source, "csid": csid, "reason": reason})


def upload(client: TestClient, content: bytes, name: str = "restricted.png", reason: str = "a clearer picture",
           museum: str = "pahma", headers: dict[str, str] = CHANGES) -> Any:
    return client.put(f"/admin/v1/museums/{museum}/settings/placeholder_image/upload", content=content, headers={
        **headers, "X-File-Name": quote(name), "X-Reason": quote(reason), "Content-Type": "image/svg+xml"})


def current(client: TestClient, museum: str = "pahma") -> Any:
    answer = client.get(f"/admin/v1/museums/{museum}/settings").json()
    return next(s for s in answer["settings"] if s["name"] == "placeholder_image")["value"]


def served(client: TestClient, size: str | None) -> tuple[str, bytes]:
    """What the public gets for the placeholder at one size: its content type and bytes."""
    tail = f"derivatives/{size}/content" if size else "content"
    answer = client.get(f"/pahma/imageserver/blobs/{PLACEHOLDER}/{tail}")
    assert "/objects/" in answer.headers["location"], answer.headers["location"]
    key = answer.headers["location"].split("/pahma/", 1)[1].split("?", 1)[0]
    obj = client.app.state.s3.get_object(Bucket=client.app.state.settings.buckets["pahma"], Key=key)  # type: ignore[attr-defined]
    return obj["ContentType"], obj["Body"].read()


def dimensions(content: bytes) -> tuple[int, int]:
    image = pyvips.Image.new_from_buffer(content, "")
    return image.width, image.height


def picture(width: int = 2400, height: int = 1200, color: tuple[int, ...] = (200, 30, 30), suffix: str = ".png",
            **options: Any) -> bytes:
    image = pyvips.Image.black(width, height, bands=len(color)).linear([1] * len(color), list(color)).cast("uchar")
    made: bytes = image.copy(interpretation="srgb").write_to_buffer(suffix, **options)
    return made


def changes_audited(store: Store, museum: str = "pahma") -> list[Any]:
    return [e for e in Audit(store).since(museum, datetime(2026, 1, 1, tzinfo=UTC))
            if e.action == Action.SETTINGS_CHANGE]


def test_until_a_record_is_named_the_generic_picture(client: TestClient, store: Store) -> None:
    add_blob(store, "pahma", PLACEHOLDER, None)  # listed by the ETL, with no Media CSID
    answer = client.get(f"/pahma/imageserver/blobs/{PLACEHOLDER}/derivatives/Medium/content")
    assert (answer.status_code, answer.headers["location"]) == (302, "/placeholder.svg")
    assert answer.headers["cache-control"] == "no-store"  # a museum's own picture shows as soon as it's named
    sign_in(client)
    dialog = client.get(f"/admin/v1/museums/pahma/blobs/{PLACEHOLDER}/preview?size=Medium")
    assert dialog.status_code == 404 and "no picture is chosen" in dialog.json()["detail"]  # the file dialog
    picture = client.get("/placeholder.svg")
    assert picture.headers["content-type"] == "image/svg+xml" and b"Image restricted" in picture.content
    assert picture.headers["access-control-allow-origin"] == "*"  # D205


def test_naming_the_record(client: TestClient, store: Store) -> None:
    add_blob(store, "pahma", PLACEHOLDER, None)
    sign_in(client)
    assert client.get("/admin/v1/museums/pahma/settings").json()["placeholder"] == {
        "blob_csid": PLACEHOLDER, "upload_max_mb": 20, "upload_max_side": 8000}
    # Checked with CollectionSpace before it's saved (D170): nothing changes for a record that won't do.
    assert "no Media record" in put(client, RECORD).json()["detail"]
    fake.add(RECORD, state="deleted", blob=PLACEHOLDER)
    assert "soft-deleted" in put(client, RECORD).json()["detail"]
    stores.reset()
    fake.add(RECORD, kind="pdf", blob=PLACEHOLDER)
    refused = put(client, RECORD)
    assert refused.status_code == 422 and "original file can't be served" in refused.json()["detail"]
    assert all(cache_index.lookup(store, "pahma", PLACEHOLDER, size) is None for size in SIZES)  # all or none
    assert put(client, "not a csid").status_code == 422
    stores.reset()
    fake.add(RECORD, blob=PLACEHOLDER, identification_number="P-1")
    answer = put(client, RECORD)
    assert answer.status_code == 200, answer.text
    body = answer.json()
    assert "warning" not in body
    # Kept with the setting: the Settings page shows it without asking CollectionSpace.
    fake.fail("/cspace-services/media/", 503, times=10)
    assert current(client)["identification_number"] == "P-1"
    stores.reset()
    fake.add(RECORD, blob=PLACEHOLDER, identification_number="P-1")
    setting = next(s for s in body["settings"] if s["name"] == "placeholder_image")
    assert (setting["value"], setting["default"], setting["changed"]) == (
        {"source": "media", "csid": RECORD, "identification_number": "P-1"}, None, True)
    # Every size fetched and indexed under the placeholder's Blob (D172).
    assert all(cache_index.lookup(store, "pahma", PLACEHOLDER, size) is not None for size in SIZES)
    (entry,) = [e for e in Audit(store).since("pahma", datetime(2026, 1, 1, tzinfo=UTC))
                if e.action == Action.SETTINGS_CHANGE]
    assert (entry.target, entry.details["before"], entry.details["after"]) == (
        "placeholder_image", None, f"Media CSID {RECORD}")
    assert entry.details["identification_number"] == "P-1"
    assert entry.details["fetched"] == ["original", *PAHMA.derivatives]
    # Served now: Media look up says so, every size.
    looked = explain(PAHMA, PLACEHOLDER, store, Refreshes(store), placeholder=PlaceholderSource("media", RECORD))
    (item,) = looked["items"]
    assert item["steps"][-1]["ok"] is True and RECORD in item["steps"][-1]["outcome"]
    assert {s["served"] for s in item["sizes"]} == {True}
    # "Use default" goes back to the generic picture.
    reset = client.post(f"{URL}/reset", headers=CHANGES, json={"reason": "back to the generic picture"})
    assert reset.status_code == 200
    setting = next(s for s in reset.json()["settings"] if s["name"] == "placeholder_image")
    assert setting["value"] is None
    client.app.state.museum_settings.forget("pahma")  # type: ignore[attr-defined]
    answer = client.get(f"/pahma/imageserver/blobs/{PLACEHOLDER}/derivatives/Medium/content", follow_redirects=False)
    assert answer.headers["location"] == "/placeholder.svg"


def test_a_record_with_another_blob_is_saved_with_a_warning(client: TestClient, store: Store) -> None:
    add_blob(store, "pahma", PLACEHOLDER, None)
    sign_in(client)
    fake.add(RECORD, blob=OTHER_BLOB)
    answer = put(client, RECORD)
    assert answer.status_code == 200
    assert f"Blob ({OTHER_BLOB}) isn't the one the ETL lists" in answer.json()["warning"]


def test_when_collectionspace_cant_be_reached(client: TestClient) -> None:
    sign_in(client)
    fake.add(RECORD, blob=PLACEHOLDER)
    fake.fail("/cspace-services/media/", 503, times=10)
    answer = put(client, RECORD)
    assert answer.status_code == 503 and "can't be reached" in answer.json()["detail"]


@pytest.mark.parametrize("museum", ["bampfa"])
def test_a_museum_whose_etl_lists_no_placeholder(client: TestClient, store: Store, museum: str) -> None:
    """Ready for any ETL later (D167): the record is checked and named, with nothing to fetch yet."""
    sign_in(client, museum)
    stores[museum].add(RECORD, blob=OTHER_BLOB)  # the museum's own CollectionSpace
    answer = client.put(f"/admin/v1/museums/{museum}/settings/placeholder_image", headers=CHANGES,
                        json={"source": "media", "csid": RECORD, "reason": "ready for later"})
    assert answer.status_code == 200
    assert answer.json()["placeholder"]["blob_csid"] is None


# --- from a Blob (D330, D333)

@pytest.fixture
def listed(client: TestClient, store: Store) -> TestClient:
    """PAHMA's admin signed in, with the placeholder in the ETL list, as PAHMA's ETL lists it, and files served."""
    client.app.state.signer = signing.LocalSigner()  # type: ignore[attr-defined]
    add_blob(store, "pahma", PLACEHOLDER, None)
    sign_in(client)
    return client


def test_from_the_blob_itself(listed: TestClient, store: Store) -> None:
    """PAHMA's real placeholder: a Blob no Media record holds, with no Small or FullHD, which Serena makes from its
    original."""
    fake.add_blob(PLACEHOLDER, shade=40, files=("content", "Thumbnail", "Medium", "OriginalJpeg"))
    answer = put(listed, PLACEHOLDER, source="blob")
    assert answer.status_code == 200, answer.text
    assert "warning" not in answer.json()  # the Blob the ETL lists
    assert "no Small or FullHD of this image, so Serena made them" in answer.json()["note"]
    assert current(listed) == {"source": "blob", "csid": PLACEHOLDER, "identification_number": None}
    (entry,) = changes_audited(store)
    assert entry.details["after"] == f"Blob CSID {PLACEHOLDER}"
    assert entry.details["fetched"] == ["original", *PAHMA.derivatives]
    assert entry.details["made_from_original"] == ["Small", "FullHD"]
    assert served(listed, "Medium")[0] == "image/png"  # CollectionSpace's own
    assert served(listed, "Small")[0] == served(listed, "FullHD")[0] == "image/jpeg"  # Serena's
    preview = listed.get(f"{URL}/preview")
    assert preview.status_code == 200 and preview.headers["cache-control"] == "no-store"
    looked = listed.get("/admin/v1/museums/pahma/lookup", params={"q": PLACEHOLDER}).json()["items"][0]
    assert f"served from Blob CSID {PLACEHOLDER}, chosen on the Settings page" in looked["steps"][-1]["outcome"]
    assert not any("/media/" in call for call in fake.calls)


def test_a_size_missing_later_is_made_on_request(listed: TestClient, store: Store) -> None:
    fake.add_blob(PLACEHOLDER, files=("content", "Thumbnail", "Medium", "OriginalJpeg"))
    assert put(listed, PLACEHOLDER, source="blob").status_code == 200
    store.client.delete_item(TableName=store.table(tables.CACHE_INDEX),
                             Key={"pk": {"S": cache_index.key("pahma", PLACEHOLDER, "Small")}})
    assert served(listed, "Small")[0] == "image/jpeg"


def test_another_blob_is_saved_with_a_warning(listed: TestClient) -> None:
    fake.add_blob(OTHER_BLOB)
    answer = put(listed, OTHER_BLOB, source="blob")
    assert answer.status_code == 200 and "note" not in answer.json()
    assert answer.json()["warning"].startswith(
        f"This Blob isn't the one the ETL lists for the placeholder image ({PLACEHOLDER})")


@pytest.mark.parametrize(("state", "files", "status", "said"), [
    (None, None, 422, "no Blob with this CSID"),
    ("deleted", None, 422, "This Blob is soft-deleted"),
    ("project", ("Medium",), 422, "original file can't be served (no file)"),
])
def test_a_blob_that_wont_do_changes_nothing(listed: TestClient, store: Store, state: str | None, files: Any,
                                             status: int, said: str) -> None:
    fake.add(RECORD, blob=PLACEHOLDER)
    assert put(listed, RECORD).status_code == 200
    before = {size: cache_index.lookup(store, "pahma", PLACEHOLDER, size) for size in SIZES}
    if state:
        fake.add_blob(OTHER_BLOB, state=state, files=files)
    answer = put(listed, OTHER_BLOB, source="blob")
    assert (answer.status_code, said in answer.json()["detail"]) == (status, True), answer.text
    assert current(listed)["csid"] == RECORD
    assert {size: cache_index.lookup(store, "pahma", PLACEHOLDER, size) for size in SIZES} == before
    assert len(changes_audited(store)) == 1


def test_an_account_that_cant_read_blobs(listed: TestClient) -> None:
    """Whether each museum's account can is CollectionSpace's to say: the admin is told, not "try again"."""
    fake.add_blob(PLACEHOLDER)
    fake.fail("/cspace-services/blobs/", 403, times=1)
    answer = put(listed, PLACEHOLDER, source="blob")
    assert answer.status_code == 422 and "refused to let Serena's account read this Blob" in answer.json()["detail"]
    fake.fail("/cspace-services/blobs/", 503, times=10)
    assert put(listed, PLACEHOLDER, source="blob").status_code == 503


def test_what_isnt_a_choice(listed: TestClient) -> None:
    assert put(listed, "not a csid", source="blob").json()["detail"] == "Give a Blob CSID."
    assert put(listed, RECORD, source="upload").status_code == 422
    assert put(listed, RECORD, reason="").status_code == 422
    assert listed.put(URL, json={"source": "media", "csid": RECORD, "reason": "x"}).status_code == 403  # no header


# --- an uploaded image (D331, D332)

def test_an_uploaded_image(listed: TestClient, store: Store) -> None:
    content = picture()
    answer = upload(listed, content, name="C:/pictures/Image <restricted>.png")
    assert answer.status_code == 200, answer.text
    assert "warning" not in answer.json() and "note" not in answer.json()
    value = current(listed)
    assert value["source"] == "upload" and value["file_name"] == "Image restricted.png"
    assert (value["content_type"], value["bytes"], value["width"], value["height"]) == (
        "image/png", len(content), 2400, 1200)
    assert value["sha256"] == hashlib.sha256(content).hexdigest() and "kept_sha256" not in value
    # Every size, no larger than CollectionSpace makes them.
    assert {size: dimensions(served(listed, size)[1]) for size in SIZES} == {
        None: (2400, 1200), "Thumbnail": (100, 50), "Small": (560, 280), "Medium": (1000, 500), "FullHD": (1920, 960),
        "OriginalJpeg": (2400, 1200)}
    assert [served(listed, size)[0] for size in (None, "Medium")] == ["image/png", "image/jpeg"]
    (entry,) = changes_audited(store)
    assert {k: entry.details[k] for k in ("after", "file_name", "content_type", "bytes", "sha256")} == {
        "after": "uploaded image Image restricted.png", "file_name": "Image restricted.png",
        "content_type": "image/png", "bytes": len(content), "sha256": hashlib.sha256(content).hexdigest()}
    assert "made_from_original" not in entry.details
    assert listed.get(f"{URL}/preview").headers["content-type"] == "image/jpeg"
    looked = listed.get("/admin/v1/museums/pahma/lookup", params={"q": PLACEHOLDER}).json()["items"][0]
    assert "served from the uploaded image Image restricted.png" in looked["steps"][-1]["outcome"]


def test_losing_the_cached_copies_doesnt_lose_an_upload(listed: TestClient, store: Store) -> None:
    """D332: the kept copy is apart from objects/, so it outlives them, and every size is made from it again."""
    assert upload(listed, picture()).status_code == 200
    s3 = listed.app.state.s3  # type: ignore[attr-defined]
    bucket = listed.app.state.settings.buckets["pahma"]  # type: ignore[attr-defined]
    keys = [o["Key"] for o in s3.list_objects_v2(Bucket=bucket)["Contents"]]
    (kept,) = [key for key in keys if key.startswith("placeholder/")]
    for key in keys:
        if key != kept:
            s3.delete_object(Bucket=bucket, Key=key)
    for size in SIZES:
        store.client.delete_item(TableName=store.table(tables.CACHE_INDEX),
                                 Key={"pk": {"S": cache_index.key("pahma", PLACEHOLDER, size)}})
    assert dimensions(served(listed, "Medium")[1]) == (1000, 500)
    assert dimensions(served(listed, None)[1]) == (2400, 1200)


def test_a_photos_metadata_isnt_published(listed: TestClient) -> None:
    """Turned upright, then every trace of where and with what it was taken removed."""
    image = pyvips.Image.black(300, 200, bands=3).copy(interpretation="srgb").copy()
    image.set_type(pyvips.GValue.gstr_type, "exif-ifd0-Make", "SECRETCAMERA")
    image.set_type(pyvips.GValue.gstr_type, "exif-ifd3-GPSLatitude", "37/1 52/1 0/1")
    image.set_type(pyvips.GValue.gint_type, "orientation", 6)
    content: bytes = image.write_to_buffer(".jpg")
    assert b"SECRETCAMERA" in content
    assert upload(listed, content, name="photo.jpg").status_code == 200
    for size in SIZES:
        type_, stored = served(listed, size)
        assert type_ == "image/jpeg" and b"SECRETCAMERA" not in stored and b"Exif" not in stored
    assert dimensions(served(listed, None)[1]) == (200, 300)


def test_a_transparent_picture_is_on_white(listed: TestClient) -> None:
    assert upload(listed, picture(400, 400, (0, 0, 0, 0))).status_code == 200
    medium = pyvips.Image.new_from_buffer(served(listed, "Medium")[1], "")
    assert medium.bands == 3 and medium.avg() > 250


SVG = b'<svg xmlns="http://www.w3.org/2000/svg" width="9" height="9"><script>alert(1)</script></svg>'


@pytest.mark.parametrize(("content", "said"), [
    (SVG, "isn't a JPEG or a PNG"),
    (b"", "isn't a JPEG or a PNG"),
    (b"GIF89a" + b"\0" * 60, "isn't a JPEG or a PNG"),
    (b"\x89PNG\r\n\x1a\n" + SVG, "can't be read"),
    (picture(600, 600, suffix=".jpg")[:900], "can't be read"),
    (picture(placeholder.MAX_SIDE + 1, 10), "8,001 by 10 pixels: at most 8,000"),
])
def test_a_file_that_isnt_one_of_ours_is_refused(listed: TestClient, store: Store, content: bytes, said: str) -> None:
    """Whatever its name says."""
    answer = upload(listed, content, name="picture.png")
    assert answer.status_code == 422 and said in answer.json()["detail"], answer.text
    assert current(listed) is None and not changes_audited(store)
    stored = listed.app.state.s3.list_objects_v2(  # type: ignore[attr-defined]
        Bucket=listed.app.state.settings.buckets["pahma"]).get("Contents", [])  # type: ignore[attr-defined]
    assert not [o for o in stored if o["Key"].startswith(("placeholder/", "objects/"))]


def test_a_file_over_the_limit(listed: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(placeholder, "MB", 1024)  # 20 KB
    answer = upload(listed, b"\xff\xd8\xff" + b"0" * 21 * 1024)
    assert answer.status_code == 413 and answer.json()["detail"] == "This file is over 20 MB."

    def pieces() -> Iterator[bytes]:  # no Content-Length: counted as it arrives
        yield from [b"\xff\xd8\xff" + b"0" * 1024] * 21
    assert upload(listed, pieces()).status_code == 413  # type: ignore[arg-type]


def test_only_the_museums_own_signed_in_admins_upload(client: TestClient) -> None:
    assert upload(client, picture(50, 50)).status_code == 401
    sign_in(client)
    assert upload(client, picture(50, 50), headers={}).status_code == 403  # not from the admin app
    assert upload(client, picture(50, 50), museum="bampfa").status_code == 401
    assert upload(client, picture(50, 50), reason=" ").status_code == 422
    assert client.get(f"{URL}/preview").status_code == 404


# --- one source at a time

def test_switching_between_the_three_and_back(listed: TestClient, store: Store) -> None:
    fake.add(RECORD, blob=OTHER_BLOB, shade=10, identification_number="P-1")
    fake.add_blob(PLACEHOLDER, shade=200)
    seen = []
    steps: list[Callable[[], Any]] = [
        lambda: put(listed, RECORD), lambda: put(listed, PLACEHOLDER, source="blob"),
        lambda: upload(listed, picture()), lambda: put(listed, RECORD)]
    for change in steps:
        assert change().status_code == 200
        seen.append((current(listed)["source"], hashlib.sha256(served(listed, "Medium")[1]).hexdigest()))
    assert [source for source, _ in seen] == ["media", "blob", "upload", "media"]
    assert len({digest for _, digest in seen}) == 3 and seen[0] == seen[3]  # each its own picture
    assert listed.post(f"{URL}/reset", headers=CHANGES, json={"reason": "done"}).status_code == 200
    assert store.settings_overrides("pahma") == {}
    words = [(e.details["before"], e.details["after"]) for e in reversed(changes_audited(store))]
    assert words == [(None, f"Media CSID {RECORD}"), (f"Media CSID {RECORD}", f"Blob CSID {PLACEHOLDER}"),
                     (f"Blob CSID {PLACEHOLDER}", "uploaded image restricted.png"),
                     ("uploaded image restricted.png", f"Media CSID {RECORD}"), (f"Media CSID {RECORD}", None)]
    answer = listed.get(f"/pahma/imageserver/blobs/{PLACEHOLDER}/derivatives/Medium/content")
    assert answer.headers["location"] == "/placeholder.svg"


def test_a_record_named_before_stays(client: TestClient, store: Store) -> None:
    """A museum that named its record before the other sources keeps it, with nothing to redo, and an admin's other
    settings with it."""
    stored = {"placeholder_media_csid": RECORD, "placeholder_identification_number": "P-1",
              "delta_threshold_percent": 7.0}
    store.put_settings_overrides("pahma", stored, 0)
    assert merged(PAHMA.settings, stored).placeholder == PlaceholderSource("media", RECORD)
    sign_in(client)
    assert current(client) == {"source": "media", "csid": RECORD, "identification_number": "P-1"}
    assert upload(client, picture()).status_code == 200
    assert current(client)["source"] == "upload"
    assert store.settings_overrides("pahma")["delta_threshold_percent"] == 7.0


def test_another_admins_change_meanwhile_leaves_the_picture(listed: TestClient, store: Store,
                                                            monkeypatch: pytest.MonkeyPatch) -> None:
    fake.add(RECORD, blob=PLACEHOLDER)
    assert put(listed, RECORD).status_code == 200
    before = served(listed, "Medium")
    monkeypatch.setattr(store, "put_settings_overrides", lambda *a: False)
    assert upload(listed, picture()).status_code == 409
    assert served(listed, "Medium") == before


def test_an_upload_for_a_museum_whose_etl_lists_no_placeholder(client: TestClient) -> None:
    """Ready for later (D167): kept, with no sizes to make yet, and shown on Settings."""
    sign_in(client, "bampfa")
    assert upload(client, picture(300, 300), museum="bampfa").status_code == 200
    preview = client.get("/admin/v1/museums/bampfa/settings/placeholder_image/preview")
    assert preview.status_code == 200 and dimensions(preview.content) == (300, 300)
