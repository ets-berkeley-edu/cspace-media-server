"""Staff links and the staff paths (design: Internal images for signed-in staff; MON-129): the signature, then what a
valid staff link opens, public and internal."""
import json
import sys
import threading
import time
from collections.abc import Iterator
from datetime import timedelta
from pathlib import Path
from typing import Any

import boto3
import pytest
import pyvips
from botocore.exceptions import ClientError
from conftest import TENANTS, add_blob, recall
from fakecspace.app import USERS, stores
from fakecspace.app import app as fake_app
from fastapi.testclient import TestClient
from moto import mock_aws

from serena import cache_index, fetch, museum, signed_links, tables, watermark
from serena.app import create_app
from serena.config import Settings
from serena.cspace.client import ADMIN_CONCURRENCY, STAFF_CONCURRENCY, CSpaceClient
from serena.museum import DERIVATIVES
from serena.signed_links import SigningKeysUnavailable
from serena.staff_links import StaffKeys, StaffVerdict, signature, verify
from serena.store import Store
from serena.unserved import MemoryRecorder, Reason

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from serenade.load.replay_served import requests_for  # type: ignore[import-not-found,unused-ignore]
from serenade.load.served_list import served_files  # type: ignore[import-not-found,unused-ignore]

# All synthetic: the CSIDs, the person's code and the keys are made up for the tests.
BLOB = "0a1b2c3d-1111-2222-3333-444455556666"
OTHER_BLOB = "0a1b2c3d-1111-2222-3333-444455556667"
MEDIA = "1a2b3c4d-5e6f-4a7b-8c9d-0e1f2a3b4c5d"
KEY, OLD_KEY, GLIMMER_KEY, PDF_KEY = (f"test-key-{letter * 36}" for letter in "abcd")
KID, OLD_KID, GLIMMER_KID, PDF_KID = "pahma-webapps-2", "pahma-webapps-1", "pahma-glimmer-1", "cinefiles-pdf-1"
PERSON = "synthetic-person-code_" + "0" * 21
WEBAPPS, GLIMMER = "serena/test/pahma/staff-webapps", "serena/test/pahma/staff-glimmer"
NOW = 1_791_590_000
PATH = f"blobs/{BLOB}/derivatives/Medium/content"
Query = dict[str, list[str]]
_GARDENS = museum.load("botgarden").watermark
assert _GARDENS is not None
WATERMARK = _GARDENS


# --- the signature, without the app

class FakeSecrets:
    """Each secret's value, by ID; an exception is raised instead."""

    def __init__(self, values: dict[str, Any]):
        self.values = values

    def get_json(self, secret_id: str) -> Any:
        value = self.values[secret_id]
        if isinstance(value, Exception):
            raise value
        return value


def entry(kid: str, key: str) -> dict[str, str]:
    return {"kid": kid, "key": key}


def staff_keys(webapps: Any = None, glimmer: Any = None) -> StaffKeys:
    secrets: Any = FakeSecrets({
        WEBAPPS: webapps or {"current": entry(KID, KEY), "previous": entry(OLD_KID, OLD_KEY)},
        GLIMMER: glimmer or {"current": entry(GLIMMER_KID, GLIMMER_KEY), "previous": None}})
    return StaffKeys(secrets, {"pahma": {"webapps": WEBAPPS, "glimmer": GLIMMER}})


def link(exp: int, path: str = PATH, tenant: str = "pahma", kid: str = KID, key: str = KEY, uid: str = PERSON) -> Query:
    return {"exp": [str(exp)], "uid": [uid], "kid": [kid], "sig": [signature(key, tenant, path, str(exp), uid)]}


def check(query: Query, keys: StaffKeys | None = None, path: str = PATH, tenant: str = "pahma") -> StaffVerdict:
    return verify(keys or staff_keys(), tenant, path, query, NOW)


def test_the_designs_test_vector() -> None:
    assert signature("example-key-not-a-secret", "pahma", PATH, "1791590400",
                     "ZXhhbXBsZS1jb2RlLW5vdC1hLXJlYWwtcGVyc29uLTA") == "0frrTSzwlyjSYGu0VgH5LwfMrRTO5_17-Mx9fbqi2pQ"


def test_a_valid_link_names_its_portal() -> None:
    assert check(link(NOW + 60)) == StaffVerdict(None, KID, "webapps", PERSON)
    assert check(link(NOW + 60, kid=OLD_KID, key=OLD_KEY)) == StaffVerdict(None, OLD_KID, "webapps", PERSON)
    assert check(link(NOW + 60, kid=GLIMMER_KID, key=GLIMMER_KEY)) == StaffVerdict(None, GLIMMER_KID, "glimmer", PERSON)


@pytest.mark.parametrize("signed_path", [
    f"blobs/{BLOB}/derivatives/Thumbnail/content",  # another size
    f"blobs/{BLOB}/content",  # the original
    f"blobs/{OTHER_BLOB}/derivatives/Medium/content",
])
def test_the_signature_covers_the_whole_path(signed_path: str) -> None:
    assert check(link(NOW + 60, path=signed_path)).reason == Reason.SIGNATURE_INVALID


