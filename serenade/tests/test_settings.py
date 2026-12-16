"""Settings, checks T29 to T35, T86, T156 and T157 of the test inventory (serena-test-inventory.xlsx;
docs/testing-checklist.md sections 15, 19, 21, 22, 29 and 89).

T29 to T34 use BAMPFA, the museum reserved for settings tests (the inventory's Data roles): each change is put back
("Use default"), so they leave BAMPFA as they found it, apart from its audit entries and alerts. T35, T156 and T157
choose PAHMA's placeholder image (a Media record, a Blob, an uploaded image) and put the default back at the end. They
run after the PAHMA look up and recall tests (conftest.py's FILE_ORDER): they change what a PAHMA request for the
placeholder image gets while they run."""
from __future__ import annotations

import struct
import zlib
from collections.abc import Iterator
from pathlib import Path

import pytest
from selenium.webdriver.common.by import By
from selenium.webdriver.remote.webdriver import WebDriver

from serenade.dataset import MUSEUM, unknown_csid
from serenade.pages.alerts_page import AlertsPage
from serenade.pages.audit_log_page import AuditLogPage
from serenade.pages.lookup_page import LookUpPage
from serenade.pages.page import by_id
from serenade.pages.settings_page import SettingsPage
from serenade.pages.sign_in_page import SignInPage
from serenade.stack import eventually, redirect_of

pytestmark = pytest.mark.usefixtures("built_dataset")

ADMIN = ("admin", "admin")  # the simulator's synthetic account: its password is its username
BAMPFA = "bampfa"
GIVE_A_REASON = "Give a reason first."
# BAMPFA's starting values (museums/bampfa.yaml), as the page shows them.
DEFAULTS = {
    "watchdog_deadline": "08:00", "etl_poll_interval_seconds": "15", "etl_step_timeout_seconds": "1800",
    "delta_threshold_percent": "5", "size_limit_mb.image": "500", "size_limit_mb.card": "500",
    "size_limit_mb.3D": "1024", "size_limit_mb.pdf": "200", "size_limit_mb.audio": "500",
    "audit_retention_days": "90 days",
    "placeholder_image": "none: the generic picture",
}
SIZE_LABELS = {
    "size_limit_mb.image": "Largest image file fetched (MB)",
    "size_limit_mb.card": "Largest catalog card file fetched (MB)",
    "size_limit_mb.3D": "Largest 3D model file fetched (MB)",
    "size_limit_mb.pdf": "Largest PDF file fetched (MB)",
    "size_limit_mb.audio": "Largest audio file fetched (MB)",
}
# PAHMA's placeholder image (museums/pahma.yaml) and the synthetic Media record the fake ETL adds for it
# (backend/devtools/fake_etl.py: PLACEHOLDER_MEDIA).
PLACEHOLDER_BLOB = "59a733dd-d641-4e1a-8552"
PLACEHOLDER_MEDIA = "9e8d7c6b-5a49-4382-9170-6f5e4d3c2b1a"
# A synthetic Blob no Media record holds, with no Small or FullHD (PLACEHOLDER_OLD_BLOB in fake_etl.py).
PLACEHOLDER_OLD_BLOB = "8d7c6b5a-4938-4271-8f6e"
PLACEHOLDER_PATH = f"/{MUSEUM}/imageserver/blobs/{PLACEHOLDER_BLOB}/derivatives/Medium/content"
PLACEHOLDER_SIZES = ("Thumbnail", "Small", "Medium", "FullHD")


def settings_page(driver: WebDriver, base_url: str, museum: str = BAMPFA) -> SettingsPage:
    SignInPage(driver, base_url).sign_in(museum.upper(), *ADMIN)
    SignInPage(driver, base_url).wait_for_url(f"/admin/{museum}")
    page = SettingsPage(driver, base_url)
    page.open_page(museum)
    return page


def test_t29_the_settings_page_and_its_default_values(driver: WebDriver, base_url: str) -> None:
    """Checklist section 15, step 1; section 22. The size limits name the kinds in words (pull request 56)."""
    page = settings_page(driver, base_url)
    assert page.text_of(page.TITLE) == "BAMPFA Settings"
    assert page.count(page.CARDS) == 6
    for name, value in DEFAULTS.items():
        label, shown, default = page.cells(name)
        assert (shown, default) == (value, "default value"), f"{name}: {shown!r}, {default!r}"
        if name in SIZE_LABELS:
            assert label == SIZE_LABELS[name]


