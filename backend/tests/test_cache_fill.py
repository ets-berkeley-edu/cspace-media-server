"""Filling QA's cache from another Serena (serenade/load/served_list.py and cache_fill.py, ./serena aws fill-cache;
D337). They live in serenade, which has no CI job of its own, so they're tested here. Everything is synthetic."""
from __future__ import annotations

import hashlib
import importlib.util
import json
import sys
from pathlib import Path
from types import ModuleType
from typing import Any

import httpx
import pytest
from conftest import TENANTS, add_blob, recall

from serena import cache_index, museum
from serena.config import Settings
from serena.store import Store

LOAD = Path(__file__).resolve().parents[2] / "serenade" / "load"
BLOB, OTHER = "0f1e2d3c-4b5a-6978-8a9b-0c1d2e3f4a5b", "0f1e2d3c-4b5a-6978-8a9b-0c1d2e3f4a5c"
MEDIA = "1a2b3c4d-5e6f-4a7b-8c9d-0e1f2a3b4c5d"
FILE = b"a synthetic image"
SHA = hashlib.sha256(FILE).hexdigest()
SOURCE = "https://other.serena.test"


def load(name: str) -> ModuleType:
    spec = importlib.util.spec_from_file_location(f"serenade_load_{name}", LOAD / f"{name}.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


cache_fill = load("cache_fill")
served_list = load("served_list")


class Other:
    """The other Serena and its CloudFront: what it was asked, and what it answers."""

    def __init__(self) -> None:
        self.asked: list[str] = []
        self.location = f"https://cdn.test/pahma/objects/{SHA}?Expires=1&Signature=x"
        self.body, self.content_type = FILE, "image/jpeg"

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.asked.append(request.url.path)
        if request.url.host == "cdn.test":
            return httpx.Response(200, content=self.body, headers={"Content-Type": self.content_type})
        return httpx.Response(302, headers={"Location": self.location})


@pytest.fixture
def other() -> Other:
    return Other()


@pytest.fixture
def filler(store: Store, s3: Any, other: Other) -> Any:
    http = httpx.Client(transport=httpx.MockTransport(other), follow_redirects=False)
    return cache_fill.Filler(museum.load_all(TENANTS)["pahma"], store, s3, "b-pahma", http, SOURCE,
                             cache_fill.Pace(1_000_000))


def objects(s3: Any) -> list[str]:
    return [o["Key"] for o in s3.list_objects_v2(Bucket="b-pahma").get("Contents", [])]


def test_a_file_is_stored_and_indexed_as_serena_does(filler: Any, store: Store, s3: Any, other: Other) -> None:
    add_blob(store, "pahma", BLOB, MEDIA)
    assert filler.fill(BLOB, "Medium") == (cache_fill.STORED, len(FILE))
    entry = cache_index.lookup(store, "pahma", BLOB, "Medium")
    assert entry is not None and (entry.sha256, entry.content_type, entry.size) == (SHA, "image/jpeg", len(FILE))
    stored = s3.get_object(Bucket="b-pahma", Key=entry.key)
    assert stored["Body"].read() == FILE and stored["ContentType"] == "image/jpeg"
    # Again: already cached, and the other Serena isn't asked.
    asked = len(other.asked)
    assert filler.fill(BLOB, "Medium") == (cache_fill.CACHED, 0)
    assert len(other.asked) == asked


def test_an_original_uses_its_own_path_and_entry(filler: Any, store: Store, other: Other) -> None:
    add_blob(store, "pahma", BLOB, MEDIA)
    assert filler.fill(BLOB, "original")[0] == cache_fill.STORED
    assert other.asked[0] == f"/pahma/imageserver/blobs/{BLOB}/content"
    assert cache_index.lookup(store, "pahma", BLOB, None) is not None


@pytest.mark.parametrize("case", ["unlisted", "restricted", "recalled", "size"])
def test_what_qa_would_not_serve_is_never_asked_for(filler: Any, store: Store, s3: Any, other: Other,
                                                    case: str) -> None:
    if case != "unlisted":
        add_blob(store, "pahma", BLOB, MEDIA, access="restricted" if case == "restricted" else "public")
    if case == "recalled":
        recall(store, "pahma", MEDIA, BLOB)
    outcome, _ = filler.fill(BLOB, "originaljpeg" if case == "size" else "Medium")
    assert outcome == ("not served by QA" if case == "size" else "not servable in QA")
    assert other.asked == [] and objects(s3) == []


@pytest.mark.parametrize(("change", "outcome"), [
    ({"location": "https://cdn.test/pahma/unavailable.svg"}, "not a stored file"),
    ({"location": f"https://cdn.test/bampfa/objects/{SHA}"}, "not a stored file"),
    ({"location": f"http://cdn.test/pahma/objects/{SHA}"}, "not a stored file"),
    ({"body": b"other bytes"}, "wrong bytes"),
    ({"content_type": "text/html"}, "wrong content type")])
def test_nothing_is_stored_unless_it_is_the_file(filler: Any, store: Store, s3: Any, other: Other,
                                                 change: dict[str, Any], outcome: str) -> None:
    add_blob(store, "pahma", BLOB, MEDIA)
    for name, value in change.items():
        setattr(other, name, value)
    assert filler.fill(BLOB, "Medium") == (outcome, 0)
    assert objects(s3) == [] and cache_index.lookup(store, "pahma", BLOB, "Medium") is None


def test_it_stops_after_repeated_failures(filler: Any, store: Store, other: Other) -> None:
    add_blob(store, "pahma", BLOB, MEDIA)
    other.location = "https://cdn.test/pahma/unavailable.svg"
    filler.run([(BLOB, "Medium")] * 100, workers=1)
    assert filler.stopped and len(other.asked) == cache_fill.STOP_AFTER


def test_the_pace_spaces_requests() -> None:
    waits: list[float] = []
    pace = cache_fill.Pace(4, clock=lambda: 100.0, sleep=waits.append)
    for _ in range(3):
        pace.wait()
    assert waits == [0.25, 0.5]


def test_it_runs_only_in_qa() -> None:
    def settings(name: str) -> Settings:
        return Settings(tenants=TENANTS, table_prefix=name, buckets={"pahma": f"{name}-pahma-1-us-west-2"},
                        _env_file=None)

    cache_fill.check(settings("serena-qa"), "pahma", SOURCE)
    for name in ("serena-prod", "serena-stage2", "serena-local"):
        with pytest.raises(SystemExit, match="only in QA"):
            cache_fill.check(settings(name), "pahma", SOURCE)
    for source in ("http://other.serena.test", "https://other.serena.test/pahma", "other"):
        with pytest.raises(SystemExit, match="--source"):
            cache_fill.check(settings("serena-qa"), "pahma", source)


def test_the_list_has_only_public_served_files_most_requested_first(tmp_path: Path) -> None:
    def line(blob: str, tail: str, message: str = "served", signed: bool = False, tenant: str = "pahma") -> str:
        return json.dumps({"message": message, "museum": tenant, "signed": signed,
                           "path": f"/{tenant}/imageserver/blobs/{blob}/{tail}"})

    medium = "derivatives/Medium/content"
    events = [line(OTHER, "content"), line(BLOB, medium), line(BLOB, medium), line(OTHER, medium, signed=True),
              line(OTHER, medium, message="unserved"), line(OTHER, medium, tenant="bampfa"), "not JSON",
              json.dumps({"message": "served", "museum": "pahma", "signed": False,
                          "path": f"/pahma/imageserver/media/{MEDIA}/blob/content"})]
    source, out = tmp_path / "events.json", tmp_path / "served.tsv"
    source.write_text(json.dumps(events))
    assert served_list.main(["--events", str(source), "--museum", "pahma", "--out", str(out)]) == 0
    assert out.read_text().splitlines() == [served_list.HEADER, f"{BLOB}\tMedium\t2", f"{OTHER}\toriginal\t1"]
    assert cache_fill.read_list(out.read_text()) == [(BLOB, "Medium"), (OTHER, "original")]


def test_staff_requests_are_never_on_the_list() -> None:
    """MON-129: a file staff were sent may be internal. Not by its path, and not by its mark alone."""
    def line(door: str, **changes: Any) -> str:
        return json.dumps({"message": "served", "museum": "pahma", "signed": False,
                           "path": f"/pahma/{door}/blobs/{BLOB}/content", **changes})

    staff = [line("staffimages", signed=True, staff=True, portal="webapps", internal=True), line("staffimages"),
             line("imageserver", staff=True), line("imageserver", internal=True)]
    assert not served_list.served_files(staff, "pahma")
    assert served_list.served_files([*staff, line("imageserver")], "pahma") == {(BLOB, "original"): 1}


def test_an_internal_file_from_the_other_serena_is_never_stored(filler: Any, store: Store, s3: Any,
                                                                other: Other) -> None:
    """Even if it answered with one: only its public path counts as a stored file."""
    other.location = f"https://cdn.test/pahma/internal/objects/{SHA}?Expires=1&Signature=x"
    add_blob(store, "pahma", BLOB, MEDIA)
    assert filler.fill(BLOB, "Medium") == ("not a stored file", 0)
    assert objects(s3) == []


def test_the_run_keeps_the_list_of_files_qa_has(filler: Any, store: Store) -> None:
    add_blob(store, "pahma", BLOB, MEDIA)
    filler.run([(BLOB, "Medium"), (BLOB, "Medium"), (OTHER, "Medium")], workers=1)
    assert filler.cached == [(BLOB, "Medium"), (BLOB, "Medium")]  # stored, then already cached; OTHER isn't listed


def test_a_whole_run_writes_what_qa_has(store: Store, s3: Any, other: Other, monkeypatch: pytest.MonkeyPatch,
                                        capsys: pytest.CaptureFixture[str]) -> None:
    bucket = "serena-qa-pahma-1-us-west-2"
    s3.create_bucket(Bucket=bucket, CreateBucketConfiguration={"LocationConstraint": "us-west-2"})
    s3.put_object(Bucket=bucket, Key="run/served.tsv", Body=f"{served_list.HEADER}\n{BLOB}\tMedium\t2\n".encode())
    settings = Settings(tenants=TENANTS, table_prefix="serena-qa", buckets={"pahma": bucket}, _env_file=None)
    add_blob(store, "pahma", BLOB, MEDIA)
    real = httpx.Client
    monkeypatch.setattr(cache_fill, "get_settings", lambda: settings)
    monkeypatch.setattr(cache_fill, "Store", lambda client, prefix: store)
    monkeypatch.setattr(cache_fill.httpx, "Client", lambda **kw: real(transport=httpx.MockTransport(other), **kw))
    assert cache_fill.main(["--museum", "pahma", "--list", "run/served.tsv", "--source", SOURCE]) == 0
    assert "stored 1" in capsys.readouterr().out
    cached = s3.get_object(Bucket=bucket, Key="run/cached.tsv")["Body"].read().decode()
    assert cached == f"blob_csid\tsize\n{BLOB}\tMedium\n"