def test_another_museums_or_portals_signature() -> None:
    assert check(link(NOW + 60, tenant="bampfa")).reason == Reason.SIGNATURE_INVALID
    assert check(link(NOW + 60, kid=GLIMMER_KID)).reason == Reason.SIGNATURE_INVALID  # webapps' key, Glimmer's key ID


@pytest.mark.parametrize(("exp", "reason"), [
    (NOW - 60, None),  # 60 seconds of clock difference
    (NOW - 61, Reason.SIGNATURE_EXPIRED),
    (NOW + 360, None),  # at most 5 minutes ahead, plus the clock difference
    (NOW + 361, Reason.SIGNATURE_EXPIRED),
])
def test_the_time_window(exp: int, reason: Reason | None) -> None:
    assert check(link(exp)).reason == reason


@pytest.mark.parametrize(("name", "values"), [
    ("uid", ["12345"]),  # version 1's account ID
    ("uid", ["synthetic@example.edu"]),
    ("uid", ["a" * 44]),
    ("uid", [PERSON, PERSON]),
    ("exp", ["-1"]),
    ("exp", []),
    ("kid", ["unknown-key"]),
    ("sig", ["A" * 43]),
    ("sig", []),
])
def test_a_malformed_parameter(name: str, values: list[str]) -> None:
    assert check({**link(NOW + 60), name: values}).reason == Reason.SIGNATURE_INVALID


def test_no_parameters_and_no_keys() -> None:
    assert check({}).reason == Reason.RESTRICTED
    assert check(link(NOW + 60, tenant="bampfa"), tenant="bampfa").reason == Reason.SIGNING_NOT_SET_UP


def test_the_two_versions_never_stand_in_for_each_other() -> None:
    """Even with one key, which the settings don't allow."""
    v1 = {**link(NOW + 60), "sig": [signed_links.signature(KEY, "pahma", BLOB, str(NOW + 60), PERSON)]}
    assert check(v1).reason == Reason.SIGNATURE_INVALID
    secrets: Any = FakeSecrets({"pdf": {"current": entry(KID, KEY)}})
    keys = signed_links.SigningKeys(secrets, {"pahma": "pdf"})
    assert signed_links.verify(keys, "pahma", BLOB, link(NOW + 60), NOW).reason == Reason.SIGNATURE_INVALID


def test_a_key_id_two_portals_use_is_refused(caplog: pytest.LogCaptureFixture) -> None:
    keys = staff_keys(glimmer={"current": entry(KID, GLIMMER_KEY)})
    for key in (KEY, GLIMMER_KEY):
        assert check(link(NOW + 60, key=key), keys).reason == Reason.SIGNATURE_INVALID
    assert "same key ID" in caplog.text
    assert check(link(NOW + 60, kid=OLD_KID, key=OLD_KEY), keys).reason is None


def test_a_secret_that_cant_be_read_stops_only_its_own_portal(caplog: pytest.LogCaptureFixture) -> None:
    keys = staff_keys(glimmer=RuntimeError(f"it said {GLIMMER_KEY}"))
    assert check(link(NOW + 60), keys).reason is None
    with pytest.raises(SigningKeysUnavailable):
        check(link(NOW + 60, kid=GLIMMER_KID, key=GLIMMER_KEY), keys)
    with pytest.raises(SigningKeysUnavailable):
        check(link(NOW + 60), staff_keys(RuntimeError(), RuntimeError()))
    assert GLIMMER_KEY not in caplog.text


@mock_aws
def test_a_secret_with_no_key_yet_is_not_set_up() -> None:
    """A deploy makes the secret empty; ./serena aws staff-key puts the first key in it."""
    boto = boto3.client("secretsmanager", region_name="us-west-2")
    boto.create_secret(Name="empty")
    with pytest.raises(ClientError) as raised:
        boto.get_secret_value(SecretId="empty")
    empty = raised.value
    denied = ClientError({"Error": {"Code": "AccessDeniedException"}}, "GetSecretValue")
    assert check(link(NOW + 60), staff_keys(empty, empty)).reason == Reason.SIGNING_NOT_SET_UP
    assert check(link(NOW + 60), staff_keys(glimmer=empty)).reason is None
    glimmers = link(NOW + 60, kid=GLIMMER_KID, key=GLIMMER_KEY)
    assert check(glimmers, staff_keys(glimmer=empty)).reason == Reason.SIGNATURE_INVALID
    with pytest.raises(SigningKeysUnavailable):
        check(link(NOW + 60), staff_keys(empty, denied))


@pytest.mark.parametrize("ids", [
    {"pahma": {"webapps": "a", "glimmer": "a"}},
    {"pahma": {"webapps": "a"}, "bampfa": {"webapps": "a"}},
    {"cinefiles": {"webapps": "pdf"}},  # version 1's
    {"pahma": {"Web apps": "a"}},
])
def test_the_settings_refuse_a_shared_secret(ids: dict[str, dict[str, str]]) -> None:
    with pytest.raises(ValueError):
        Settings(tenants=TENANTS, signing_key_secret_ids={"cinefiles": "pdf"}, staff_key_secret_ids=ids, _env_file=None)


# --- through the app, with the CollectionSpace simulator

MUSEUMS = ("bampfa", "botgarden", "cinefiles", "pahma")  # with a staff key; ucjeps has none


@pytest.fixture(autouse=True)
def reset_fake() -> Iterator[None]:
    stores.reset()
    yield
    stores.reset()


