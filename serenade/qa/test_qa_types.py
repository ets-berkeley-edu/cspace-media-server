"""Checklist section 63, records 052 to 060, from the MIME types of PAHMA production's Blobs (December 8, 2026): steps
26 and 28 to 31 (T149, T151 to T154), which only look. Step 27, the audio size limit, changes a setting: T150 in
test_qa_settings.py, which runs after this file, so nothing here requests 054.

Like test_qa_look.py, they hold on every run: a first request is expected to miss only for a size Serena hasn't stored
yet. Each step skips, saying why, while its records aren't in make-test-media.py's CSVs or aren't listed yet (made
after the last ETL run Serena applied). The outcomes were pinned by hand on December 8, 2026: CollectionSpace answers
every size of 057 and 059 with the original, and 060's Medium with its generic document icon, which Serena serves
(design: Image fetch, What CollectionSpace answers for a size)."""
from __future__ import annotations

import pytest

from serenade.qa.conftest import Note
from serenade.qa.harness import Admin, Log, Serena
from serenade.qa.records import PREFIX, Record, made, sha256
from serenade.qa.steps import Step, send_all

LOAD_BALANCER = 300  # seconds: the load balancer's idle timeout, the longest a first request can wait (design)
KINDS = {52: "audio", 53: "audio", 55: "image", 56: "image", 57: "card", 58: "card", 59: "image", 60: "card"}


@pytest.fixture(scope="module")
def phase(serena: Serena, admin: Admin, log: Log) -> dict[int, Step]:
    def listed(step: Step, numbers: tuple[int, ...]) -> list[Record]:
        """The records, if each was made and Serena lists it; otherwise none, and the step skips, saying why."""
        recs = []
        for n in numbers:
            idn = f"{PREFIX}{n:03d}"
            rec = made().get(idn)
            if rec is None:
                step.facts["skip"] = f"{idn} isn't in make-test-media.py's out/ CSVs: make it first"
                return []
            kind = admin.item(rec.blob)["kind"]
            if kind is None:
                step.facts["skip"] = f"{idn} isn't listed yet (made after the last ETL run Serena applied?)"
                return []
            step.facts[f"{n} kind"] = kind
            recs.append(rec)
        return recs

    def twice(step: Step, rec: Record, size: str | None, timeout: float = 60) -> None:
        name = size or "original"
        step.facts[f"{rec.number} {name} stored"] = admin.stored(rec.blob).get(name, False)
        for k in (1, 2):
            step.ask(serena, f"{rec.number} {name} {k}", serena.blob(rec.blob, size), rec.blob, size, timeout)

    def step26(step: Step) -> None:
        for rec in listed(step, (52, 53)):
            twice(step, rec, None)
            step.ask(serena, f"{rec.number} Medium", serena.blob(rec.blob, "Medium"), rec.blob, "Medium")

    def step28(step: Step) -> None:
        for rec in listed(step, (55,)):
            step.ask(serena, "55 original", serena.blob(rec.blob), rec.blob, None)
            step.ask(serena, "55 Medium", serena.blob(rec.blob, "Medium"), rec.blob, "Medium")

    def step29(step: Step) -> None:
        for rec in listed(step, (56, 57, 58)):
            twice(step, rec, None)
            twice(step, rec, "Medium")

    def step30(step: Step) -> None:
        for rec in listed(step, (59,)):
            twice(step, rec, None, timeout=LOAD_BALANCER + 30)  # the first may fetch about 362 MB
            twice(step, rec, "Medium", timeout=LOAD_BALANCER + 30)

    def step31(step: Step) -> None:
        for rec in listed(step, (60,)):
            step.ask(serena, "60 original", serena.blob(rec.blob), rec.blob, None)
            step.ask(serena, "60 Medium", serena.blob(rec.blob, "Medium"), rec.blob, "Medium")

    # 059 last: its first request may take minutes.
    return send_all([(26, step26), (28, step28), (29, step29), (31, step31), (30, step30)], serena, log)


def ready(phase: dict[int, Step], number: int, records: tuple[int, ...]) -> Step:
    """The step, for its test: skipped while its records aren't made or listed; each listed as the plan says."""
    step = phase[number].checked()
    if "skip" in step.facts:
        pytest.skip(step.facts["skip"])
    for n in records:
        assert step.facts[f"{n} kind"] == KINDS[n], f"{n:03d} is listed as {step.facts[f'{n} kind']}, not {KINDS[n]}"
    return step


def served_twice(step: Step, serena: Serena, log: Log, n: int, size: str | None) -> str:
    """The first request served (a miss only if the size wasn't stored before), the second a hit on the same file."""
    name = size or "original"
    first, second = step[f"{n} {name} 1"], step[f"{n} {name} 2"]
    s3 = serena.served(first)
    expected = "hit" if step.facts[f"{n} {name} stored"] else "miss"
    assert log.cache(first) == expected, f"{n:03d} {name}: {log.cache(first)}, expected {expected}"
    assert serena.served(second) == s3, f"{n:03d} {name}: the second request names another file"
    assert log.cache(second) == "hit", f"{n:03d} {name}: the second request wasn't a hit"
    return s3


