"""The AWS tests' fixtures: the target environment, the admin app's address there, and the fake ETL's refresh.

serenade/conftest.py still applies (the browser, failure screenshots, @pytest.mark.after); this file replaces its
base_url (the local stack only) with the environment's admin app. The local tests never run here, and these never
run locally (serenade/conftest.py: collect_ignore)."""
from __future__ import annotations

import os
from functools import cache
from pathlib import Path
from typing import Any

import pytest

from serenade.aws.target import Target, fake_etl, from_environment, serena_aws
from serenade.secret import Secret

TARGET = from_environment()
# QA, where PAHMA QA's production Blobs have no files: a file is served there only for a record made in QA.
QA_ENVS = ("ucb-qa", "ucb-stage2")
QA_SAMPLE = 1  # SERENA-TEST-001: a public JPEG never changed, whose Medium the synthetic tests serve every run
PAHMA_QA = "https://pahma.qa.collectionspace.org"  # the only real CollectionSpace the `changes` tests may run against


def pytest_configure(config: pytest.Config) -> None:
    config.addinivalue_line("markers", "changes: changes the environment and undoes it; with the simulator, or on QA "
                            "against PAHMA QA (D227; decided December 15, 2026)")
    config.addinivalue_line("markers", "simulator: needs the simulated CollectionSpace and the fake ETL")


@cache
def on_pahma_qa() -> bool:
    """QA, testing PAHMA, whose CollectionSpace is PAHMA QA by its deployed settings (./serena aws status): there the
    `changes` tests run too (decided December 15, 2026). Any other real CollectionSpace stays look-only (D224)."""
    if TARGET.simulated or TARGET.env not in QA_ENVS or TARGET.museum != "pahma":
        return False
    return any(line.strip() == f"pahma: {PAHMA_QA}" for line in serena_aws("status").splitlines())


def pytest_runtest_setup(item: pytest.Item) -> None:
    # Against a real CollectionSpace, only the tests that look (D224, D227), except on PAHMA QA, where the `changes`
    # tests run too. The `simulator` tests need the simulator and the fake ETL, which a real CollectionSpace never has.
    if TARGET.simulated:
        return
    if item.get_closest_marker("simulator"):
        pytest.skip(f"'{TARGET.env}' uses a real CollectionSpace: no simulator or fake ETL")
    if item.get_closest_marker("changes") and not on_pahma_qa():
        pytest.skip(f"'{TARGET.env}' uses a real CollectionSpace other than PAHMA QA: look-only tests only")


@pytest.fixture(scope="session")
def target() -> Target:
    return TARGET


@pytest.fixture(scope="session")
def base_url() -> str:
    """The environment's admin app (overrides serenade/conftest.py's local one)."""
    return TARGET.admin_url


@pytest.fixture(scope="session")
def admin() -> tuple[str, Secret]:
    """The admin account (D228): the simulator's admin/admin, or SERENADE_ADMIN_USER and SERENADE_ADMIN_PASSWORD,
    which ./serena aws test requires against a real CollectionSpace. Never written anywhere; the password is a Secret,
    so a traceback shows it masked."""
    return os.environ["SERENADE_ADMIN_USER"], Secret(os.environ["SERENADE_ADMIN_PASSWORD"])


@pytest.fixture(scope="session")
def refresh() -> dict[str, Any]:
    """The run's daily refresh, by the fake ETL inside the environment (D226). A deploy or pause empties the simulator,
    and the refresh adds its records again, so every later test finds them."""
    if not TARGET.simulated:
        pytest.skip("no fake ETL against a real CollectionSpace")
    return fake_etl(TARGET.museum)


@pytest.fixture(scope="session")
def sample(target: Target, request: pytest.FixtureRequest) -> str:
    """An image Serena may serve, as its address: the refresh's sample (personal-dev), or the first image
    ./serena aws list shows (a real CollectionSpace, D226)."""
    if target.simulated:
        summary: dict[str, Any] = request.getfixturevalue("refresh")
        return target.url + str(summary["samples"]["image"])
    for line in serena_aws("list", target.museum, "--kind", "image", "--limit", "5").splitlines():
        words = line.split()
        if words and words[0] == "image" and words[1] == "public":
            return words[-1]
    pytest.skip(f"Serena has no public image for {target.museum} yet")


@pytest.fixture(scope="session")
def served_sample(target: Target, sample: str) -> str:
    """An image Serena serves a file for, as its address (T95 to T98, T101, T102). On QA, PAHMA QA's production Blobs
    have no files, so the sample from ./serena aws list gets the unavailable image: there it's SERENA-TEST-001's
    Medium, read from make-test-media.py's out/ (SERENADE_TEST_MEDIA_SCRIPT, as for --synthetic). Elsewhere, the
    sample."""
    if target.env not in QA_ENVS or target.simulated:
        return sample
    script = Path(os.environ.get("SERENADE_TEST_MEDIA_SCRIPT", ""))
    if not script.is_absolute() or not script.is_file():
        pytest.skip(f"on {target.env} a file is served only for a SERENA-TEST record: set SERENADE_TEST_MEDIA_SCRIPT "
                    "to make-test-media.py's absolute path")
    if target.museum != "pahma":
        pytest.skip(f"the SERENA-TEST records these tests read are PAHMA's, and this run tests {target.museum}")
    from serenade.qa.records import record  # only here: it reads make-test-media.py's out/
    blob = record(QA_SAMPLE).blob
    return f"{target.url}/{target.museum}/imageserver/blobs/{blob}/derivatives/Medium/content"
