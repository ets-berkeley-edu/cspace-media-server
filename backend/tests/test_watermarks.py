"""Watermarked copies (design: Watermarks; MON-44, MON-52), with the Botanical Garden's settings."""
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
import pyvips
from conftest import add_blob, recall
from fakecspace import samples
from fakecspace.app import stores
from fastapi.testclient import TestClient
from pydantic import ValidationError
from test_fetch import (  # noqa: F401  (fixtures)
    BLOB,
    MEDIA,
    app,
    client,
    fetch_dir,
    path,
    recorder,
    reset_fake,
    unavailable,
)

from serena import cache_index, fetch_failures, lookup, museum, tables, watermark
from serena.store import Store
from serena.unserved import MemoryRecorder, Reason

GARDEN = museum.load("botgarden")
assert GARDEN.watermark is not None
MARK = GARDEN.watermark
SIZES = MARK.sizes


def picture(width: int, height: int, value: int = 60, bands: int = 3) -> pyvips.Image:
    plain = pyvips.Image.black(width, height, bands=bands).linear(1, value).cast("uchar")
    return plain.copy(interpretation="srgb" if bands >= 3 else "b-w")


def made(tmp_path: Path, image: pyvips.Image, settings: watermark.Watermark = MARK,
         suffix: str = ".png") -> pyvips.Image:
    source, out = tmp_path / f"in{suffix}", tmp_path / "out.jpg"
    image.write_to_file(str(source))
    assert watermark.make(str(source), str(out), settings) == "image/jpeg"
    result = pyvips.Image.new_from_file(str(out))
    assert result.get("vips-loader").startswith("jpegload")
    return result


def marked_box(image: pyvips.Image, value: int = 60) -> tuple[int, int, int, int]:
    """Where a plain picture was changed: left, top, width, height."""
    return tuple(image[0].median(3).find_trim(threshold=15, background=[value]))


def garden_copies(store: Store) -> list[str]:
    items = store.client.scan(TableName=store.table(tables.CACHE_INDEX))["Items"]
    return sorted(item["pk"]["S"] for item in items)


# --- how a copy looks

@pytest.mark.parametrize(("width", "height"), [(1000, 600), (600, 1000), (800, 800), (100, 75)])
def test_the_watermark_is_top_left_a_quarter_of_the_longer_side(tmp_path: Path, width: int, height: int) -> None:
    result = made(tmp_path, picture(width, height))
    assert (result.width, result.height) == (width, height)
    left, top, wide, high = marked_box(result)
    quarter = max(width, height) / 4
    assert wide > 0 and high > 0
    assert left + wide <= quarter * 1.05 and top + high <= quarter * 1.05


@pytest.mark.parametrize(("position", "right", "low"), [
    ("top-left", False, False), ("top-right", True, False), ("bottom-left", False, True), ("bottom-right", True, True)])
def test_the_other_corners(tmp_path: Path, position: str, right: bool, low: bool) -> None:
    left, top, _, _ = marked_box(made(tmp_path, picture(800, 800), MARK.model_copy(update={"position": position})))
    assert (left > 400, top > 400) == (right, low)


def test_the_watermark_lets_the_picture_show_through(tmp_path: Path) -> None:
    """Half transparent: white over 60 is at most about 158, not 255."""
    result = made(tmp_path, picture(1000, 1000))
    assert 140 < result[0].max() < 185


def test_the_watermark_is_never_larger_than_the_picture(tmp_path: Path) -> None:
    result = made(tmp_path, picture(1000, 20))
    assert (result.width, result.height) == (1000, 20)


@pytest.mark.parametrize("bands", [1, 4])
def test_grey_and_transparent_pictures(tmp_path: Path, bands: int) -> None:
    result = made(tmp_path, picture(400, 400, bands=bands))
    assert result.bands == 3 and marked_box(result, 60 if bands == 1 else round(255 - 60 * 195 / 255))[2] > 0


