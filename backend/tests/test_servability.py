import logging

import pytest
from conftest import add_blob, recall
from fastapi.testclient import TestClient

from serena.app import create_app
from serena.config import Settings
from serena.store import Store
from serena.unserved import MemoryRecorder, Reason

BLOB = "0f1e2d3c-4b5a-6978-8a9b-0c1d2e3f4a5b"  # synthetic
MEDIA = "1a2b3c4d-5e6f-4a7b-8c9d-0e1f2a3b4c5d"
PLACEHOLDER = "59a733dd-d641-4e1a-8552"  # PAHMA's, from its configuration


@pytest.fixture
def recorder() -> MemoryRecorder:
    return MemoryRecorder()


@pytest.fixture
def client(settings: Settings, store: Store, recorder: MemoryRecorder) -> TestClient:
    return TestClient(create_app(settings, store, recorder), follow_redirects=False)


def _reason(client: TestClient, recorder: MemoryRecorder, path: str) -> Reason:
    response = client.get(path)
    assert response.status_code == 302
    assert response.headers["cache-control"] == "no-store"
    return recorder.recent[-1].reason


def derivative(tenant: str, size: str = "Medium", blob: str = BLOB) -> str:
    return f"/{tenant}/imageserver/blobs/{blob}/derivatives/{size}/content"


SERVABLE = Reason.CSPACE_REFUSED  # reached the fetch: no CollectionSpace account in these tests


def original(tenant: str, blob: str = BLOB) -> str:
    return f"/{tenant}/imageserver/blobs/{blob}/content"


@pytest.mark.parametrize(
    ("tenant", "kind", "access", "path", "reason"),
    [
        # listed, public, a kind Serena serves, asked for in a way that fits it: servable, so it reaches the fetch,
        # which these tests refuse because they configure no CollectionSpace account (see test_fetch.py)
        ("pahma", "image", "public", derivative("pahma"), SERVABLE),
        ("pahma", "card", "public", derivative("pahma", "Thumbnail"), SERVABLE),
        ("pahma", "image", "public", original("pahma"), SERVABLE),
        ("bampfa", "3D", "public", original("bampfa"), SERVABLE),
        ("cinefiles", "pdf", "public", original("cinefiles"), SERVABLE),
        ("cinefiles", "pdf", "public", original("cinefiles") + "/linked_pdf:x", SERVABLE),
        ("pahma", "audio", "public", original("pahma"), SERVABLE),  # since MON-60
        ("bampfa", "audio", "public", original("bampfa"), SERVABLE),  # at a museum that doesn't serve images' originals
        # not
        ("pahma", "video", "public", original("pahma"), Reason.KIND_NOT_SERVED),
        ("pahma", "audio", "public", derivative("pahma"), Reason.NO_DERIVATIVES_FOR_KIND),
        ("pahma", "audio", "restricted", original("pahma"), Reason.RESTRICTED),
        ("cinefiles", "audio", "restricted", original("cinefiles"), Reason.RESTRICTED),  # signed links: PDFs only
        ("cinefiles", "pdf", "restricted", original("cinefiles"), Reason.RESTRICTED),
        ("cinefiles", "pdf", "public", derivative("cinefiles"), Reason.NO_DERIVATIVES_FOR_KIND),
        ("pahma", "3D", "public", derivative("pahma", "Thumbnail"), Reason.NO_DERIVATIVES_FOR_KIND),
        ("bampfa", "image", "public", original("bampfa"), Reason.ORIGINAL_NOT_SERVED),
        ("botgarden", "card", "public", original("botgarden"), Reason.ORIGINAL_NOT_SERVED),
    ],
)
def test_decisions(client: TestClient, store: Store, recorder: MemoryRecorder, tenant: str, kind: str,
                   access: str, path: str, reason: Reason) -> None:
    add_blob(store, tenant, BLOB, MEDIA, kind, access)
    assert _reason(client, recorder, path) == reason


def test_not_listed(client: TestClient, store: Store, recorder: MemoryRecorder) -> None:
    add_blob(store, "ucjeps", BLOB, MEDIA)  # listed for another museum only
    assert _reason(client, recorder, derivative("pahma")) == Reason.NOT_LISTED


def test_recalls(client: TestClient, store: Store, recorder: MemoryRecorder) -> None:
    add_blob(store, "pahma", BLOB, MEDIA)
    recall(store, "ucjeps", MEDIA)  # another museum's recall changes nothing here
    assert _reason(client, recorder, derivative("pahma")) == SERVABLE
    recall(store, "pahma", MEDIA)
    assert _reason(client, recorder, derivative("pahma")) == Reason.RECALLED  # on the very next request
    store.delete_recall("pahma", MEDIA)  # ended (by a refresh, or released)
    assert _reason(client, recorder, derivative("pahma")) == SERVABLE


def test_the_unserved_line_has_the_kind_when_serena_knows_it(client: TestClient, store: Store,
                                                             recorder: MemoryRecorder,
                                                             caplog: pytest.LogCaptureFixture) -> None:
    """Past requests' Kind column is blank only for a file Serena doesn't know (October 13, 2026)."""
    caplog.set_level(logging.INFO, logger="serena.unserved")
    add_blob(store, "pahma", BLOB, MEDIA, "card")
    recall(store, "pahma", MEDIA)
    assert _reason(client, recorder, derivative("pahma")) == Reason.RECALLED
    unknown = "2b3c4d5e-6f70-4a81-9b2c-3d4e5f607182"
    assert _reason(client, recorder, derivative("pahma", blob=unknown)) == Reason.NOT_LISTED
    lines = [r for r in caplog.records if r.getMessage() == "unserved"]
    assert [getattr(r, "kind", None) for r in lines] == ["card", None]


def test_placeholder_image(client: TestClient, store: Store, recorder: MemoryRecorder) -> None:
    path = derivative("pahma", "Thumbnail", PLACEHOLDER)
    assert _reason(client, recorder, path) == Reason.NOT_LISTED  # it must be in the daily file like any other
    add_blob(store, "pahma", PLACEHOLDER, None)  # listed with no Media CSID
    assert _reason(client, recorder, path) == Reason.PLACEHOLDER_NOT_SET  # the generic picture (D168)


def test_a_failing_table_fails_closed(client: TestClient, store: Store, recorder: MemoryRecorder,
                                      monkeypatch: pytest.MonkeyPatch) -> None:
    add_blob(store, "pahma", BLOB, MEDIA)

    def unreachable(*args: object) -> None:
        raise ConnectionError("DynamoDB unreachable")

    monkeypatch.setattr(store, "recall", unreachable)
    response = client.get(derivative("pahma"))
    assert response.headers["location"] == "/unavailable/pahma.svg"
    assert recorder.recent[-1].reason == Reason.INTERNAL_ERROR