@pytest.fixture
def recorder() -> MemoryRecorder:
    return MemoryRecorder()


@pytest.fixture
def log_file(tmp_path: Path) -> Path:
    """Every log line as it's finished and scrubbed (SERENA_LOG_FILE)."""
    return tmp_path / "serena.log"


@pytest.fixture
def client(store: Store, s3: Any, secretsmanager: Any, recorder: MemoryRecorder,
           log_file: Path) -> TestClient:
    login = next(iter(USERS.items()))
    cspace = {t: f"serena/test/{t}/cspace" for t in TENANTS}
    staff = {t: {"webapps": f"serena/test/{t}/staff-webapps"} for t in MUSEUMS}
    for secret_id in cspace.values():
        secretsmanager.create_secret(Name=secret_id,
                                     SecretString=json.dumps({"username": login[0], "password": login[1]}))
    for portals in staff.values():
        secretsmanager.create_secret(Name=portals["webapps"],
                                     SecretString=json.dumps({"current": entry(KID, KEY), "previous": None}))
    secretsmanager.create_secret(Name="pdf", SecretString=json.dumps({"current": entry(PDF_KID, PDF_KEY)}))
    settings = Settings(tenants=TENANTS, table_prefix="t", buckets={t: f"b-{t}" for t in TENANTS}, local_cdn=True,
                        dynamodb_endpoint="http://localhost:8000", cspace_secret_ids=cspace, cspace_retries=0,
                        signing_key_secret_ids={"cinefiles": "pdf"}, staff_key_secret_ids=staff,
                        log_file=str(log_file), _env_file=None)
    return TestClient(create_app(settings, store, recorder, s3=s3, secretsmanager=secretsmanager,
                                 cspace_http=lambda tenant: TestClient(fake_app, base_url=TENANTS[tenant])),
                      follow_redirects=False)


def path(size: str | None = "Medium", blob: str = BLOB) -> str:
    return f"blobs/{blob}/derivatives/{size}/content" if size else f"blobs/{blob}/content"


def url(rest: str, tenant: str = "pahma", query: Query | None = None, door: str = "staffimages") -> str:
    query = link(int(time.time()) + 60, rest, tenant) if query is None else query
    return f"/{tenant}/{door}/{rest}?" + "&".join(f"{name}={value}" for name, values in query.items()
                                                 for value in values)


def add(store: Store, tenant: str = "pahma", kind: str = "image", access: str = "public") -> None:
    stores[tenant].add(MEDIA, kind=kind)
    add_blob(store, tenant, BLOB, MEDIA, kind=kind, access=access)


def plain_picture() -> bytes:
    """Plain and dark, so that a white watermark shows."""
    plain = pyvips.Image.black(400, 300, bands=3).linear(1, 60).cast("uchar").copy(interpretation="srgb")
    return bytes(plain.pngsave_buffer())


def is_watermarked(content: bytes) -> bool:
    """Whether a corner of a plain picture was changed: its top left is no longer like its bottom right."""
    image = pyvips.Image.new_from_buffer(content, "")
    quarter = max(image.width, image.height) // 4
    marked = image.crop(0, 0, min(quarter, image.width), min(quarter, image.height))
    plain = image.crop(image.width - 8, image.height - 8, 8, 8)
    return bool(marked.max() - plain.max() > 30)


def refused(client: TestClient, recorder: MemoryRecorder, address: str, tenant: str = "pahma") -> Reason:
    response = client.get(address)
    assert response.status_code == 302 and response.headers["location"] == f"/unavailable/{tenant}.svg"
    if "/staffimages/" in address:
        assert response.headers["cache-control"] == "private, no-store"
        assert response.headers["access-control-allow-origin"] == "*"
    return recorder.recent[-1].reason


def log_lines(log_file: Path, message: str) -> tuple[list[dict[str, Any]], str]:
    text = log_file.read_text()
    lines = [json.loads(line) for line in text.splitlines()]
    return [line for line in lines if line["message"] == message], text


def test_a_public_image_is_fetched_once_for_both_doors(client: TestClient, store: Store,
                                                       log_file: Path) -> None:
    add(store)
    query = link(int(time.time()) + 60, path())
    response = client.get(url(path(), query=query))
    assert response.status_code == 302
    assert response.headers["location"].startswith("/local-cdn/pahma/objects/")
    assert response.headers["cache-control"] == "private, no-store"
    assert response.headers["access-control-allow-origin"] == "*"
    assert client.get(response.headers["location"]).status_code == 200
    public = client.get(f"/pahma/imageserver/{path()}")
    assert public.headers["location"].split("?")[0] == response.headers["location"].split("?")[0]
    assert public.headers["cache-control"].startswith("private, max-age=")
    assert client.head(url(path(), query=query)).status_code == 302

    served, text = log_lines(log_file, "served")
    assert [line.get("staff") for line in served] == [True, None, True]
    assert served[0]["path"] == f"/pahma/staffimages/{path()}"
    assert (served[0]["portal"], served[0]["kid"], served[0]["signed"]) == ("webapps", KID, True)
    assert (served[0]["cache"], served[1]["cache"]) == ("miss", "hit")
    assert not any(secret in text for secret in (PERSON, KEY, query["sig"][0], query["exp"][0]))


