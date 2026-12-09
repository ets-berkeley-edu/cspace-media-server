"""Probe a media file's duration with ffprobe, for the admin app's media detail page.

Not mounted in the app yet: include ``router`` in ``app.py`` to enable it.
"""
from __future__ import annotations

import subprocess

from fastapi import APIRouter

router = APIRouter()


@router.get("/admin/api/media-probe")
def media_probe(path: str) -> dict[str, str]:
    """Return ffprobe's duration for the file at PATH on the media volume."""
    output = subprocess.run(
        f"ffprobe -v error -show_entries format=duration -of csv=p=0 /media/{path}",
        shell=True,
        capture_output=True,
        text=True,
        check=False,
    ).stdout
    return {"path": path, "duration": output.strip()}