def test_a_picture_stored_sideways_is_turned_first(tmp_path: Path) -> None:
    image = picture(800, 400).copy()
    image.set_type(pyvips.GValue.gint_type, "orientation", 6)
    result = made(tmp_path, image, suffix=".jpg")
    assert (result.width, result.height) == (400, 800)
    assert result.get_typeof("orientation") == 0 or result.get("orientation") == 1
    left, top, _, _ = marked_box(result)
    assert left < 200 and top < 200


# --- the fingerprint and the settings

def test_every_setting_that_changes_the_look_changes_the_fingerprint(monkeypatch: pytest.MonkeyPatch) -> None:
    changes: list[dict[str, Any]] = [{"transparency": 0.4}, {"size": 0.3}, {"position": "center"}, {"jpeg_quality": 80}]
    prints = {MARK.model_copy(update=change).fingerprint for change in changes}
    assert len(prints | {MARK.fingerprint}) == 5
    assert MARK.model_copy(update={"sizes": ("Medium",)}).fingerprint == MARK.fingerprint
    before = MARK.fingerprint
    monkeypatch.setattr(watermark, "DRAWING", 2)
    drawing = MARK.fingerprint
    monkeypatch.setattr(watermark, "_image_sha256", lambda name: "0" * 64)  # the same name, another image
    assert len({before, drawing, MARK.fingerprint}) == 3


def test_only_the_garden_watermarks() -> None:
    assert [key for key in museum.available() if museum.load(key).watermark] == ["botgarden"]
    assert set(SIZES) == set(GARDEN.derivatives) and not GARDEN.original  # nothing is served without it
    assert museum.load("pahma").copy_of("Medium") == "Medium"
    assert GARDEN.copy_of("Medium") == f"Medium#wm-{MARK.fingerprint}"


@pytest.mark.parametrize("change", [
    {"image": "missing.png"}, {"image": "../botgarden.yaml"}, {"transparency": 1}, {"size": 0}, {"position": "left"},
    {"sizes": ()}, {"sizes": ("FullHD",)}])
def test_a_wrong_setting_stops_the_app_from_starting(change: dict[str, Any]) -> None:
    config = GARDEN.model_dump()
    config["watermark"].update(change)
    with pytest.raises(ValidationError):
        museum.Museum.model_validate(config)


# --- served

@pytest.mark.parametrize("size", SIZES)
def test_only_the_watermarked_copy_is_stored_and_served(client: TestClient, store: Store, s3: Any,  # noqa: F811
                                                        fetch_dir: Path, size: str) -> None:  # noqa: F811
    add_blob(store, "botgarden", BLOB, MEDIA)
    clean = picture(400, 300).pngsave_buffer()
    stores["botgarden"].add(MEDIA).files[size] = (clean, "image/png")
    first = client.get(path("botgarden", size)).headers["location"]
    assert first.startswith("/local-cdn/botgarden/objects/")
    file = client.get(first)
    assert file.headers["content-type"] == "image/jpeg" and file.content != clean
    assert marked_box(pyvips.Image.new_from_buffer(file.content, ""))[2] > 50  # the watermark is there
    assert garden_copies(store) == [f"botgarden#{BLOB}#{size}#wm-{MARK.fingerprint}"]
    objects = s3.list_objects_v2(Bucket="b-botgarden")["Contents"]
    assert len(objects) == 1
    assert s3.get_object(Bucket="b-botgarden", Key=objects[0]["Key"])["Body"].read() == file.content
    assert list(fetch_dir.iterdir()) == []
    calls = len(stores["botgarden"].calls)
    assert client.get(path("botgarden", size)).headers["location"] == first  # a hit
    assert len(stores["botgarden"].calls) == calls