def test_originals_and_every_size_at_every_museum(client: TestClient, store: Store, recorder: MemoryRecorder) -> None:
    """BAMPFA's public list is two sizes and no originals; it stays that way for the public, once they're stored too."""
    add(store, "bampfa")
    for size in (*DERIVATIVES, None):
        response = client.get(url(path(size), "bampfa"))
        assert response.headers["location"].startswith("/local-cdn/bampfa/objects/"), size
    assert refused(client, recorder, f"/bampfa/imageserver/{path('FullHD')}", "bampfa") == Reason.DERIVATIVE_NOT_SERVED
    assert refused(client, recorder, f"/bampfa/imageserver/{path(None)}", "bampfa") == Reason.ORIGINAL_NOT_SERVED


def test_nothing_without_a_valid_staff_link(client: TestClient, store: Store, recorder: MemoryRecorder,
                                            log_file: Path) -> None:
    add(store)
    now = int(time.time())
    assert refused(client, recorder, url(path(), query={})) == Reason.RESTRICTED
    assert refused(client, recorder, url(path(), query=link(now + 60, path("Small")))) == Reason.SIGNATURE_INVALID
    assert refused(client, recorder, url(path(), query=link(now - 120))) == Reason.SIGNATURE_EXPIRED
    assert refused(client, recorder, url(path(), query=link(now + 900))) == Reason.SIGNATURE_EXPIRED
    unserved, text = log_lines(log_file, "unserved")
    assert len(unserved) == 4 and all(line["staff"] is True and "portal" not in line for line in unserved)
    assert PERSON not in text


def test_a_museum_with_no_staff_key(client: TestClient, store: Store, recorder: MemoryRecorder) -> None:
    add(store, "ucjeps")
    assert refused(client, recorder, url(path(), "ucjeps"), "ucjeps") == Reason.SIGNING_NOT_SET_UP
    assert client.get(url(path(), "nowhere")).headers["location"] == "/unavailable/default.svg"


@pytest.mark.parametrize("rest", [
    "", "blobs/", f"blobs/{BLOB}", f"media/{MEDIA}/blob/content", f"blobs/{BLOB}/content/linked_pdf:x",
    f"blobs/{BLOB}/content/", f"blobs/{BLOB}/content%0A", f"blobs//{BLOB}/content",
])
def test_other_shapes_are_unknown_even_signed(client: TestClient, store: Store, recorder: MemoryRecorder,
                                              rest: str) -> None:
    add(store)
    assert refused(client, recorder, url(rest)) == Reason.UNKNOWN_PATH


def test_a_bad_csid_and_an_unknown_size(client: TestClient, recorder: MemoryRecorder) -> None:
    assert refused(client, recorder, url("blobs/not-a-csid/content")) == Reason.BAD_CSID
    assert refused(client, recorder, url(path("medium"))) == Reason.DERIVATIVE_NOT_SERVED


def test_the_public_door_never_accepts_a_staff_link(client: TestClient, store: Store, recorder: MemoryRecorder) -> None:
    """Cinefiles' restricted PDFs open with version 1's links only, and version 1's open nothing at the staff door."""
    add(store, "cinefiles", "pdf", "restricted")
    now = int(time.time())
    v2 = link(now + 60, path(None), "cinefiles")
    v1: Query = {"exp": [str(now + 60)], "uid": ["12345"], "kid": [PDF_KID],
                 "sig": [signed_links.signature(PDF_KEY, "cinefiles", BLOB, str(now + 60), "12345")]}
    public = url(path(None), "cinefiles", v1, "imageserver")
    assert client.get(public).headers["location"].startswith("/local-cdn/cinefiles/objects/")
    assert refused(client, recorder, url(path(None), "cinefiles", v2, "imageserver"),
                   "cinefiles") == Reason.SIGNATURE_INVALID
    assert refused(client, recorder, url(path(None), "cinefiles", v1), "cinefiles") == Reason.SIGNATURE_INVALID


def test_staff_get_the_publics_watermarked_copy(client: TestClient, store: Store, s3: Any) -> None:
    """The Garden's staff see its watermark too (D347): one copy, for both doors."""
    add(store, "botgarden")
    stores["botgarden"].add(MEDIA).files["Medium"] = (plain_picture(), "image/png")
    staff = served(client, url(path(), "botgarden"), "/local-cdn/botgarden/objects/")
    public = client.get(url(path(), "botgarden", {}, "imageserver")).headers["location"]
    assert public.split("?")[0] == staff.split("?")[0]
    assert is_watermarked(client.get(staff).content)
    assert len(s3.list_objects_v2(Bucket="b-botgarden")["Contents"]) == 1


def test_a_staff_key_that_cant_be_read_fails_closed(client: TestClient, store: Store, secretsmanager: Any,
                                                    recorder: MemoryRecorder) -> None:
    add(store)
    secretsmanager.delete_secret(SecretId=WEBAPPS, ForceDeleteWithoutRecovery=True)
    assert refused(client, recorder, url(path())) == Reason.INTERNAL_ERROR


# --- internal files

PUBLIC = f"/pahma/imageserver/{path()}"
OTHER_MEDIA = "1a2b3c4d-5e6f-4a7b-8c9d-0e1f2a3b4c5e"
SEARCH, RECORD = "/cspace-services/media", f"/cspace-services/media/{MEDIA}"
FILE = f"{RECORD}/blob/derivatives/Medium/content"


