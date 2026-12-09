"""Checklist section 63, the steps that change PAHMA's settings: step 1, the image size limit (T109, put back
however the test ends), step 14, the placeholder image (T122, left on record 033 as the checklist leaves it; the
next run first puts it back to not set), and step 27, the audio size limit (T150, put back however it ends). They run
after the look-only tests (FILE_ORDER).

A setting reaches every web task within settings_cache_seconds (60 s by default; the task that saved it at once), so
each test waits that out after a change before asking: a request answered by a task with the old limit would fetch and
store 008's original, and step 1 could never run again. That happened by hand to 054 on December 8, 2026 (requested
23 seconds after the audio limit's change, and served), so step 27 needs a WAV never requested."""
from __future__ import annotations

import time
from typing import Any

import pytest

from serenade.qa import progress
from serenade.qa.conftest import Note
from serenade.qa.harness import PLACEHOLDER_BLOB, Admin, Log, Serena
from serenade.qa.records import PREFIX, made, record

SETTLE = 65  # seconds: settings_cache_seconds (60) and a little more
LIMIT = "size_limit_mb.image"
AUDIO_LIMIT = "size_limit_mb.audio"
AUDIO_LIMIT_MB = 10
PLACEHOLDER = "placeholder_media_csid"


def audited(admin: Admin, target: str, reason: str) -> bool:
    """Whether the audit log has the settings change with this reason."""
    def matches(entry: dict[str, Any]) -> bool:
        return (entry.get("action") == "settings_change" and entry.get("target") == target
                and entry.get("details", {}).get("reason") == reason)
    return any(matches(e) for e in admin.audit())


def test_t109_over_the_size_limit(serena: Serena, admin: Admin, log: Log, note: Note) -> None:
    """Section 63 step 1: with PAHMA's image size limit at 100 MB, 008's original (about 130 MB) gets the unavailable
    image, too_large, while its Medium is served; the limit is put back, and the audit log has both changes. How long
    the refusal took is noted (about a second when PAHMA QA sends a Content-Length, as it did for 059's original on
    December 8, 2026; otherwise Serena reads up to the limit first)."""
    rec = record(8)
    if admin.stored(rec.blob).get("original"):
        pytest.fail("008's original is stored, so a request no longer fetches it: step 1 needs another large TIFF "
                    "never requested (make-test-media.py --renew 8, listed after the next ETL run)")
    stamp = time.strftime("%Y-%m-%d %H:%M")
    lower, back = f"serenade T109 {stamp}: section 63 step 1", f"serenade T109 {stamp}: put back"
    before = admin.setting(LIMIT)
    admin.change(LIMIT, 100, lower)
    try:
        progress.wait(SETTLE, "the setting reaching every web task")
        original = serena.send(serena.blob(rec.blob))
        medium = serena.send(serena.blob(rec.blob, "Medium"))
    finally:
        admin.put_back(LIMIT, before, back)
    note(f"step 1: 008's original was refused in {original.seconds:.1f} s")
    log.catch_up([original, medium])
    serena.unavailable(original)
    assert log.reason(original) == "too_large", log.reason(original)
    serena.served(medium)
    assert admin.setting(LIMIT)["value"] == before["value"], "the limit isn't back"
    assert audited(admin, LIMIT, lower) and audited(admin, LIMIT, back), "the audit log lacks a change"