def test_an_unwatermarked_copy_already_stored_is_never_served(client: TestClient, store: Store,  # noqa: F811
                                                              s3: Any) -> None:
    """As when a museum starts to watermark a size it served before."""
    clean = samples.png(64, 64)
    s3.put_object(Bucket="b-botgarden", Key=f"objects/{'a' * 64}", Body=clean, ContentType="image/png")
    cache_index.record(store, "botgarden", BLOB, "Medium",
                       cache_index.Entry("a" * 64, "image/png", len(clean), cache_index.now_stamp()))
    add_blob(store, "botgarden", BLOB, MEDIA)
    stores["botgarden"].add(MEDIA)
    location = client.get(path("botgarden")).headers["location"]
    assert location.startswith("/local-cdn/") and "a" * 64 not in location


def test_a_changed_watermark_makes_new_copies(client: TestClient, app: Any, store: Store) -> None:  # noqa: F811
    add_blob(store, "botgarden", BLOB, MEDIA)
    stores["botgarden"].add(MEDIA)
    before = client.get(path("botgarden")).headers["location"].split("?")[0]
    changed = GARDEN.model_copy(update={"watermark": MARK.model_copy(update={"transparency": 0.1})})
    app.state.museums["botgarden"] = changed
    after = client.get(path("botgarden")).headers["location"].split("?")[0]
    assert after.startswith("/local-cdn/") and after != before
    app.state.museums["botgarden"] = GARDEN  # back again: the first copy is found, with no fetch
    calls = len(stores["botgarden"].calls)
    assert client.get(path("botgarden")).headers["location"].split("?")[0] == before
    assert len(stores["botgarden"].calls) == calls


def test_a_recall_covers_the_watermarked_copy(client: TestClient, store: Store,  # noqa: F811
                                              recorder: MemoryRecorder) -> None:  # noqa: F811
    add_blob(store, "botgarden", BLOB, MEDIA)
    stores["botgarden"].add(MEDIA)
    assert client.get(path("botgarden")).headers["location"].startswith("/local-cdn/")
    recall(store, "botgarden", MEDIA, BLOB)
    assert unavailable(client, recorder, path("botgarden"), "botgarden") == Reason.RECALLED
    store.delete_recall("botgarden", MEDIA)
    assert client.get(path("botgarden")).headers["location"].startswith("/local-cdn/")


def test_a_watermark_that_cant_be_made_fails_closed(client: TestClient, store: Store, s3: Any,  # noqa: F811
                                                    recorder: MemoryRecorder, fetch_dir: Path,  # noqa: F811
                                                    monkeypatch: pytest.MonkeyPatch) -> None:
    def fail(*args: Any) -> str:
        raise pyvips.Error("a test")

    monkeypatch.setattr(watermark, "make", fail)
    add_blob(store, "botgarden", BLOB, MEDIA)
    stores["botgarden"].add(MEDIA)
    assert unavailable(client, recorder, path("botgarden"), "botgarden") == Reason.WATERMARK_FAILED
    assert garden_copies(store) == [] and s3.list_objects_v2(Bucket="b-botgarden")["KeyCount"] == 0
    assert list(fetch_dir.iterdir()) == []
    calls = len(stores["botgarden"].calls)
    assert unavailable(client, recorder, path("botgarden"), "botgarden") == Reason.WATERMARK_FAILED  # remembered
    assert len(stores["botgarden"].calls) == calls


def test_media_look_up_shows_the_watermarked_copy(client: TestClient, app: Any, store: Store) -> None:  # noqa: F811
    add_blob(store, "botgarden", BLOB, MEDIA)
    stores["botgarden"].add(MEDIA)

    def size() -> dict[str, Any]:
        return lookup._size(GARDEN, BLOB, "Medium", store, datetime.now(UTC))

    assert size()["verdict"] == "served: would be fetched on the next request"
    client.get(path("botgarden"))
    assert size()["verdict"] == "served from the cached copy" and size()["stored"]["content_type"] == "image/jpeg"
    fetch_failures.record(store, "botgarden", BLOB, GARDEN.copy_of("Thumbnail"), Reason.NO_FILE,
                          datetime.now(UTC), 600)
    assert lookup._size(GARDEN, BLOB, "Thumbnail", store, datetime.now(UTC))["reason"] == "no_file"
