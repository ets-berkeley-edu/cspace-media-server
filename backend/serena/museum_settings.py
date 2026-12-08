"""A museum's settings now: its YAML starting values with an admin's values over them (design: Records, Settings).

Each task keeps them for settings_cache_seconds, so an admin's change takes effect within about a minute. An admin's
value that isn't valid is ignored (logged), and the starting value used."""
from __future__ import annotations

import logging
import threading
import time
from collections.abc import Callable
from typing import Any

from pydantic import ValidationError

from .museum import Museum, StartingSettings
from .store import Store

log = logging.getLogger("serena.settings")


def merged(starting: StartingSettings, overrides: dict[str, Any]) -> StartingSettings:
    """The starting values with an admin's over them. An admin's size limits are merged kind by kind: limits saved
    before a kind was served lack its limit, which the starting value fills in, rather than the whole of the admin's
    values being refused (audio, decided December 7, 2026, MON-60). Raises ValidationError."""
    values = starting.model_dump()
    if isinstance(overrides.get("size_limit_mb"), dict):
        overrides = {**overrides, "size_limit_mb": {**values["size_limit_mb"], **overrides["size_limit_mb"]}}
    return StartingSettings.model_validate({**values, **overrides})


class MuseumSettings:
    def __init__(self, store: Store, ttl_seconds: float, clock: Callable[[], float] = time.monotonic):
        self.store = store
        self.ttl = ttl_seconds
        self.clock = clock
        self._lock = threading.Lock()
        self._cache: dict[str, tuple[float, StartingSettings]] = {}

    def get(self, museum: Museum) -> StartingSettings:
        now = self.clock()
        with self._lock:
            cached = self._cache.get(museum.key)
            if cached and now - cached[0] < self.ttl:
                return cached[1]
        current = self._read(museum)
        with self._lock:
            self._cache[museum.key] = (now, current)
        return current

    def forget(self, tenant: str) -> None:
        """Drops the museum's cached settings, so this task reads an admin's change at once (others within the cache's
        lifetime)."""
        with self._lock:
            self._cache.pop(tenant, None)

    def _read(self, museum: Museum) -> StartingSettings:
        overrides = self.store.settings_overrides(museum.key)
        if not overrides:
            return museum.settings
        try:
            return merged(museum.settings, overrides)
        except ValidationError as error:
            log.warning("an admin's settings for this museum aren't valid; using the starting values",
                        extra={"museum": museum.key, "errors": error.error_count()})
            return museum.settings