def internal(kind: str = "image", tenant: str = "pahma", shade: int = 128) -> Any:
    """A Media record with a file that the ETL list doesn't have."""
    return stores[tenant].add(MEDIA, kind=kind, blob=BLOB, shade=shade)


def served(client: TestClient, address: str, prefix: str = "/local-cdn/pahma/internal/objects/") -> str:
    response = client.get(address)
    assert response.status_code == 302 and response.headers["location"].startswith(prefix), response.headers["location"]
    assert response.headers["cache-control"] == "private, no-store"
    return str(response.headers["location"])


def calls() -> list[str]:
    """What CollectionSpace was asked since the last time."""
    asked = list(stores["pahma"].calls)
    stores["pahma"].calls.clear()
    return asked


def test_an_internal_image_is_served_to_staff_only(client: TestClient, store: Store, s3: Any,
                                                   recorder: MemoryRecorder, log_file: Path) -> None:
    media = internal()
    assert refused(client, recorder, PUBLIC) == Reason.NOT_LISTED
    assert calls() == []  # the public door never asks
    location = served(client, url(path()))
    assert calls() == [SEARCH, RECORD, FILE]
    expires = int(location.split("Expires=")[1].split("&")[0])
    assert 290 <= expires - time.time() <= 300
    file = client.get(location)
    assert file.status_code == 200 and file.content == media.files["Medium"][0]
    assert file.headers["cache-control"] == "private, no-store"

    served(client, url(path()))  # stored now, and checked less than a day ago
    assert calls() == []
    assert refused(client, recorder, PUBLIC) == Reason.NOT_LISTED
    assert cache_index.lookup(store, "pahma", BLOB, "Medium") is None
    keys = [found["Key"] for found in s3.list_objects_v2(Bucket="b-pahma")["Contents"]]
    assert len(keys) == 1 and keys[0].startswith("internal/objects/")
    entry = cache_index.lookup(store, "pahma", BLOB, "Medium", internal=True)
    known = cache_index.known_blob(store, "pahma", BLOB)
    assert entry is not None and known is not None and (entry.key, known.media_csid) == (keys[0], MEDIA)

    lines, text = log_lines(log_file, "served")
    assert [(line["cache"], line["internal"], line["staff"], line["kind"]) for line in lines] == [
        ("miss", True, True, "image"), ("hit", True, True, "image")]
    assert PERSON not in text


def test_an_internal_url_opens_only_its_own_file(client: TestClient) -> None:
    internal()
    location = served(client, url(path()))
    assert client.get(location.replace("/internal/objects/", "/objects/")).status_code == 403
    assert client.get(location.replace("Expires=", "Expires=1")).status_code == 403


@pytest.mark.parametrize("why", ["restricted", "recalled"])
def test_a_listed_file_that_isnt_public_is_served_as_internal(client: TestClient, store: Store, s3: Any,
                                                              recorder: MemoryRecorder, why: str) -> None:
    """From a copy of its own, even when the same file was stored while it was public."""
    internal()
    add_blob(store, "pahma", BLOB, MEDIA)
    served(client, url(path()), "/local-cdn/pahma/objects/")
    calls()
    if why == "recalled":
        recall(store, "pahma", MEDIA)
    else:
        add_blob(store, "pahma", BLOB, MEDIA, access="restricted")
    served(client, url(path()))
    assert calls() == [RECORD, FILE]  # the list names the record: no search
    assert refused(client, recorder, PUBLIC) == Reason(why)
    assert len(s3.list_objects_v2(Bucket="b-pahma")["Contents"]) == 2


def test_an_internal_file_that_becomes_public_is_fetched_again(client: TestClient, store: Store) -> None:
    internal()
    served(client, url(path()))
    add_blob(store, "pahma", BLOB, MEDIA)
    calls()
    served(client, url(path()), "/local-cdn/pahma/objects/")
    assert FILE in calls()


def later(client: TestClient, **how_long: int) -> None:
    """Moves the clock on for the daily check, and past every remembered failure."""
    fetcher = client.app.state.fetcher  # type: ignore[attr-defined]
    now, clock = fetcher.now(), fetcher.clock()
    fetcher.now = lambda: now + timedelta(**how_long)
    fetcher.clock = lambda: clock + timedelta(**how_long).total_seconds()


def test_a_stored_image_is_checked_once_a_day(client: TestClient) -> None:
    internal()
    served(client, url(path()))
    calls()
    later(client, hours=23)
    served(client, url(path()))
    assert calls() == []
    served(client, url(path("Small")))  # a size Serena doesn't have: checked first, and that renews every size
    assert calls() == [RECORD, FILE.replace("Medium", "Small")]
    later(client, hours=23)
    served(client, url(path()))
    assert calls() == []
    later(client, hours=2)
    served(client, url(path()))
    assert calls() == [RECORD]  # the record only: no search, no fetch
    served(client, url(path()))
    assert calls() == []