def test_t30_a_value_out_of_bounds_is_refused(driver: WebDriver, base_url: str) -> None:
    """Checklist section 15, step 2; section 29 (D219). Said under the field, the dialog open; nothing changes."""
    page = settings_page(driver, base_url)
    page.change("etl_step_timeout_seconds", "10", "serenade T30: out of bounds")
    page.wait_for_text(page.VALUE_MESSAGES, "Give a whole number from 60 to 7,200.")
    assert page.focused_id() == "setting-value"
    page.click(page.CANCEL)
    page.wait_until_gone(page.SAVE)
    assert page.count(page.ERROR) == 0
    assert page.cells("etl_step_timeout_seconds")[1:] == ["1800", "default value"]


def test_t86_a_value_that_isnt_one_is_caught_on_save(driver: WebDriver, base_url: str) -> None:
    """Checklist section 29 (D219 to D221): a value that isn't a number or a time is said under the field, in words,
    and nothing is sent: no change, no audit entry."""
    page = settings_page(driver, base_url)
    for name, value, problem in (
        ("delta_threshold_percent", "5d", "Give a number from 0.1 to 100."),
        ("etl_poll_interval_seconds", "12.5", "Give a whole number from 5 to 300."),
        ("watchdog_deadline", "8am", "Give a time as HH:MM, from 00:00 to 23:59."),
    ):
        page.change(name, value, "serenade T86: not a value")
        page.wait_for_text(page.VALUE_MESSAGES, problem)
        assert page.focused_id() == "setting-value"
        page.click(page.CANCEL)
        page.wait_until_gone(page.SAVE)
        assert page.cells(name)[1:] == [DEFAULTS[name], "default value"]
    audit = AuditLogPage(driver, base_url)
    audit.open_page(BAMPFA)
    assert "serenade T86" not in audit.text_of(audit.TABLE)


def test_t31_changing_a_setting_and_using_the_default_again(driver: WebDriver, base_url: str) -> None:
    """Checklist section 15, steps 2 to 4. Put back as it was."""
    page = settings_page(driver, base_url)
    page.change("etl_step_timeout_seconds", "900", "serenade T31: a test change")
    page.wait_for_text(page.row("etl_step_timeout_seconds"), "changed; default value 1800")
    assert page.cells("etl_step_timeout_seconds")[1] == "900"
    audit = AuditLogPage(driver, base_url)
    audit.open_page(BAMPFA)
    entry = audit.cells(audit.entry("settings change", "serenade T31: a test change"))
    assert entry["Target"] == "etl_step_timeout_seconds", entry
    assert "Before: 1800" in entry["Details"] and "After: 900" in entry["Details"], entry
    page.open_page(BAMPFA)
    page.use_default("etl_step_timeout_seconds", "serenade T31: back to the default")
    assert page.wait_for_text(page.row("etl_step_timeout_seconds"), "default value")
    assert page.cells("etl_step_timeout_seconds")[1:] == ["1800", "default value"]


@pytest.fixture
def acknowledged(driver: WebDriver, base_url: str) -> Iterator[None]:
    """The alerts a test raises on BAMPFA are acknowledged afterwards, so the banner doesn't stay."""
    yield
    page = AlertsPage(driver, base_url)
    page.open_page(BAMPFA)
    while (waiting := page.count(page.ACKNOWLEDGE)) > 0:
        page.click(page.ACKNOWLEDGE)
        page.wait_for_count(page.ACKNOWLEDGE, waiting - 1)


@pytest.mark.usefixtures("acknowledged")
def test_t32_a_setting_that_weakens_a_protection_raises_an_alert(driver: WebDriver, base_url: str) -> None:
    """Checklist section 15, step 5. Put back as it was, and its alerts acknowledged."""
    page = settings_page(driver, base_url)
    page.change("delta_threshold_percent", "12.5", "serenade T32: a test change")
    page.wait_for_text(page.row("delta_threshold_percent"), "changed; default value 5")
    page.use_default("delta_threshold_percent", "serenade T32: back to the default")
    alerts = AlertsPage(driver, base_url)
    alerts.open_page(BAMPFA)
    raised = alerts.wait_for(alerts.row_with("serenade T32: a test change")).text
    assert "An admin changed a setting" in raised
    assert "Delta threshold (%), from 5.0 to 12.5. Reason: serenade T32: a test change" in raised
    back = alerts.wait_for(alerts.row_with("serenade T32: back to the default")).text
    assert "from 12.5 to 5.0" in back


