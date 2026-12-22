import gzip
import io

import pytest
from csids import csid

from serena import museum
from serena import servable_list_check as checking
from serena.servable_list import HEADER, Row

PAHMA = museum.load("pahma")  # its placeholder image: 59a733dd-d641-4e1a-8552
UCJEPS = museum.load("ucjeps")  # no placeholder image


def gz(text: str | bytes) -> io.BytesIO:
    return io.BytesIO(gzip.compress(text.encode() if isinstance(text, str) else text))


def rows(n: int, kind: str = "image") -> str:
    return "".join(f"{csid(f'blob-{i}')}\t{csid(f'media-{i}')}\t{kind}\tpublic\n" for i in range(n))


def previous(n: int) -> dict[str, Row]:
    return {csid(f"blob-{i}"): Row(csid(f"media-{i}"), "image", "public") for i in range(n)}


def test_a_good_file_passes() -> None:
    result = checking.check(UCJEPS, gz(HEADER + "\n" + rows(100)), previous(100), 5)
    assert result.passed
    assert (result.rows, result.added, result.removed, result.changed, result.delta_percent) == (100, 0, 0, 0, 0)
    assert result.summary()["result"] == "passed"


def test_no_final_newline() -> None:
    assert checking.check(UCJEPS, gz(HEADER + "\n" + rows(3).rstrip("\n")), previous(3), 5).passed


@pytest.mark.parametrize(("body", "field", "problem"), [
    ("blob\tmedia\tkind\taccess\n" + rows(1), "header", "must be"),
    (HEADER + "\nb1\tm1\timage\n", "line", "3 fields"),
    (HEADER + "\nb1\tm1\timage\tpublic\textra\n", "line", "5 fields"),
    (HEADER + "\nnot/a/csid\tm1\timage\tpublic\n", "blob_csid", "isn't a CSID"),
    (HEADER + "\nb1\tm.1\timage\tpublic\n", "media_csid", "isn't a CSID"),
    (HEADER + "\nb1\t\timage\tpublic\n", "media_csid", "is empty"),
    (HEADER + "\nb1\tm1\tmovie\tpublic\n", "kind", "isn't image"),
    (HEADER + "\nb1\tm1\timage\tsecret\n", "access", "isn't public"),
    (HEADER + "\nb1\tm1\timage\tpublic\nb1\tm2\timage\tpublic\n", "blob_csid", "listed twice"),
    (HEADER + "\r\nb1\tm1\timage\tpublic\r\n", "line", "ends in CR"),
    ("", "header", "missing"),
])
def test_problems_fail_the_check(body: str, field: str, problem: str) -> None:
    result = checking.check(UCJEPS, gz(body), None, 5)
    assert not result.passed
    assert any(p.field == field and problem in p.problem for p in result.errors), result.errors


def test_not_utf8() -> None:
    result = checking.check(UCJEPS, gz(HEADER.encode() + b"\nb1\tm\xff\timage\tpublic\n"), None, 5)
    assert [(p.line, p.field) for p in result.errors] == [(2, "line")]


def test_problems_name_lines_and_fields_never_values() -> None:
    result = checking.check(UCJEPS, gz(HEADER + "\nsecret-value\t\tmovie\tpublic\n"), None, 5)
    assert all("secret-value" not in p.problem for p in result.errors)
    assert {p.line for p in result.errors} == {2}


def test_only_the_first_20_problems_are_listed_but_all_are_counted() -> None:
    body = HEADER + "\n" + "".join(f"{csid(f'b{i}')}\t{csid(f'm{i}')}\tmovie\tpublic\n" for i in range(50))
    result = checking.check(UCJEPS, gz(body), None, 5)
    assert (result.error_count, len(result.errors)) == (50, 20)


def test_restricted_and_audio_rows_are_allowed() -> None:
    kinds = [("pdf", "restricted"), ("audio", "public"), ("3D", "public"), ("card", "public")]
    body = HEADER + "\n" + "".join(f"{csid(f'b{i}')}\t{csid(f'm{i}')}\t{kind}\t{access}\n"
                                  for i, (kind, access) in enumerate(kinds))
    assert checking.check(UCJEPS, gz(body), None, 5).passed


def test_the_placeholder_image_may_have_no_media_csid() -> None:
    body = HEADER + "\n59a733dd-d641-4e1a-8552\t\timage\tpublic\n" + rows(1)
    result = checking.check(PAHMA, gz(body), None, 5)
    assert result.passed
    assert not any("placeholder" in w for w in result.warnings)


def test_warnings() -> None:
    body = HEADER + f"\n{csid('b1')}\t{csid('shared')}\timage\tpublic\n{csid('b2')}\t{csid('shared')}\timage\tpublic\n"
    result = checking.check(PAHMA, gz(body), None, 5)
    assert result.passed  # warnings don't fail it
    assert "the museum's placeholder image isn't listed" in result.warnings
    assert "1 Media CSID is listed for several Blobs" in result.warnings


def test_first_servability_update_has_no_threshold() -> None:
    result = checking.check(UCJEPS, gz(HEADER + "\n" + rows(1000)), None, 5)
    assert result.passed
    assert result.previous_rows is None and result.delta_percent is None
    assert "first ETL list update: the delta threshold doesn't apply" in result.warnings
    assert checking.check(UCJEPS, gz(HEADER + "\n" + rows(10)), {}, 5).passed  # an empty last file: the same


def test_the_threshold_is_a_share_of_the_last_updated_rows() -> None:
    last = previous(100)
    five = HEADER + "\n" + rows(95) + "".join(f"new-{i}\tm\timage\tpublic\n" for i in range(0))
    result = checking.check(UCJEPS, gz(five), last, 5)  # 5 removed of 100: 5%, not more than 5%
    assert result.passed and (result.removed, result.delta_percent) == (5, 5.0)
    six = HEADER + "\n" + rows(94)
    result = checking.check(UCJEPS, gz(six), last, 5)
    assert not result.passed
    assert result.delta_percent == 6.0
    assert result.errors[-1].field == "file" and "threshold is 5" in result.errors[-1].problem


def test_changed_rows_count() -> None:
    body = (HEADER + "\n" + rows(98) + f"{csid('blob-98')}\t{csid('other')}\timage\tpublic\n"
            + f"{csid('blob-99')}\t{csid('media-99')}\tcard\tpublic\n")
    result = checking.check(UCJEPS, gz(body), previous(100), 5)
    assert (result.added, result.removed, result.changed) == (0, 0, 2)