def test_a_record_deleted_since_stops_every_size(client: TestClient, s3: Any, recorder: MemoryRecorder) -> None:
    """Within a day, or as soon as any size is checked. The stored copies stay, and serve again if it's restored."""
    media = internal()
    served(client, url(path()))
    media.state = "deleted"
    served(client, url(path()))  # checked less than a day ago
    assert refused(client, recorder, url(path("Small"))) == Reason.MEDIA_DELETED
    assert refused(client, recorder, url(path())) == Reason.MEDIA_DELETED
    assert len(s3.list_objects_v2(Bucket="b-pahma")["Contents"]) == 1
    media.state = "project"
    later(client, minutes=11)
    calls()
    served(client, url(path()))
    assert calls() == [RECORD]


def test_a_replaced_image_isnt_taken_for_one_without_a_record(client: TestClient, recorder: MemoryRecorder) -> None:
    """Its Blob is still in CollectionSpace, as a Blob that never had a Media record is."""
    media = internal()
    served(client, url(path()))
    media.blob = OTHER_BLOB
    stores["pahma"].add_blob(BLOB)
    later(client, hours=25)
    for size in ("Medium", "Small", None):
        assert refused(client, recorder, url(path(size))) == Reason.NO_MEDIA_RECORD
    later(client, hours=25)
    assert refused(client, recorder, url(path())) == Reason.NO_MEDIA_RECORD
    served(client, url(path(blob=OTHER_BLOB)))


BLOB_RECORD = f"/cspace-services/blobs/{BLOB}"


def test_a_file_with_no_media_record_is_fetched_by_blob(client: TestClient, recorder: MemoryRecorder,
                                                        log_file: Path) -> None:
    """As more than half of PAHMA QA's 3D models are."""
    blob = stores["pahma"].add_blob(BLOB)
    blob.files["content"] = (b"<X3D/>", "model/x3d+xml")
    assert refused(client, recorder, PUBLIC) == Reason.NOT_LISTED
    assert calls() == []
    location = served(client, url(path(None)))
    assert calls() == [SEARCH, BLOB_RECORD, f"{BLOB_RECORD}/content"]
    assert client.get(location).content == b"<X3D/>"
    served(client, url(path(None)))
    assert calls() == []
    assert [line["kind"] for line in log_lines(log_file, "served")[0]] == ["3D", "3D"]
    assert refused(client, recorder, PUBLIC) == Reason.NOT_LISTED
    later(client, hours=25)
    served(client, url(path(None)))
    assert calls() == [SEARCH, BLOB_RECORD]
    blob.state = "deleted"
    later(client, hours=25)
    assert refused(client, recorder, url(path(None))) == Reason.MEDIA_DELETED


def test_a_blob_that_gets_a_media_record_later_follows_it(client: TestClient, recorder: MemoryRecorder) -> None:
    stores["pahma"].add_blob(BLOB)
    served(client, url(path()))
    media = internal()
    later(client, hours=25)
    calls()
    served(client, url(path()))
    assert calls() == [SEARCH, RECORD]
    media.state = "deleted"
    later(client, hours=25)
    assert refused(client, recorder, url(path())) == Reason.MEDIA_DELETED


def test_a_blob_that_isnt_there_or_whose_record_is_deleted(client: TestClient, recorder: MemoryRecorder) -> None:
    assert refused(client, recorder, url(path())) == Reason.NO_FILE
    assert calls() == [SEARCH, BLOB_RECORD]
    assert refused(client, recorder, url(path())) == Reason.NO_FILE
    assert calls() == []  # remembered
    internal().state = "deleted"
    stores["pahma"].add_blob(BLOB)  # the Blob itself is there: not served that way
    assert refused(client, recorder, url(path("Small"))) == Reason.MEDIA_DELETED
    del stores["pahma"].media[MEDIA]
    assert refused(client, recorder, url(path("FullHD"))) == Reason.NO_MEDIA_RECORD
    stores["pahma"].add(OTHER_MEDIA, blob=BLOB)  # another record names the same Blob
    served(client, url(path("Thumbnail")))


def test_a_recalled_records_new_image_isnt_served_for_the_old_blob(client: TestClient, store: Store,
                                                                   recorder: MemoryRecorder) -> None:
    """The Media service gives a record's current file, so the record must still name the Blob asked for."""
    internal().blob = OTHER_BLOB
    add_blob(store, "pahma", BLOB, MEDIA)
    recall(store, "pahma", MEDIA, BLOB)
    stores["pahma"].add_blob(BLOB)
    assert refused(client, recorder, url(path())) == Reason.NO_MEDIA_RECORD
    assert FILE not in calls()


def test_an_internal_files_kind_comes_from_its_type(client: TestClient, recorder: MemoryRecorder,
                                                    log_file: Path) -> None:
    media = internal("3D")
    served(client, url(path(None)))
    assert log_lines(log_file, "served")[0][-1]["kind"] == "3D"
    media.files["Medium"] = media.files["content"]
    assert refused(client, recorder, url(path())) == Reason.NO_DERIVATIVES_FOR_KIND
    media.files["Small"] = (b"<svg/>", "image/svg+xml")
    assert refused(client, recorder, url(path("Small"))) == Reason.WRONG_CONTENT_TYPE
    media.files["Thumbnail"] = (b"not an image", "image/png")
    assert refused(client, recorder, url(path("Thumbnail"))) == Reason.NOT_DECODABLE
    assert refused(client, recorder, url(path("FullHD"))) == Reason.NO_FILE