@pytest.mark.usefixtures("acknowledged")
def test_t33_the_audit_retentions_choices(driver: WebDriver, base_url: str) -> None:
    """Checklist section 15, step 6. Put back to 90 days."""
    page = settings_page(driver, base_url)
    page.open_change("audit_retention_days")
    page.click((By.XPATH, "//input[@id='setting-value']/ancestor::div[contains(concat(' ', normalize-space(@class), "
                          "' '), ' v-field ')][1]"))
    option = "//div[contains(@class, 'v-overlay--active')]//div[contains(@class, 'v-list-item-title')]"
    page.wait_for((By.XPATH, f"{option}[normalize-space()='36 months']"))  # the menu has opened
    options = page.driver.find_elements(By.XPATH, option)
    assert [o.text for o in options] == ["90 days", "6 months", "12 months", "18 months", "24 months", "36 months"]
    page.click((By.XPATH, "//div[contains(@class, 'v-overlay--active')]//div[contains(@class, 'v-list-item-title') "
                          "and normalize-space()='6 months']"))
    page.type(page.REASON, "serenade T33: a test change")
    page.click(page.SAVE)
    page.wait_for_text(page.row("audit_retention_days"), "changed; default value 90 days")
    assert page.cells("audit_retention_days")[1] == "6 months"
    page.use_default("audit_retention_days", "serenade T33: back to the default")
    assert page.cells("audit_retention_days")[1:] == ["90 days", "default value"]


def test_t34_save_without_a_reason(driver: WebDriver, base_url: str) -> None:
    """Checklist section 21. Nothing changes."""
    page = settings_page(driver, base_url)
    page.open_change("etl_poll_interval_seconds")
    page.type(page.VALUE, "30")
    page.click(page.SAVE)
    page.wait_for_text(page.REASON_MESSAGES, GIVE_A_REASON)
    assert page.focused_id() == "reason"
    page.click(page.CANCEL)
    page.wait_until_gone(page.SAVE)
    assert page.cells("etl_poll_interval_seconds")[1:] == ["15", "default value"]


def generic_picture() -> None:
    assert redirect_of(PLACEHOLDER_PATH).endswith("/placeholder.svg"), "not Serena's generic picture"


def served() -> None:
    assert f"/local-cdn/{MUSEUM}/objects/" in redirect_of(PLACEHOLDER_PATH), "not served from the stored copy"


def every_size_served() -> None:
    for size in PLACEHOLDER_SIZES:
        path = PLACEHOLDER_PATH.replace("/Medium/", f"/{size}/")
        assert f"/local-cdn/{MUSEUM}/objects/" in redirect_of(path), f"{size} isn't served from a stored copy"


def back_to_the_default(page: SettingsPage, test: str) -> None:
    page.open_page(MUSEUM)
    if "changed" in page.cells("placeholder_image")[2]:
        page.use_default("placeholder_image", f"serenade {test}: back to the default")


def a_png(path: Path, width: int, height: int) -> Path:
    """A plain blue PNG, written without an image library."""
    def chunk(kind: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))
    rows = (b"\0" + bytes((40, 70, 110)) * width) * height
    path.write_bytes(b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0))
                     + chunk(b"IDAT", zlib.compress(rows)) + chunk(b"IEND", b""))
    return path


def test_t35_the_placeholder_images_media_record(driver: WebDriver, base_url: str) -> None:
    """Checklist section 22; section 19 (the placeholder image). PAHMA's setting, put back to the default at the end
    (saving the record takes a few seconds: Serena fetches every size)."""
    generic_picture()
    page = settings_page(driver, base_url, MUSEUM)
    look_up = LookUpPage(driver, base_url)
    look_up.look_up(MUSEUM, PLACEHOLDER_BLOB)
    look_up.wait_for_answer(PLACEHOLDER_BLOB)
    assert look_up.text_of(look_up.VERDICT).startswith("Not served: Serena's generic picture instead")
    # An unknown CSID is refused in the dialog, which stays open.
    page.open_page(MUSEUM)
    page.choose_placeholder("media", unknown_csid(35), "serenade T35: an unknown record")
    page.wait_for_text(page.VALUE_MESSAGES, "CollectionSpace has no Media record with this CSID.", timeout=30)
    page.click(page.CANCEL)
    page.wait_until_gone(page.SAVE)
    # The synthetic record: chosen with its thumbnail, and its picture served.
    try:
        page.choose_placeholder("media", PLACEHOLDER_MEDIA, "serenade T35: the synthetic record")
        page.wait_until_gone(page.SAVE, timeout=60)
        source = page.text_of(page.PLACEHOLDER_SOURCE)
        assert source.startswith("Media record") and PLACEHOLDER_MEDIA in source, source
        page.wait_for_picture(page.PLACEHOLDER_THUMBNAIL)
        eventually(every_size_served)
    finally:
        back_to_the_default(page, "T35")
    eventually(generic_picture)
    assert page.cells("placeholder_image")[1:] == ["none: the generic picture", "default value"]


