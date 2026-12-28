from typing import Any

import pytest
from pydantic import ValidationError

from serena import museum

ALL = ("Thumbnail", "Small", "Medium", "FullHD", "OriginalJpeg")


def test_every_museum_has_a_file() -> None:
    assert museum.available() == ["bampfa", "botgarden", "cinefiles", "pahma", "ucjeps"]


@pytest.mark.parametrize(
    ("key", "derivatives", "original"),
    [  # design: URLs, each museum's list of derivatives (decided October 9, 2026)
        ("bampfa", ("Thumbnail", "Medium"), False),
        ("botgarden", ("Thumbnail", "Medium", "OriginalJpeg"), False),
        ("cinefiles", ALL, True),
        ("pahma", ALL, True),
        ("ucjeps", ALL, True),
    ],
)
def test_derivatives_match_the_design(key: str, derivatives: tuple[str, ...], original: bool) -> None:
    config = museum.load(key)
    assert config.key == key
    assert config.derivatives == derivatives
    assert config.original is original


def test_only_pahma_has_a_placeholder_image() -> None:
    blobs = {key: museum.load(key).placeholder_blob_csid for key in museum.available()}
    assert blobs == {"bampfa": None, "botgarden": None, "cinefiles": None, "pahma": "59a733dd-d641-4e1a-8552",
                     "ucjeps": None}


def test_media_look_up_shows_each_museums_public_display_field() -> None:
    shown = {key: [(f.part, f.field) for f in museum.load(key).lookup_fields] for key in museum.available()}
    assert shown == {"bampfa": [("media_bampfa", "websiteDisplayLevel")],
                     "botgarden": [("media_botgarden", "postToPublic")],
                     "cinefiles": [],  # its access code is on the Object record
                     "pahma": [("media_pahma", "approvedForWeb")],
                     "ucjeps": [("media_ucjeps", "postToPublic")]}


@pytest.mark.parametrize("key", ["bampfa", "botgarden", "cinefiles", "pahma", "ucjeps"])
def test_starting_settings(key: str) -> None:
    settings = museum.load(key).settings
    assert settings.watchdog_deadline == "08:00"
    assert settings.etl_poll_interval_seconds == 15
    assert settings.etl_step_timeout_seconds == (3600 if key == "ucjeps" else 1800)  # MON-136: its long list
    assert settings.delta_threshold_percent == 5
    assert settings.size_limit_mb == {"image": 500, "card": 500, "3D": 1024, "audio": 500,
                                      "pdf": 250 if key == "cinefiles" else 200}  # MON-136: one is 234 MB


def test_load_all_takes_the_deployments_museums() -> None:
    loaded = museum.load_all({"ucjeps": "https://u.test", "pahma": "https://p.test"})
    assert list(loaded) == ["pahma", "ucjeps"]


def test_a_museum_without_a_file_fails() -> None:
    with pytest.raises(ValueError, match="no configuration"):
        museum.load_all({"nowhere": "https://n.test"})


def _config(**changes: Any) -> dict[str, Any]:
    config: dict[str, Any] = {
        "key": "test", "name": "Test", "derivatives": ["Thumbnail"], "original": False,
        "settings": {"watchdog_deadline": "08:00", "etl_poll_interval_seconds": 15, "etl_step_timeout_seconds": 1800,
                     "delta_threshold_percent": 5, "size_limit_mb": {"image": 1, "card": 1, "3D": 1, "pdf": 1,
                                                                                          "audio": 1}},
    }
    config.update(changes)
    return config


@pytest.mark.parametrize(
    ("changes", "message"),
    [
        ({"derivatives": ["Thumbnial"]}, "unknown derivatives"),
        ({"derivatives": []}, "at least one"),
        ({"derivatives": ["Thumbnail", "Thumbnail"]}, "twice"),
        ({"placeholder_blob_csid": "not/a/csid"}, "isn't a CSID"),
        ({"key": "PAHMA"}, "lower-case"),
        ({"surprise": 1}, "Extra inputs"),
    ],
)
def test_bad_configuration_fails(changes: dict[str, Any], message: str) -> None:
    with pytest.raises(ValidationError, match=message):
        museum.Museum.model_validate(_config(**changes))


@pytest.mark.parametrize(
    ("settings", "message"),
    [
        ({"watchdog_deadline": "8am"}, "HH:MM"),
        ({"watchdog_deadline": "24:00"}, "HH:MM"),
        ({"delta_threshold_percent": 0}, "greater than or equal to 0.1"),
        ({"delta_threshold_percent": 101}, "less than or equal to 100"),
        ({"etl_poll_interval_seconds": 4}, "greater than or equal to 5"),
        ({"etl_step_timeout_seconds": 7201}, "less than or equal to 7200"),
        ({"size_limit_mb": {"image": 1, "card": 1, "3D": 1, "audio": 1}}, "pdf"),
        ({"size_limit_mb": {"image": 1, "card": 1, "3D": 1, "pdf": 1}}, "audio"),
        ({"size_limit_mb": {"image": 0, "card": 1, "3D": 1, "pdf": 1, "audio": 1}}, "1 to 2,048 MB"),
        ({"size_limit_mb": {"image": 2049, "card": 1, "3D": 1, "pdf": 1, "audio": 1}}, "1 to 2,048 MB"),
        ({"audit_retention_days": 30}, "must be one of 90, 183"),
    ],
)
def test_bad_settings_fail(settings: dict[str, Any], message: str) -> None:
    config = _config()
    config["settings"] = {**config["settings"], **settings}
    with pytest.raises(ValidationError, match=message):
        museum.Museum.model_validate(config)