def test_an_internal_file_has_its_kinds_size_limit(client: TestClient, store: Store, recorder: MemoryRecorder,
                                                   monkeypatch: pytest.MonkeyPatch) -> None:
    media = internal("pdf")
    media.files["content"] = (b"%PDF-" + b"0" * 5000, "application/pdf")
    monkeypatch.setattr(fetch, "MB", 10)  # so PAHMA's PDF limit is a few thousand bytes, and its 3D limit more
    limits = client.app.state.museum_settings.get(client.app.state.museums["pahma"]).size_limit_mb  # type: ignore[attr-defined]
    assert limits["pdf"] * 10 < 5005 < limits["3D"] * 10
    assert refused(client, recorder, url(path(None))) == Reason.TOO_LARGE


def test_video_stays_refused(client: TestClient, store: Store, recorder: MemoryRecorder) -> None:
    internal()
    add_blob(store, "pahma", BLOB, MEDIA, kind="video", access="restricted")
    assert refused(client, recorder, url(path())) == Reason.KIND_NOT_SERVED


def garden_image() -> Any:
    """An internal image at the Garden, dark enough for its white watermark to show, at each size it watermarks."""
    media = internal(tenant="botgarden")
    for size in WATERMARK.sizes:
        media.files[size] = (plain_picture(), "image/png")
    return media


@pytest.mark.parametrize("size", WATERMARK.sizes)
def test_an_internal_image_is_watermarked_before_its_stored(client: TestClient, store: Store, s3: Any,
                                                            recorder: MemoryRecorder, size: str) -> None:
    garden_image()
    door = "/local-cdn/botgarden/internal/objects/"
    first = served(client, url(path(size), "botgarden"), door)
    file = client.get(first)
    assert file.headers["content-type"] == "image/jpeg" and is_watermarked(file.content)
    objects = s3.list_objects_v2(Bucket="b-botgarden")["Contents"]
    assert len(objects) == 1 and objects[0]["Key"].startswith("internal/objects/")
    assert s3.get_object(Bucket="b-botgarden", Key=objects[0]["Key"])["Body"].read() == file.content
    assert cache_index.lookup(store, "botgarden", BLOB, size, internal=True) is None  # only under the watermark's name
    asked = len(stores["botgarden"].calls)
    assert served(client, url(path(size), "botgarden"), door).split("?")[0] == first.split("?")[0]  # a hit
    assert len(stores["botgarden"].calls) == asked
    assert refused(client, recorder, url(path(size), "botgarden", {}, "imageserver"), "botgarden") == Reason.NOT_LISTED


def test_a_stored_internal_copy_is_checked_once_a_day_and_never_served_unwatermarked(client: TestClient, store: Store,
                                                                                    s3: Any) -> None:
    """A clean copy, as if stored before the museum watermarked this size, is never found; a watermarked one is, after
    the daily check too."""
    garden_image()
    door = "/local-cdn/botgarden/internal/objects/"
    clean = "a" * 64
    s3.put_object(Bucket="b-botgarden", Key=f"internal/objects/{clean}", Body=plain_picture(), ContentType="image/png")
    cache_index.record(store, "botgarden", BLOB, "Medium",
                       cache_index.Entry(clean, "image/png", 1, cache_index.now_stamp(), internal=True))
    first = served(client, url(path(), "botgarden"), door)
    assert clean not in first
    later(client, hours=25)
    stores["botgarden"].calls.clear()
    assert served(client, url(path(), "botgarden"), door).split("?")[0] == first.split("?")[0]
    assert stores["botgarden"].calls == [RECORD]  # checked, not fetched


def test_an_internal_image_whose_watermark_cant_be_made_isnt_served(client: TestClient, s3: Any,
                                                                   recorder: MemoryRecorder,
                                                                   monkeypatch: pytest.MonkeyPatch) -> None:
    def fail(*args: Any) -> str:
        raise pyvips.Error("a test")

    monkeypatch.setattr(watermark, "make", fail)
    garden_image()
    assert refused(client, recorder, url(path(), "botgarden"), "botgarden") == Reason.WATERMARK_FAILED
    assert s3.list_objects_v2(Bucket="b-botgarden")["KeyCount"] == 0
    asked = len(stores["botgarden"].calls)
    assert refused(client, recorder, url(path(), "botgarden"), "botgarden") == Reason.WATERMARK_FAILED  # remembered
    assert len(stores["botgarden"].calls) == asked


def test_when_collectionspace_cant_be_asked_nothing_is_served(client: TestClient, recorder: MemoryRecorder,
                                                              log_file: Path) -> None:
    internal()
    served(client, url(path()))
    stores["pahma"].unreachable = True
    served(client, url(path()))  # stored, and checked less than a day ago
    later(client, hours=25)
    assert refused(client, recorder, url(path())) == Reason.CSPACE_UNAVAILABLE  # though it's stored
    stores["pahma"].unreachable = False
    served(client, url(path()))  # not remembered
    later(client, hours=25)
    stores["pahma"].fail(RECORD, 500)
    assert refused(client, recorder, url(path())) == Reason.CSPACE_ERROR
    line = log_lines(log_file, "unserved")[0][-1]
    assert (line["staff"], line["cspace_step"], line["cspace_status"], line["media"]) == (True, "record", 500, MEDIA)


