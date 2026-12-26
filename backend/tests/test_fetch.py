import io
import json
import logging
import threading
import time
import wave
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from conftest import TENANTS, add_blob, recall
from fakecspace import samples
from fakecspace.app import USERS, stores
from fakecspace.app import app as fake_app
from fakecspace.app import store as fake
from fastapi.testclient import TestClient

from serena import cache_index, fetch, fetch_failures, logs, tables
from serena.app import create_app
from serena.config import Settings
from serena.cspace.client import CSpaceClient
from serena.museum import StartingSettings
from serena.store import Store
from serena.unserved import MemoryRecorder, Reason

# All synthetic: the CSIDs, files and the simulator's account are made up for the tests.
BLOB = "0f1e2d3c-4b5a-6978-8a9b-0c1d2e3f4a5b"
OTHER_BLOB = "0f1e2d3c-4b5a-6978-8a9b-0c1d2e3f4a5c"
MEDIA = "1a2b3c4d-5e6f-4a7b-8c9d-0e1f2a3b4c5d"
OTHER_MEDIA = "1a2b3c4d-5e6f-4a7b-8c9d-0e1f2a3b4c5e"
FAKE_LOGIN = next(iter(USERS.items()))


def wav(frames: int = 800) -> bytes:
    """A short synthetic WAV (silence): the simulator's sample files have no audio."""
    out = io.BytesIO()
    with wave.open(out, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(8000)
        w.writeframes(b"\x00\x00" * frames)
    return out.getvalue()


def add_audio(tenant: str, content: bytes, content_type: str = "audio/x-wav") -> None:
    """A Media record whose file is audio. The simulator makes sample files for images, PDFs and 3D only, so its 3D
    record's file is replaced."""
    media = stores[tenant].add(MEDIA, kind="3D")
    media.kind = "audio"
    media.files["content"] = (content, content_type)


class Clock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


@pytest.fixture(autouse=True)
def reset_fake() -> Iterator[None]:
    stores.reset()  # every museum's (fake is PAHMA's)
    yield
    stores.reset()


@pytest.fixture
def recorder() -> MemoryRecorder:
    return MemoryRecorder()


@pytest.fixture
def fetch_dir(tmp_path: Path) -> Path:
    return tmp_path


@pytest.fixture
def app(store: Store, s3: Any, secretsmanager: Any, recorder: MemoryRecorder, fetch_dir: Path) -> Any:
    ids = {tenant: f"serena/test/{tenant}/cspace" for tenant in TENANTS}
    for secret_id in ids.values():
        secretsmanager.create_secret(Name=secret_id, SecretString=json.dumps(
            {"username": FAKE_LOGIN[0], "password": FAKE_LOGIN[1]}))
    settings = Settings(tenants=TENANTS, table_prefix="t", buckets={t: f"b-{t}" for t in TENANTS}, local_cdn=True,
                        dynamodb_endpoint="http://localhost:8000", cspace_secret_ids=ids, cspace_retries=1,
                        fetch_dir=str(fetch_dir), _env_file=None)
    built = create_app(settings, store, recorder, s3=s3, secretsmanager=secretsmanager,
                       cspace_http=lambda tenant: TestClient(fake_app, base_url=TENANTS[tenant]))
    built.state.fetcher.clock = Clock()
    for tenant in TENANTS:  # no waiting between retries in the tests
        built.state.fetcher.clients.get(tenant).sleep = lambda seconds: None
    return built


@pytest.fixture
def client(app: Any) -> TestClient:
    return TestClient(app, follow_redirects=False)


def path(tenant: str = "pahma", size: str | None = "Medium", blob: str = BLOB) -> str:
    tail = f"derivatives/{size}/content" if size else "content"
    return f"/{tenant}/imageserver/blobs/{blob}/{tail}"


def content_calls() -> list[str]:
    return [call for call in fake.calls if call.endswith("/content")]


def unavailable(client: TestClient, recorder: MemoryRecorder, url: str, tenant: str = "pahma") -> Reason:
    response = client.get(url)
    assert response.status_code == 302 and response.headers["location"] == f"/unavailable/{tenant}.svg"
    assert response.headers["cache-control"] == "no-store"
    return recorder.recent[-1].reason


# --- a miss that is fetched, stored and served

@pytest.mark.parametrize(("tenant", "kind", "size", "content_type"), [
    ("pahma", "image", "Medium", "image/png"),
    ("pahma", "card", "Thumbnail", "image/png"),
    ("pahma", "image", None, "image/png"),  # the original, where the museum serves originals
    ("cinefiles", "pdf", None, "application/pdf"),
    ("bampfa", "3D", None, "model/x3d+xml"),
])
def test_a_miss_is_fetched_stored_and_served(client: TestClient, store: Store, s3: Any, tenant: str, kind: str,
                                             size: str | None, content_type: str) -> None:
    add_blob(store, tenant, BLOB, MEDIA, kind=kind)
    media = stores[tenant].add(MEDIA, kind=kind)  # each museum has its own records
    content = media.files[size or "content"][0]
    assert content is not None
    response = client.get(path(tenant, size))
    assert response.status_code == 302
    location = response.headers["location"]
    assert location.startswith(f"/local-cdn/{tenant}/objects/")
    entry = cache_index.lookup(store, tenant, BLOB, size)
    assert entry is not None and entry.content_type == content_type and entry.size == len(content)
    stored = s3.get_object(Bucket=f"b-{tenant}", Key=entry.key)
    assert stored["Body"].read() == content and stored["ContentType"] == content_type
    assert client.get(location).content == content
    calls = len(fake.calls)
    assert client.get(path(tenant, size)).headers["location"] == location  # now a hit
    assert len(fake.calls) == calls  # CollectionSpace isn't asked again


@pytest.mark.parametrize("content_type", ["audio/x-wav", "audio/wav", "audio/mpeg", "audio/aac", "audio/mp4"])
def test_audio_is_fetched_stored_and_served(client: TestClient, store: Store, s3: Any, content_type: str) -> None:
    """Audio's original file, at a museum that doesn't serve images' originals (MON-60)."""
    content = wav()
    add_blob(store, "bampfa", BLOB, MEDIA, kind="audio")
    add_audio("bampfa", content, content_type)
    location = client.get(path("bampfa", None)).headers["location"]
    assert location.startswith("/local-cdn/bampfa/objects/")
    entry = cache_index.lookup(store, "bampfa", BLOB, None)
    assert entry is not None and entry.content_type == content_type and entry.size == len(content)
    served = client.get(location)
    assert served.content == content and served.headers["content-type"] == content_type


def test_an_audio_derivative_isnt_fetched(client: TestClient, store: Store, recorder: MemoryRecorder) -> None:
    add_blob(store, "pahma", BLOB, MEDIA, kind="audio")
    add_audio("pahma", wav())
    assert unavailable(client, recorder, path("pahma", "Medium")) == Reason.NO_DERIVATIVES_FOR_KIND
    assert content_calls() == []


def test_video_still_isnt_served(client: TestClient, store: Store, recorder: MemoryRecorder) -> None:
    add_blob(store, "pahma", BLOB, MEDIA, kind="video")
    assert unavailable(client, recorder, path("pahma", None)) == Reason.KIND_NOT_SERVED
    assert fake.calls == []


def test_the_local_cdn_answers_a_byte_range(client: TestClient, store: Store) -> None:
    """As CloudFront does for an audio player's Range requests, so audio plays on the local stack (MON-60)."""
    content = wav()
    add_blob(store, "pahma", BLOB, MEDIA, kind="audio")
    add_audio("pahma", content)
    location = client.get(path("pahma", None)).headers["location"]
    whole = client.get(location)
    assert whole.status_code == 200 and whole.headers["accept-ranges"] == "bytes"
    assert whole.headers["access-control-allow-origin"] == "*"
    part = client.get(location, headers={"Range": "bytes=100-199"})
    assert part.status_code == 206 and part.content == content[100:200]
    assert part.headers["content-range"] == f"bytes 100-199/{len(content)}"
    assert part.headers["access-control-allow-origin"] == "*"
    assert client.get(location, headers={"Range": "bytes=-10"}).content == content[-10:]
    assert client.get(location, headers={"Range": f"bytes={len(content)}-"}).status_code == 416
    several = client.get(location, headers={"Range": "bytes=0-1,5-6"})  # ignored: the whole file
    assert several.status_code == 200 and several.content == content


def test_the_served_line_says_miss_then_hit(client: TestClient, store: Store,
                                            caplog: pytest.LogCaptureFixture) -> None:
    """What the Past requests page shows (D103)."""
    caplog.set_level(logging.INFO, logger="serena.imageserver")
    add_blob(store, "pahma", BLOB, MEDIA)
    fake.add(MEDIA)
    client.get(path())
    client.get(path())
    served = [r for r in caplog.records if r.getMessage() == "served"]
    assert [(r.museum, r.path, r.kind, r.cache, r.signed) for r in served] == [  # type: ignore[attr-defined]
        ("pahma", path(), "image", "miss", False), ("pahma", path(), "image", "hit", False)]


def test_only_the_media_service_is_called(client: TestClient, store: Store) -> None:
    add_blob(store, "pahma", BLOB, MEDIA)
    fake.add(MEDIA)
    client.get(path())
    assert fake.calls == [f"/cspace-services/media/{MEDIA}",
                          f"/cspace-services/media/{MEDIA}/blob/derivatives/Medium/content"]


def test_a_replaced_image_serves_the_current_file(client: TestClient, store: Store, s3: Any) -> None:
    add_blob(store, "pahma", BLOB, MEDIA)  # the last servable list's Blob
    fake.add(MEDIA)
    current = samples.png(shade=32)
    fake.media[MEDIA].files["Medium"] = (current, "image/png")  # replaced in CollectionSpace since
    client.get(path())
    entry = cache_index.lookup(store, "pahma", BLOB, "Medium")
    assert entry is not None
    assert s3.get_object(Bucket="b-pahma", Key=entry.key)["Body"].read() == current


def test_the_same_bytes_are_stored_once(client: TestClient, store: Store, s3: Any,
                                        caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.INFO)
    add_blob(store, "pahma", BLOB, MEDIA)
    add_blob(store, "pahma", OTHER_BLOB, OTHER_MEDIA)
    fake.add(MEDIA)
    fake.add(OTHER_MEDIA)  # the same synthetic image
    client.get(path())
    client.get(path(blob=OTHER_BLOB))
    first = cache_index.lookup(store, "pahma", BLOB, "Medium")
    second = cache_index.lookup(store, "pahma", OTHER_BLOB, "Medium")
    assert first is not None and second is not None and first.sha256 == second.sha256
    assert s3.list_objects_v2(Bucket="b-pahma", Prefix="objects/")["KeyCount"] == 1
    assert "already stored" in caplog.text


def test_head_fetches_too(client: TestClient, store: Store) -> None:
    add_blob(store, "pahma", BLOB, MEDIA)
    fake.add(MEDIA)
    assert client.head(path()).headers["location"].startswith("/local-cdn/pahma/objects/")
    assert cache_index.lookup(store, "pahma", BLOB, "Medium") is not None


# --- the light check

def test_a_media_record_that_is_gone(client: TestClient, store: Store, recorder: MemoryRecorder) -> None:
    add_blob(store, "pahma", BLOB, MEDIA)
    assert unavailable(client, recorder, path()) == Reason.MEDIA_GONE
    assert content_calls() == []


def test_a_soft_deleted_media_record(client: TestClient, store: Store, recorder: MemoryRecorder) -> None:
    add_blob(store, "pahma", BLOB, MEDIA)
    fake.add(MEDIA, state="deleted")
    assert unavailable(client, recorder, path()) == Reason.MEDIA_DELETED
    assert content_calls() == []  # the file of a deleted record is never fetched


# --- the fetch

def test_no_such_file(client: TestClient, store: Store, recorder: MemoryRecorder) -> None:
    add_blob(store, "pahma", BLOB, MEDIA)
    fake.add(MEDIA).files = {}
    assert unavailable(client, recorder, path()) == Reason.NO_FILE


def test_collectionspace_unavailable_isnt_remembered(client: TestClient, store: Store,
                                                     recorder: MemoryRecorder) -> None:
    add_blob(store, "pahma", BLOB, MEDIA)
    fake.add(MEDIA)
    fake.fail("/content", 503, times=2)  # the first try and its one retry
    assert unavailable(client, recorder, path()) == Reason.CSPACE_UNAVAILABLE
    assert client.get(path()).headers["location"].startswith("/local-cdn/")  # asked again at once, and served


def test_collectionspace_refuses(client: TestClient, store: Store, recorder: MemoryRecorder) -> None:
    add_blob(store, "pahma", BLOB, MEDIA)
    fake.add(MEDIA)
    fake.fail(f"/media/{MEDIA}", 403)
    assert unavailable(client, recorder, path()) == Reason.CSPACE_REFUSED


def test_collectionspace_errs_on_one_file(client: TestClient, store: Store, recorder: MemoryRecorder) -> None:
    """A 500 for the file (in UC Berkeley's QA, a file not in its storage): not retried, remembered, and not
    `cspace_refused`, whose alarm is for Serena's account (decided November 6, 2026)."""
    add_blob(store, "pahma", BLOB, MEDIA)
    fake.add(MEDIA)
    fake.fail("/content", 500, times=1)
    assert unavailable(client, recorder, path()) == Reason.CSPACE_ERROR
    assert len(content_calls()) == 1  # not retried
    assert unavailable(client, recorder, path()) == Reason.CSPACE_ERROR  # remembered: CollectionSpace not asked again
    assert len(content_calls()) == 1


def unserved_lines(caplog: pytest.LogCaptureFixture) -> list[Any]:
    return [r for r in caplog.records if r.name == "serena.unserved" and r.getMessage() == "unserved"]


def test_a_cspace_error_is_logged_with_its_details_and_origin(app: Any, client: TestClient, store: Store,
                                                               recorder: MemoryRecorder,
                                                               caplog: pytest.LogCaptureFixture) -> None:
    """MON-74: the "unserved" line of a cspace error says which call failed and what CollectionSpace answered, and every
    request line says where the request came from; a remembered failure repeats the failure's details."""
    caplog.set_level(logging.INFO)
    app.state.fetcher.now = lambda: datetime(2026, 12, 7, 19, 12, 57, tzinfo=UTC)
    add_blob(store, "pahma", BLOB, MEDIA)
    fake.add(MEDIA)
    fake.fail("/content", 500, times=1)
    headers = {"referer": "https://portal.example.edu/search?q=a+name", "user-agent": "curl/8.7.1",
               "x-amzn-trace-id": "Root=1-67a1b2c3-0123456789abcdef01234567"}
    client.get(path(), headers=headers)
    line = unserved_lines(caplog)[-1]
    assert line.reason == "cspace_error"
    assert (line.cspace_step, line.cspace_status, line.media, line.failed_at) == ("file", 500, MEDIA,
                                                                                  "2026-12-07T19:12:57Z")
    assert line.cspace_seconds >= 0 and line.cspace_length == 0 and line.cspace_print == ""  # the simulator's empty 500
    assert (line.referrer, line.client, line.route) == ("https://portal.example.edu", "a script (curl)", "direct")
    assert line.request_id == headers["x-amzn-trace-id"]
    warning = next(r for r in caplog.records if r.getMessage() == "CollectionSpace answered the fetch with an error")
    assert json.loads(logs.JsonFormatter().format(warning))["request_id"] == headers["x-amzn-trace-id"]  # every line
    assert not hasattr(line, "remembered")
    client.get(path(), headers={"x-forwarded-host": "webapps.example.edu"})
    again = unserved_lines(caplog)[-1]
    assert again.remembered is True and again.failed_at == "2026-12-07T19:12:57Z" and again.cspace_status == 500
    # (the test client sends its own User-Agent, "testclient")
    assert (again.referrer, again.client, again.route) == ("", "other", "apache")
    assert not hasattr(again, "request_id")  # none without a load balancer


def test_the_light_checks_error_is_the_record_step(client: TestClient, store: Store, recorder: MemoryRecorder,
                                                   caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.INFO)
    add_blob(store, "pahma", BLOB, MEDIA)
    fake.add(MEDIA)
    fake.fail(f"/media/{MEDIA}", 500)
    assert unavailable(client, recorder, path()) == Reason.CSPACE_ERROR
    assert unserved_lines(caplog)[-1].cspace_step == "record"


def test_other_reasons_carry_no_cspace_details(client: TestClient, store: Store, recorder: MemoryRecorder,
                                               caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.INFO)
    add_blob(store, "pahma", BLOB, MEDIA)
    fake.add(MEDIA)
    fake.fail(f"/media/{MEDIA}", 403)
    assert unavailable(client, recorder, path()) == Reason.CSPACE_REFUSED
    line = unserved_lines(caplog)[-1]
    assert not hasattr(line, "cspace_status") and line.route == "direct"


@pytest.mark.parametrize("status", [401, 500])
def test_the_light_checks_status_decides_the_reason(client: TestClient, store: Store, recorder: MemoryRecorder,
                                                    status: int) -> None:
    add_blob(store, "pahma", BLOB, MEDIA)
    fake.add(MEDIA)
    fake.fail(f"/media/{MEDIA}", status)
    expected = Reason.CSPACE_REFUSED if status == 401 else Reason.CSPACE_ERROR
    assert unavailable(client, recorder, path()) == expected


def test_wrong_credentials(client: TestClient, store: Store, recorder: MemoryRecorder, secretsmanager: Any,
                           caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.DEBUG)
    wrong = "not-" + FAKE_LOGIN[1]
    secretsmanager.put_secret_value(SecretId="serena/test/ucjeps/cspace", SecretString=json.dumps(
        {"username": FAKE_LOGIN[0], "password": wrong}))
    add_blob(store, "ucjeps", BLOB, MEDIA)
    fake.add(MEDIA)
    assert unavailable(client, recorder, path("ucjeps"), "ucjeps") == Reason.CSPACE_REFUSED
    assert wrong not in caplog.text and "Authorization" not in caplog.text


@pytest.mark.parametrize(("kind", "content_type"), [
    ("image", "image/bmp"),
    ("image", "image/jp2"),  # libvips here can't decode JPEG 2000
    ("image", "text/html"),
    ("pdf", "text/html"),
    ("3D", "application/octet-stream"),
    ("audio", "video/mp4"),
    ("audio", "audio/ogg"),
    ("audio", "application/octet-stream"),
])
def test_a_content_type_the_kind_doesnt_allow(client: TestClient, store: Store, recorder: MemoryRecorder,
                                              kind: str, content_type: str) -> None:
    tenant, size = ("pahma", "Medium") if kind == "image" else ("cinefiles" if kind == "pdf" else "bampfa", None)
    add_blob(store, tenant, BLOB, MEDIA, kind=kind)
    media = stores[tenant].add(MEDIA, kind="3D" if kind == "audio" else kind)
    name = size or "content"
    media.files[name] = (media.files[name][0], content_type)
    assert unavailable(client, recorder, path(tenant, size), tenant) == Reason.WRONG_CONTENT_TYPE
    assert cache_index.lookup(store, tenant, BLOB, size) is None


def test_a_content_type_with_parameters(client: TestClient, store: Store) -> None:
    add_blob(store, "bampfa", BLOB, MEDIA, kind="3D")
    media = stores["bampfa"].add(MEDIA, kind="3D")
    media.files["content"] = (media.files["content"][0], "model/x3d+xml; charset=utf-8")
    assert client.get(path("bampfa", None)).headers["location"].startswith("/local-cdn/")


def test_an_image_that_doesnt_decode(client: TestClient, store: Store, recorder: MemoryRecorder, s3: Any) -> None:
    add_blob(store, "pahma", BLOB, MEDIA)
    fake.add(MEDIA).files["Medium"] = (b"\x89PNG\r\n\x1a\n" + b"\x00" * 64, "image/png")
    assert unavailable(client, recorder, path()) == Reason.NOT_DECODABLE
    assert s3.list_objects_v2(Bucket="b-pahma", Prefix="objects/")["KeyCount"] == 0


def test_a_truncated_image(client: TestClient, store: Store, recorder: MemoryRecorder) -> None:
    add_blob(store, "pahma", BLOB, MEDIA)
    whole = samples.png(64, 64)
    fake.add(MEDIA).files["Medium"] = (whole[: len(whole) // 2], "image/png")
    assert unavailable(client, recorder, path()) == Reason.NOT_DECODABLE


@pytest.mark.parametrize(("content", "served"), [
    (samples.pdf(), True),
    (b"\x00" * 100 + samples.pdf(), True),  # %PDF- within the first 1024 bytes, as readers accept
    (b"\x00" * 1100 + samples.pdf(), False),
    (b"<html>not a PDF</html>", False),
])
def test_the_pdf_marker(client: TestClient, store: Store, recorder: MemoryRecorder, content: bytes,
                        served: bool) -> None:
    add_blob(store, "cinefiles", BLOB, MEDIA, kind="pdf")
    stores["cinefiles"].add(MEDIA, kind="pdf").files["content"] = (content, "application/pdf")
    if served:
        assert client.get(path("cinefiles", None)).headers["location"].startswith("/local-cdn/")
    else:
        assert unavailable(client, recorder, path("cinefiles", None), "cinefiles") == Reason.WRONG_CONTENT_TYPE


class TinyLimits:
    """Museum settings with a 1 MB limit for every kind."""

    def __init__(self, real: Any):
        self.real = real

    def get(self, museum: Any) -> StartingSettings:
        real: StartingSettings = self.real.get(museum)
        return real.model_copy(update={"size_limit_mb": dict.fromkeys(("image", "card", "3D", "pdf",
                                                                                         "audio"), 1)})


def test_too_large_by_its_content_length(app: Any, client: TestClient, store: Store,
                                         recorder: MemoryRecorder) -> None:
    app.state.fetcher.museum_settings = TinyLimits(app.state.fetcher.museum_settings)
    add_blob(store, "cinefiles", BLOB, MEDIA, kind="pdf")
    stores["cinefiles"].add(MEDIA, kind="pdf").files["content"] = (b"%PDF-1.4\n" + b"0" * fetch.MB, "application/pdf")
    assert unavailable(client, recorder, path("cinefiles", None), "cinefiles") == Reason.TOO_LARGE


def test_audio_over_its_size_limit(app: Any, client: TestClient, store: Store, recorder: MemoryRecorder) -> None:
    app.state.fetcher.museum_settings = TinyLimits(app.state.fetcher.museum_settings)
    add_blob(store, "pahma", BLOB, MEDIA, kind="audio")
    add_audio("pahma", wav(fetch.MB // 2 + 1))  # 2 bytes a frame: just over 1 MB
    assert unavailable(client, recorder, path("pahma", None)) == Reason.TOO_LARGE
    assert cache_index.lookup(store, "pahma", BLOB, None) is None


def downloaded(fetcher: fetch.Fetcher, client: Any, out: Any) -> Any:
    return fetcher._download(client.fetch(MEDIA, None), MEDIA, {"application/pdf": fetch.MB}, out, {})


def test_too_large_while_streaming(fetch_dir: Path) -> None:
    """A file sent without a Content-Length is counted as it arrives."""
    class Fetched:
        status, content_type, content_length = 200, "application/pdf", None

        def chunks(self) -> Iterator[bytes]:
            while True:
                yield b"0" * 65536

    class Client:
        @contextmanager
        def fetch(self, media: str, derivative: str | None) -> Iterator[Fetched]:
            yield Fetched()

    fetcher = fetch.Fetcher(Any, None, {}, Any, Any, fetch_dir=str(fetch_dir))  # type: ignore[arg-type]
    with open(fetch_dir / "out", "wb") as out:
        assert downloaded(fetcher, Client(), out) == Reason.TOO_LARGE
    assert (fetch_dir / "out").stat().st_size <= fetch.MB


def test_a_file_that_trickles_in_is_stopped(fetch_dir: Path, caplog: pytest.LogCaptureFixture) -> None:
    """Each chunk comes within the read timeout, but the whole fetch runs past its limit (MON-35)."""
    clock = Clock()

    class Fetched:
        status, content_type, content_length = 200, "application/pdf", None

        def chunks(self) -> Iterator[bytes]:
            while True:
                clock.now += 30  # a chunk every 30 seconds
                yield b"0" * 1024

    class Client:
        @contextmanager
        def fetch(self, media: str, derivative: str | None) -> Iterator[Fetched]:
            yield Fetched()

    fetcher = fetch.Fetcher(Any, None, {}, Any, Any, fetch_dir=str(fetch_dir),  # type: ignore[arg-type]
                            max_seconds=600, clock=clock)
    with caplog.at_level(logging.WARNING, "serena.fetch"), open(fetch_dir / "out", "wb") as out:
        assert downloaded(fetcher, Client(), out) == Reason.CSPACE_UNAVAILABLE
    assert clock.now == 1000 + 630  # stopped at the first chunk past the limit
    assert (fetch_dir / "out").stat().st_size == 20 * 1024
    stopped = [r for r in caplog.records if r.message == "refused: too slow"]
    assert len(stopped) == 1 and stopped[0].size == 20 * 1024  # type: ignore[attr-defined]


def test_a_fetch_within_its_limit_isnt_stopped(fetch_dir: Path) -> None:
    clock = Clock()

    class Fetched:
        status, content_type, content_length = 200, "application/pdf", None

        def chunks(self) -> Iterator[bytes]:
            for _ in range(20):
                clock.now += 30
                yield b"%PDF-" if clock.now == 1030 else b"0" * 1024

    class Client:
        @contextmanager
        def fetch(self, media: str, derivative: str | None) -> Iterator[Fetched]:
            yield Fetched()

    fetcher = fetch.Fetcher(Any, None, {}, Any, Any, fetch_dir=str(fetch_dir),  # type: ignore[arg-type]
                            max_seconds=600, clock=clock)
    with open(fetch_dir / "out", "wb") as out:
        result = downloaded(fetcher, Client(), out)
    assert not isinstance(result, Reason) and result[1] == 5 + 19 * 1024


def test_a_fetch_stopped_as_too_slow_isnt_remembered(app: Any, client: TestClient, store: Store,
                                                     recorder: MemoryRecorder, fetch_dir: Path,
                                                     monkeypatch: pytest.MonkeyPatch) -> None:
    """Through the app: the unavailable image, cspace_unavailable, no local file, nothing stored, and the next
    request fetches again."""
    clock = app.state.fetcher.clock
    original = CSpaceClient.fetch

    @contextmanager
    def slow(self: CSpaceClient, media_csid: str, derivative: str | None) -> Iterator[Any]:
        with original(self, media_csid, derivative) as fetched:
            chunks = fetched.chunks

            def trickle() -> Iterator[bytes]:
                for chunk in chunks():
                    clock.now += app.state.fetcher.max_seconds + 1
                    yield chunk
            fetched.chunks = trickle  # type: ignore[method-assign]
            yield fetched

    add_blob(store, "pahma", BLOB, MEDIA)
    fake.add(MEDIA)
    monkeypatch.setattr(CSpaceClient, "fetch", slow)
    assert unavailable(client, recorder, path()) == Reason.CSPACE_UNAVAILABLE
    assert cache_index.lookup(store, "pahma", BLOB, "Medium") is None
    assert list(fetch_dir.iterdir()) == []
    monkeypatch.setattr(CSpaceClient, "fetch", original)
    assert client.get(path()).headers["location"].startswith("/local-cdn/")  # not remembered


def test_the_fetch_limit_is_a_setting() -> None:
    assert Settings(_env_file=None).cspace_fetch_max_seconds == 600
    with pytest.raises(ValueError):
        Settings(cspace_fetch_max_seconds=0, _env_file=None)


def test_not_enough_local_disk(app: Any, client: TestClient, store: Store, recorder: MemoryRecorder) -> None:
    app.state.fetcher.disk_free = lambda path: 10 * fetch.MB
    add_blob(store, "pahma", BLOB, MEDIA)
    fake.add(MEDIA)
    assert unavailable(client, recorder, path()) == Reason.FETCH_BUSY
    assert content_calls() == []
    app.state.fetcher.disk_free = lambda path: 10_000 * fetch.MB
    assert client.get(path()).headers["location"].startswith("/local-cdn/")  # not remembered


def test_the_disk_use_is_logged(app: Any, client: TestClient, store: Store, monkeypatch: pytest.MonkeyPatch,
                                fetch_dir: Path, caplog: pytest.LogCaptureFixture) -> None:
    """A metric filter reads disk_used_percent for the dashboard's Disk graph (D336), so it must be a number, under
    that name, when a file is fetched and when one is refused for lack of disk."""
    caplog.set_level(logging.INFO, logger="serena.fetch")
    on_disk: list[int] = []

    def usage(path: str) -> Any:
        assert Path(path) == fetch_dir
        on_disk.append(sum(f.stat().st_size for f in fetch_dir.iterdir()))
        return SimpleNamespace(total=50_000 * fetch.MB, free=40_000 * fetch.MB)

    monkeypatch.setattr("serena.fetch.shutil.disk_usage", usage)
    add_blob(store, "pahma", BLOB, MEDIA)
    add_blob(store, "pahma", OTHER_BLOB, OTHER_MEDIA)
    fake.add(MEDIA)
    fake.add(OTHER_MEDIA)
    client.get(path())
    assert on_disk[-1] > 0  # measured before the fetched file is removed
    app.state.fetcher.disk_free = lambda path: 500 * fetch.MB
    client.get(path(blob=OTHER_BLOB))
    lines = [json.loads(logs.JsonFormatter().format(r)) for r in caplog.records]
    assert {line["message"]: line["disk_used_percent"] for line in lines if "disk_used_percent" in line} == {
        "fetched": 20.0, "not enough local disk to fetch": 99.0}


def test_local_files_are_removed(client: TestClient, store: Store, fetch_dir: Path) -> None:
    add_blob(store, "pahma", BLOB, MEDIA)
    add_blob(store, "pahma", OTHER_BLOB, OTHER_MEDIA)
    fake.add(MEDIA)
    fake.add(OTHER_MEDIA).files["Medium"] = (b"not an image", "image/png")
    client.get(path())
    client.get(path(blob=OTHER_BLOB))
    assert list(fetch_dir.iterdir()) == []


# --- remembering a failure

def test_a_failure_is_remembered_for_ten_minutes(app: Any, client: TestClient, store: Store,
                                                 recorder: MemoryRecorder) -> None:
    add_blob(store, "pahma", BLOB, MEDIA)
    assert unavailable(client, recorder, path()) == Reason.MEDIA_GONE
    calls = len(fake.calls)
    app.state.fetcher.clock.now += 599
    assert unavailable(client, recorder, path()) == Reason.MEDIA_GONE
    assert len(fake.calls) == calls  # CollectionSpace wasn't asked
    fake.add(MEDIA)  # fixed in CollectionSpace
    app.state.fetcher.clock.now += 1
    assert client.get(path()).headers["location"].startswith("/local-cdn/")


def test_a_remembered_failure_is_written_for_media_look_up(app: Any, client: TestClient, store: Store,
                                                           recorder: MemoryRecorder) -> None:
    """Each web task remembers a failure in its own memory; Media look up, in whichever task answers it, reads the
    copy written to the fetch failures table (MON-64)."""
    app.state.fetcher.now = lambda: datetime(2026, 12, 7, 19, 12, 57, tzinfo=UTC)
    add_blob(store, "pahma", BLOB, MEDIA)
    fake.add(MEDIA)
    fake.fail("/content", 500, times=1)
    assert unavailable(client, recorder, path()) == Reason.CSPACE_ERROR
    at = datetime(2026, 12, 7, 19, 15, tzinfo=UTC)
    found = fetch_failures.lookup(store, "pahma", BLOB, "Medium", at)
    assert found == fetch_failures.Failure(Reason.CSPACE_ERROR, "2026-12-07T19:12:57Z", "2026-12-07T19:22:57Z")
    assert fetch_failures.lookup(store, "pahma", BLOB, "Thumbnail", at) is None  # by size, as the cache index
    assert fetch_failures.lookup(store, "pahma", BLOB, "Medium", datetime(2026, 12, 7, 19, 22, 57, tzinfo=UTC)) is None
    item = store.client.get_item(TableName=store.table(tables.FETCH_FAILURES),
                                 Key={"pk": {"S": cache_index.key("pahma", BLOB, "Medium")}})["Item"]
    assert item["expires_at"]["N"] == str(int(datetime(2026, 12, 7, 19, 22, 57, tzinfo=UTC).timestamp()))  # its TTL


def test_a_failure_not_recorded_still_gets_its_answer(app: Any, client: TestClient, store: Store,
                                                      recorder: MemoryRecorder, monkeypatch: pytest.MonkeyPatch,
                                                      caplog: pytest.LogCaptureFixture) -> None:
    add_blob(store, "pahma", BLOB, MEDIA)
    real_put = store.client.put_item

    def put_item(**kwargs: Any) -> Any:
        if kwargs["TableName"] == store.table(tables.FETCH_FAILURES):
            raise RuntimeError("DynamoDB is down")
        return real_put(**kwargs)

    monkeypatch.setattr(store.client, "put_item", put_item)
    with caplog.at_level(logging.WARNING, logger="serena.fetch_failures"):
        assert unavailable(client, recorder, path()) == Reason.MEDIA_GONE
    assert "fetch failure not recorded for Media look up" in caplog.text
    assert unavailable(client, recorder, path()) == Reason.MEDIA_GONE  # still remembered by the task


def test_a_failure_that_isnt_remembered_isnt_written(client: TestClient, store: Store, app: Any) -> None:
    add_blob(store, "pahma", BLOB, MEDIA)
    fake.add(MEDIA)
    app.state.fetcher.disk_free = lambda path: 10 * fetch.MB  # not enough local disk: fetch_busy, not remembered
    client.get(path())
    assert store.client.scan(TableName=store.table(tables.FETCH_FAILURES))["Items"] == []


def test_a_recall_still_comes_first(client: TestClient, store: Store, recorder: MemoryRecorder) -> None:
    add_blob(store, "pahma", BLOB, MEDIA)
    assert unavailable(client, recorder, path()) == Reason.MEDIA_GONE
    recall(store, "pahma", MEDIA)
    assert unavailable(client, recorder, path()) == Reason.RECALLED


# --- simultaneous requests

def test_simultaneous_requests_wait_on_one_fetch(app: Any, store: Store, monkeypatch: pytest.MonkeyPatch) -> None:
    add_blob(store, "pahma", BLOB, MEDIA)
    fake.add(MEDIA)
    real_fetch = CSpaceClient.fetch

    @contextmanager
    def slow_fetch(self: CSpaceClient, media: str, derivative: str | None) -> Iterator[Any]:
        time.sleep(0.2)
        with real_fetch(self, media, derivative) as fetched:
            yield fetched

    monkeypatch.setattr(CSpaceClient, "fetch", slow_fetch)
    museum = app.state.museums["pahma"]
    record = store.servability("pahma", BLOB)
    results: list[Any] = []
    threads = [threading.Thread(target=lambda: results.append(app.state.fetcher.get(museum, record, "Medium")))
               for _ in range(5)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert len(content_calls()) == 1
    assert len({entry.sha256 for entry in results}) == 1 and all(isinstance(e, cache_index.Entry) for e in results)
    assert app.state.fetcher.locks._locks == {}  # nothing left behind