def test_t156_the_placeholder_image_from_a_blob(driver: WebDriver, base_url: str) -> None:
    """Checklist section 89 (MON-81). A Blob with no Media record and no Small or FullHD in CollectionSpace: Serena
    makes those two, says so, and warns that it isn't the Blob the ETL lists. An unknown Blob is refused, and the
    picture in use stays."""
    page = settings_page(driver, base_url, MUSEUM)
    page.open_page(MUSEUM)
    try:
        page.choose_placeholder("blob", PLACEHOLDER_OLD_BLOB, "serenade T156: a Blob with no Media record")
        page.wait_until_gone(page.SAVE, timeout=60)
        assert page.text_of(page.NOTE).startswith("CollectionSpace has no Small or FullHD"), page.text_of(page.NOTE)
        assert "isn't the one the ETL lists" in page.text_of(by_id("settings-warning"))
        source = page.text_of(page.PLACEHOLDER_SOURCE)
        assert source.startswith("Blob") and PLACEHOLDER_OLD_BLOB in source, source
        page.wait_for_picture(page.PLACEHOLDER_THUMBNAIL)
        eventually(every_size_served)
        before = redirect_of(PLACEHOLDER_PATH).split("?")[0]
        page.choose_placeholder("blob", unknown_csid(156), "serenade T156: an unknown Blob")
        page.wait_for_text(page.VALUE_MESSAGES, "CollectionSpace has no Blob with this CSID.", timeout=30)
        page.click(page.CANCEL)
        page.wait_until_gone(page.SAVE)
        assert redirect_of(PLACEHOLDER_PATH).split("?")[0] == before, "a refused Blob changed the picture"
    finally:
        back_to_the_default(page, "T156")
    eventually(generic_picture)


def test_t157_an_uploaded_placeholder_image(driver: WebDriver, base_url: str, tmp_path: Path) -> None:
    """Checklist section 89 (MON-81). An uploaded PNG is shown before it's saved, then served in every size. Choosing a
    Media record replaces it. A file that isn't an image is refused, and the picture in use stays."""
    page = settings_page(driver, base_url, MUSEUM)
    page.open_page(MUSEUM)
    try:
        page.open_change("placeholder_image")
        page.click(page.source("upload"))
        broken = tmp_path / "broken.png"
        broken.write_bytes(b"not an image")
        page.choose_file(page.FILE, str(broken))
        page.type(page.REASON, "serenade T157: an uploaded image")
        page.click(page.SAVE)
        page.wait_for_text(page.FILE_MESSAGES, "JPEG or a PNG", timeout=30)
        page.choose_file(page.FILE, str(a_png(tmp_path / "restricted.png", 1200, 800)))
        page.wait_for_picture(page.PREVIEW)
        page.click(page.SAVE)
        page.wait_until_gone(page.SAVE, timeout=60)
        source = page.text_of(page.PLACEHOLDER_SOURCE)
        assert source.startswith("Uploaded image") and "restricted.png" in source, source
        assert "PNG, 1,200 \u00d7 800 pixels" in source, source
        page.wait_for_picture(page.PLACEHOLDER_THUMBNAIL)
        eventually(every_size_served)
        uploaded = redirect_of(PLACEHOLDER_PATH).split("?")[0]
        page.choose_placeholder("media", PLACEHOLDER_MEDIA, "serenade T157: a Media record in its place")
        page.wait_until_gone(page.SAVE, timeout=60)

        def replaced() -> None:
            served()
            assert redirect_of(PLACEHOLDER_PATH).split("?")[0] != uploaded, "still the uploaded image"
        eventually(replaced)
    finally:
        back_to_the_default(page, "T157")
    eventually(generic_picture)
