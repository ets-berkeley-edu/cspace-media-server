"""The replay of another Serena's requests against QA (serenade/load/replay_served.py, ./serena aws replay --events;
D338). Every log line is made up in the test."""
from __future__ import annotations

import http.server
import json
import sys
import threading
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from serenade.load import replay, replay_served  # type: ignore[import-not-found,unused-ignore]

A, B = "0f1e2d3c-4b5a-6978-8a9b-0c1d2e3f4a5b", "0f1e2d3c-4b5a-6978-8a9b-0c1d2e3f4a5c"


def path(blob: str, size: str = "Medium") -> str:
    return f"/pahma/imageserver/blobs/{blob}/" + ("content" if size == "original" else f"derivatives/{size}/content")


def line(at: str, wanted: str, **changes: Any) -> str:
    return json.dumps({"time": at, "message": "served", "museum": "pahma", "signed": False, "path": wanted, **changes})


@pytest.fixture
def files(tmp_path: Path) -> list[str]:
    """Pacific: two requests at 10 (one for a file QA lacks), three at 11."""
    events = [line("2026-12-20T19:00:02.000+00:00", path(A)),
              line("2026-12-20T19:00:00.500+00:00", path(A, "original")),
              line("2026-12-20T19:00:01.000+00:00", path(A)), line("2026-12-20T18:00:00.000+00:00", path(A)),
              line("2026-12-20T18:00:01.000+00:00", path(B)),
              line("2026-12-20T19:00:03.000+00:00", path(A), signed=True),
              line("2026-12-20T19:00:03.000+00:00", path(A), message="unserved"), "not JSON"]
    (tmp_path / "events.json").write_text(json.dumps(events))
    (tmp_path / "cached.tsv").write_text(f"blob_csid\tsize\n{A}\tMedium\n{A}\toriginal\n")
    return ["--events", str(tmp_path / "events.json"), "--cached", str(tmp_path / "cached.tsv")]


class Serena(http.server.ThreadingHTTPServer):
    asked: list[str]
    location: str


@pytest.fixture
def qa() -> Iterator[Serena]:
    class Handler(http.server.BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def do_GET(self) -> None:
            server: Any = self.server
            server.asked.append(self.path)
            self.send_response(302)
            self.send_header("Location", server.location)
            self.send_header("Content-Length", "0")
            self.end_headers()

        def log_message(self, *args: Any) -> None:
            pass

    server = Serena(("127.0.0.1", 0), Handler)
    server.asked, server.location = [], "https://cdn.test/pahma/objects/" + "a" * 64
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield server
    server.shutdown()
    server.server_close()


def test_a_dry_run_shows_the_busiest_hour_of_the_files_qa_has(files: list[str],
                                                              capsys: pytest.CaptureFixture[str]) -> None:
    assert replay_served.main([*files, "--busiest", "hour", "--speed", "20", "--dry-run"]) == 0
    out = capsys.readouterr().out
    assert "for files QA has: 4 of 6" in out
    assert "2026-12-20 11:00 PST for 60 minutes: 3 requests for 2 files" in out and "about 3.0 minutes" in out


def test_only_files_qa_has_are_asked_for_in_order(files: list[str], qa: Serena, tmp_path: Path,
                                                  monkeypatch: pytest.MonkeyPatch) -> None:
    url, summary = f"http://127.0.0.1:{qa.server_port}", tmp_path / "summary.json"
    run = [*files, "--from", "2026-12-20T10:00", "--minutes", "120", "--speed", "36000", "--concurrency", "1",
           "--url", url, "--summary", str(summary)]
    assert replay_served.main(run) == 2 and qa.asked == []  # not through ./serena aws replay: nothing is sent
    monkeypatch.setenv("SERENA_REPLAY_QA", "true")
    assert replay_served.main(run) == 0
    assert qa.asked == [path(A), path(A, "original"), path(A), path(A)]
    figures = json.loads(summary.read_text())
    assert figures["answers"] == {"served": 4} and set(figures["window"]) == {"start", "end"}


def test_staff_requests_are_never_replayed() -> None:
    """MON-129: not by their path, and not by their mark alone, whatever the path or "signed" says."""
    at = "2026-12-20T19:00:00.000+00:00"
    staff_path = path(A).replace("imageserver", "staffimages")
    events = [line(at, staff_path, signed=True, staff=True, portal="webapps", internal=True), line(at, staff_path),
              line(at, path(A), staff=True), line(at, path(A), internal=True)]
    assert replay_served.requests_for(events, "pahma", {(A, "Medium")}) == ([], 1)  # only the unmarked one is counted
    events.append(line(at, path(A)))  # the public's
    assert len(replay_served.requests_for(events, "pahma", {(A, "Medium")})[0]) == 1


def test_it_stops_when_answers_are_not_stored_files(qa: Serena) -> None:
    qa.location = "https://cdn.test/pahma/unavailable.svg"
    requests = [(0.0, "GET", path(A), "", "pahma")] * 1000
    outcomes = replay.replay(f"http://127.0.0.1:{qa.server_port}", requests, speed=1, concurrency=2, follow=0,
                             stop=replay_served.Failing())
    assert replay_served.STOP_FROM <= len(outcomes) < replay_served.STOP_FROM + 10


def test_a_few_unavailable_answers_do_not_stop_it() -> None:
    def outcome(answer: str) -> Any:
        return replay.Outcome(0, 0, 302, 0.1, answer, "pahma")

    stop, outcomes = replay_served.Failing(), [outcome("served")] * 297 + [outcome("unavailable")] * 3
    assert not stop(outcomes)
    assert stop(outcomes + [outcome("unavailable")] * 10)


def test_another_list_is_refused(files: list[str], tmp_path: Path) -> None:
    (tmp_path / "cached.tsv").write_text(f"blob_csid\tsize\trequests\n{A}\tMedium\t3\n")
    with pytest.raises(SystemExit):
        replay_served.main([*files, "--busiest", "hour", "--dry-run"])