def own_file(n: int) -> str:
    """The SHA-256 of the file make-test-media.py uploaded for the record: its original's S3 name."""
    return sha256(made()[f"{PREFIX}{n:03d}"].file)


# ---- the tests, in the checklist's order of steps ---------------------------------------------------------------

def test_t149_aac_audio(phase: dict[int, Step], serena: Serena, log: Log) -> None:
    """Section 63 step 26: 052 (.aac) and 053 (.m4a sent as audio/aac), listed as audio: each original twice, served,
    a miss (if not stored yet) then a hit, its S3 name the uploaded file's SHA-256; Medium: no_derivatives_for_kind,
    with no fetch from CollectionSpace."""
    step = ready(phase, 26, (52, 53))
    for n in (52, 53):
        assert served_twice(step, serena, log, n, None) == own_file(n), f"{n:03d}'s original isn't the uploaded file"
        medium = step[f"{n} Medium"]
        serena.unavailable(medium)
        assert log.reason(medium) == "no_derivatives_for_kind", f"{n:03d} Medium: {log.reason(medium)}"
        assert not log.fetches(made()[f"{PREFIX}{n:03d}"].blob, "Medium"), f"{n:03d} Medium: fetched"


def test_t151_an_empty_file(phase: dict[int, Step], serena: Serena, log: Log) -> None:
    """Section 63 step 28: 055, a 0-byte upload stored as image/jpeg: the original not_decodable (CollectionSpace
    answers 200 with no bytes), Medium no_file (it answers 404: no Medium was made). Pinned December 8, 2026."""
    step = ready(phase, 28, (55,))
    for label, reason in (("55 original", "not_decodable"), ("55 Medium", "no_file")):
        serena.unavailable(step[label])
        assert log.reason(step[label]) == reason, f"{label}: {log.reason(step[label])}, expected {reason}"


def test_t152_names_and_types_cspace_doesnt_use(phase: dict[int, Step], serena: Serena, log: Log) -> None:
    """Section 63 step 29: 056 (a JPEG named with no extension), 057 (a JPEG card named .cr3 and sent as
    application/octet-stream) and 058 (a GIF card): the original and Medium served, each twice. 056's and 058's Medium
    are files of their own; 057's Medium is its original, since CollectionSpace made no derivatives for it (pinned
    December 8, 2026)."""
    step = ready(phase, 29, (56, 57, 58))
    for n in (56, 57, 58):
        original = served_twice(step, serena, log, n, None)
        assert original == own_file(n), f"{n:03d}'s original isn't the uploaded file"
        medium = served_twice(step, serena, log, n, "Medium")
        if n == 57:
            assert medium == original, "057's Medium is no longer its original: CollectionSpace made derivatives"
        else:
            assert medium != original, f"{n:03d}'s Medium is its original"


def test_t153_a_jpeg_as_large_as_productions_largest(phase: dict[int, Step], serena: Serena, log: Log,
                                                     note: Note) -> None:
    """Section 63 step 30: 059, a JPEG of about 362 MB: its original served within the load balancer's 300 seconds
    (the time is noted; December 8, 2026: 9.2 s), then a hit; Medium served, and it's the original too, since
    CollectionSpace made no derivatives for so large a JPEG (pinned December 8, 2026)."""
    step = ready(phase, 30, (59,))
    first = step["59 original 1"]
    original = served_twice(step, serena, log, 59, None)
    assert original == own_file(59), "059's original isn't the uploaded file"
    if step.facts["59 original stored"]:
        note(f"step 30: 059's original was already stored, so its first request wasn't timed ({first.seconds:.1f} s)")
    else:
        note(f"step 30: 059's original, fetched and stored, in {first.seconds:.1f} s")
        assert first.seconds < LOAD_BALANCER, f"059's first request took {first.seconds:.0f} s"
    medium = served_twice(step, serena, log, 59, "Medium")
    assert medium == original, "059's Medium is no longer its original: CollectionSpace made derivatives"


def test_t154_a_file_cspace_cant_identify(phase: dict[int, Step], serena: Serena, log: Log) -> None:
    """Section 63 step 31: 060, a card of random bytes stored as application/octet-stream: the original
    wrong_content_type; Medium served, CollectionSpace's generic document icon (pinned December 8, 2026)."""
    step = ready(phase, 31, (60,))
    serena.unavailable(step["60 original"])
    assert log.reason(step["60 original"]) == "wrong_content_type", log.reason(step["60 original"])
    serena.served(step["60 Medium"])
    assert log.reason(step["60 Medium"]) == "served", log.reason(step["60 Medium"])
