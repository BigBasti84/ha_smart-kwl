"""Persistent storage for filter tracking."""

from __future__ import annotations

from datetime import datetime, tzinfo
from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util

FILTER_STORAGE_KEY = "smart_kwl_filter"
FILTER_STORAGE_VERSION = 1
# Minor version 2: last_cleaned is stored timezone-aware (dt_util.now()).
FILTER_STORAGE_MINOR_VERSION = 2


def _local_tz() -> tzinfo:
    getter = getattr(dt_util, "get_default_time_zone", None)
    return getter() if getter is not None else dt_util.DEFAULT_TIME_ZONE


def parse_last_cleaned(value: str | None) -> datetime | None:
    """Parse a stored last_cleaned value into an aware datetime.

    Naive values (written before minor version 2 with datetime.now()) are
    interpreted as Home Assistant local time.
    """
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(value)
    except (TypeError, ValueError):
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=_local_tz())
    return parsed


class _FilterStorage(Store):
    """Store with a migration of naive last_cleaned values to aware ones."""

    async def _async_migrate_func(self, old_major_version: int, old_minor_version: int, old_data: Any) -> Any:
        data = dict(old_data or {})
        if old_minor_version < 2:
            parsed = parse_last_cleaned(data.get("last_cleaned"))
            if parsed is not None:
                data["last_cleaned"] = parsed.isoformat()
        return data


class FilterStore:
    """Load and persist filter maintenance data."""

    def __init__(self, hass: HomeAssistant, entry_id: str) -> None:
        self._store = _FilterStorage(
            hass,
            FILTER_STORAGE_VERSION,
            f"{FILTER_STORAGE_KEY}_{entry_id}",
            minor_version=FILTER_STORAGE_MINOR_VERSION,
        )
        self._data: dict = {}

    async def async_load(self) -> None:
        self._data = await self._store.async_load() or {}

    @property
    def last_cleaned(self) -> str | None:
        return self._data.get("last_cleaned")

    async def async_mark_cleaned(self) -> None:
        self._data["last_cleaned"] = dt_util.now().isoformat()
        await self._store.async_save(self._data)
