import pytest

from serena.csid import is_csid


@pytest.mark.parametrize(
    "value",
    [
        "59a733dd-d641-4e1a-8552",  # 23 characters, as the services API makes: PAHMA's placeholder image
        "0f1e2d3c-4b5a-6978-8a9b-0c1d2e3f4a5b",  # 36 characters, a whole UUID, as an import makes (synthetic)
        "00000000-0000-0000-0000",  # the version 4 digits aren't required
        "00000000-0000-0000-0000-000000000000",
    ],
)
def test_accepted(value: str) -> None:
    assert is_csid(value)


@pytest.mark.parametrize(
    "value",
    [
        "",
        "a",
        "A" * 64,
        "1-55479",  # identification numbers (MON-116: the recall form tells them from CSIDs)
        "414498",
        "SERENA-TEST-045",
        "59A733DD-D641-4E1A-8552",  # uppercase: a different document
        "59a733dd-d641-4e1a-855",  # a group too short
        "59a733dd-d641-4e1a-85522",  # or too long
        "59a733dd-d641-4e1a",  # three groups
        "0f1e2d3c-4b5a-6978-8a9b-0c1d2e3f4a5",  # a last group of 11
        "0f1e2d3c-4b5a-6978-8a9b-0c1d2e3f4a5b-0",
        "59a733dd-d641-4e1a-855g",  # not hexadecimal
        "59a733ddd6414e1a8552",  # no hyphens
        "59a733dd-d641-4e1a-8552\n",
        " 59a733dd-d641-4e1a-8552",
        "../etc",
        "abc/def",
        "abc%2Fdef",
        "café",
    ],
)
def test_refused(value: str) -> None:
    assert not is_csid(value)