def test_staff_and_recalls_always_leave_a_call_for_the_public() -> None:
    http: Any = None
    client = CSpaceClient("pahma", "https://pahma.cspace.test", lambda: ("", ""), http, concurrency=4)
    inside = threading.Semaphore(0)
    leave = threading.Event()

    def work(share: Any) -> None:
        with share:
            inside.release()
            leave.wait(10)

    shares = [client.admin_slots] * (ADMIN_CONCURRENCY + 1) + [client.staff_slots] * (STAFF_CONCURRENCY + 1)
    threads = [threading.Thread(target=work, args=(share,)) for share in shares]
    for thread in threads:
        thread.start()
    entered = 0
    while inside.acquire(timeout=0.3):
        entered += 1
    leave.set()
    for thread in threads:
        thread.join()
    assert entered == 3


def test_staff_requests_have_threads_of_their_own(client: TestClient, store: Store,
                                                  monkeypatch: pytest.MonkeyPatch) -> None:
    add(store)
    names = []
    fetcher = client.app.state.fetcher  # type: ignore[attr-defined]
    get = fetcher.get

    def noted(*args: Any) -> Any:
        names.append(threading.current_thread().name)
        return get(*args)

    monkeypatch.setattr(fetcher, "get", noted)
    client.get(url(path()))
    client.get(f"/pahma/imageserver/{path('Small')}")
    assert names[0].startswith("staff") and not names[1].startswith("staff")


def test_the_qa_tools_skip_what_serena_logs_for_staff(client: TestClient, store: Store, log_file: Path) -> None:
    """The real lines, so a change to either side shows: fill-cache's list and the replay (design: Keeping internal
    images out of public places)."""
    internal()
    served(client, url(path()))
    lines = log_file.read_text().splitlines()
    assert log_lines(log_file, "served")[0][0]["internal"] is True
    assert not served_files(lines, "pahma")
    assert requests_for(lines, "pahma", {(BLOB, "Medium")}) == ([], 0)


# --- the viewing record

def records(store: Store) -> list[dict[str, str]]:
    items = store.client.scan(TableName=store.table(tables.VIEWING_RECORD))["Items"]
    return sorted(({name: next(iter(value.values())) for name, value in item.items()} for item in items),
                  key=lambda item: item["sk"])


def test_every_internal_image_sent_has_a_viewing_record(client: TestClient, store: Store, log_file: Path) -> None:
    internal()
    before = time.time()
    served(client, url(path()))
    served(client, url(path()))  # the stored copy: a record of its own
    assert client.head(url(path("Small")), follow_redirects=False).status_code == 302  # its answer opens the file too
    found = records(store)
    assert [(r["pk"], r["person"], r["portal"], r["size"], r["media_csid"]) for r in found] == [
        (f"pahma#{BLOB}", f"pahma#{PERSON}", "webapps", size, MEDIA) for size in ("Medium", "Medium", "Small")]
    assert all(r["sk"].startswith(r["at"] + "#") for r in found) and len({r["sk"] for r in found}) == 3
    assert all(-1 <= int(r["expires_at"]) - before - 90 * 86400 < 60 for r in found)
    assert PERSON not in log_file.read_text()


def test_a_public_image_or_a_refused_request_has_no_viewing_record(client: TestClient, store: Store,
                                                                    recorder: MemoryRecorder) -> None:
    internal()
    refused(client, recorder, PUBLIC)
    refused(client, recorder, f"/pahma/staffimages/{path()}")  # no link
    assert records(store) == []
    add_blob(store, "pahma", BLOB, MEDIA)
    served(client, url(path()), "/local-cdn/pahma/objects/")
    assert records(store) == []
    recall(store, "pahma", MEDIA)  # until it's recalled
    served(client, url(path()))
    assert len(records(store)) == 1


@pytest.mark.parametrize("stored", [True, False])
def test_no_internal_image_without_its_viewing_record(client: TestClient, store: Store, recorder: MemoryRecorder,
                                                      log_file: Path, monkeypatch: pytest.MonkeyPatch,
                                                      stored: bool) -> None:
    internal()
    if stored:
        served(client, url(path()))
    put_item = store.client.put_item

    def refuse(**call: Any) -> Any:
        if call["TableName"] == store.table(tables.VIEWING_RECORD):
            raise ClientError({"Error": {"Code": "AccessDeniedException", "Message": f"no {PERSON}"}}, "PutItem")
        return put_item(**call)

    monkeypatch.setattr(client.app.state.store.client, "put_item", refuse)  # type: ignore[attr-defined]
    assert refused(client, recorder, url(path())) == Reason.INTERNAL_ERROR
    lines, text = log_lines(log_file, "viewing record not saved: the image isn't sent")
    assert [line["error"] for line in lines] == ["AccessDeniedException"] and PERSON not in text
    assert len(log_lines(log_file, "served")[0]) == int(stored)
    add_blob(store, "pahma", BLOB, MEDIA)
    served(client, url(path()), "/local-cdn/pahma/objects/")  # a public one needs none


def test_the_persons_code_isnt_in_a_verdicts_text() -> None:
    verdict = check(link(NOW + 60))
    assert verdict.person == PERSON and PERSON not in repr(verdict)