def test_t122_the_placeholder_image(serena: Serena, admin: Admin, log: Log) -> None:
    """Section 63 step 14: with no Media record named, the placeholder image's Medium and Thumbnail get the generic
    placeholder picture, placeholder_not_set. Settings, Placeholder image: 033's Media record, with a reason; the save
    warns that 033's Blob isn't the configured placeholder Blob, and the audit log has it. Both again: served, 033's
    picture (the same S3 name as 033's own Medium). Left on 033, as the checklist does (step 25 puts it back); a run
    that finds it on 033 sets it back to not set first. Whether the alert stays away is checked after the next ETL
    run (T132)."""
    ours = record(33)
    before = admin.setting(PLACEHOLDER)
    if before["value"] and before["value"] != ours.media:
        pytest.fail("PAHMA's placeholder image names a Media record that isn't SERENA-TEST-033: not this test's to "
                    "change")
    stamp = time.strftime("%Y-%m-%d %H:%M")
    if before["value"]:
        admin.use_default(PLACEHOLDER, f"serenade T122 {stamp}: not set again, for section 63 step 14")
        progress.wait(SETTLE, "the setting reaching every web task")
    not_set = [serena.send(serena.blob(PLACEHOLDER_BLOB, size)) for size in ("Medium", "Thumbnail")]
    reason = f"serenade T122 {stamp}: section 63 step 14, SERENA-TEST-033"
    answer = admin.change(PLACEHOLDER, ours.media, reason)
    assert "isn't the one the ETL lists" in str(answer.get("warning", "")), f"no warning: {answer.get('warning')}"
    progress.wait(SETTLE, "the setting reaching every web task")
    now_set = [serena.send(serena.blob(PLACEHOLDER_BLOB, size)) for size in ("Medium", "Thumbnail")]
    own = serena.send(serena.blob(ours.blob, "Medium"))
    log.catch_up([*not_set, *now_set, own])
    for sent in not_set:
        serena.generic_placeholder(sent)
        assert log.reason(sent) == "placeholder_not_set", f"{sent.path}: {log.reason(sent)}"
    names = [serena.served(sent) for sent in now_set]
    assert names[0] == serena.served(own), "the placeholder's Medium isn't 033's picture"
    assert audited(admin, PLACEHOLDER, reason), "the audit log lacks the change"


def test_t150_audio_over_the_size_limit(serena: Serena, admin: Admin, log: Log, note: Note) -> None:
    """Section 63 step 27: with PAHMA's audio size limit at 10 MB, a WAV over 10 MB whose original isn't stored yet
    gets the unavailable image, too_large; the limit is put back, and the audit log has both changes. It uses 054
    (about 15 MB) while its original isn't stored, otherwise 061 (MON-67), and skips if neither can be refused."""
    usable = []
    for n in (54, 61):
        rec = made().get(f"{PREFIX}{n:03d}")
        if rec is None or not rec.file.is_file() or rec.file.stat().st_size <= AUDIO_LIMIT_MB * 1024 * 1024:
            continue
        try:
            item = admin.item(rec.blob)
        except AssertionError:
            continue
        stored = any(s["size"] == "original" and s.get("stored") is not None for s in item.get("sizes", []))
        if item.get("kind") == "audio" and not stored:
            usable.append(rec)
    if not usable:
        pytest.skip("no listed WAV over 10 MB whose original isn't stored: 054's was stored on December 8, 2026, and "
                    "061 (MON-67) isn't made or listed yet")
    rec = usable[0]
    stamp = time.strftime("%Y-%m-%d %H:%M")
    lower, back = f"serenade T150 {stamp}: section 63 step 27", f"serenade T150 {stamp}: put back"
    before = admin.setting(AUDIO_LIMIT)
    admin.change(AUDIO_LIMIT, AUDIO_LIMIT_MB, lower)
    try:
        progress.wait(SETTLE, "the setting reaching every web task")
        original = serena.send(serena.blob(rec.blob))
    finally:
        admin.put_back(AUDIO_LIMIT, before, back)
    note(f"step 27: {rec.idn[len(PREFIX):]}'s original was refused in {original.seconds:.1f} s")
    log.catch_up([original])
    serena.unavailable(original)
    assert log.reason(original) == "too_large", log.reason(original)
    assert admin.setting(AUDIO_LIMIT)["value"] == before["value"], "the audio limit isn't back"
    assert audited(admin, AUDIO_LIMIT, lower) and audited(admin, AUDIO_LIMIT, back), "the audit log lacks a change"
