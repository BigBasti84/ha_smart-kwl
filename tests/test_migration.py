"""Entity-id migration of 0.7.0: unprefixed ids get the smart_kwl_ prefix.

Runs the real `_async_migrate_entity_ids` from `__init__.py` against a fake
entity registry (same methods and ValueError behaviour as HA's registry).
"""

from __future__ import annotations

import importlib.util
import logging
import sys
import types

import conftest  # noqa: F401  (installs the HA stubs and the sk_pkg package)

ENTRY_ID = "abc"


class FakeRegistry:
    def __init__(self) -> None:
        # entity_id -> (platform domain, unique_id)
        self.entries: dict[str, tuple[str, str]] = {}

    def add(self, entity_id: str, unique_suffix: str) -> None:
        self.entries[entity_id] = (entity_id.split(".", 1)[0], f"{ENTRY_ID}_{unique_suffix}")

    def async_get_entity_id(self, domain, platform, unique_id):
        assert platform == "smart_kwl"
        for entity_id, (entry_domain, entry_unique_id) in self.entries.items():
            if entry_domain == domain and entry_unique_id == unique_id:
                return entity_id
        return None

    def async_is_registered(self, entity_id) -> bool:
        return entity_id in self.entries

    def async_update_entity(self, entity_id, *, new_entity_id=None):
        if new_entity_id in self.entries:
            raise ValueError("Entity with this ID is already registered")
        self.entries[new_entity_id] = self.entries.pop(entity_id)

    def async_remove(self, entity_id) -> None:
        self.entries.pop(entity_id, None)



def _load_init():
    er = types.ModuleType("homeassistant.helpers.entity_registry")
    er.async_get = lambda hass: hass.registry
    sys.modules["homeassistant.helpers.entity_registry"] = er
    sys.modules["homeassistant.helpers"].entity_registry = er
    spec = importlib.util.spec_from_file_location(
        "sk_pkg.__init_real", conftest._COMPONENT / "__init__.py", submodule_search_locations=None
    )
    module = importlib.util.module_from_spec(spec)
    module.__package__ = "sk_pkg"
    spec.loader.exec_module(module)
    return module


init = _load_init()


class FakeStates:
    def __init__(self, entity_ids=()) -> None:
        self._ids = set(entity_ids)

    def get(self, entity_id):
        return object() if entity_id in self._ids else None


def _hass(registry, states=()):
    return types.SimpleNamespace(registry=registry, states=FakeStates(states))


def _entry():
    return types.SimpleNamespace(entry_id=ENTRY_ID)


OLD_TO_NEW = {
    "sensor.target_fan_level": "sensor.smart_kwl_target_fan_level",
    "sensor.humidity_combined": "sensor.smart_kwl_humidity_combined",
    "sensor.co2_combined": "sensor.smart_kwl_co2_combined",
    "sensor.check_log": "sensor.smart_kwl_check_log",
    "sensor.incoming_temperature": "sensor.smart_kwl_incoming_temperature",
    "sensor.outgoing_temperature": "sensor.smart_kwl_outgoing_temperature",
    "sensor.outside_temperature": "sensor.smart_kwl_outside_temperature",
    "sensor.exhaust_temperature": "sensor.smart_kwl_exhaust_temperature",
    "binary_sensor.ventilation_on": "binary_sensor.smart_kwl_ventilation_on",
    "binary_sensor.summer_mode_active": "binary_sensor.smart_kwl_summer_mode_active",
    "binary_sensor.night_mode_active": "binary_sensor.smart_kwl_night_mode_active",
}


def _live_registry() -> FakeRegistry:
    registry = FakeRegistry()
    for old in OLD_TO_NEW:
        registry.add(old, old.split(".", 1)[1])
    # Already prefixed entities (unchanged by the migration).
    registry.add("sensor.smart_kwl_manual_override_until", "manual_override_until")
    registry.add("binary_sensor.smart_kwl_manual_override_active", "manual_override_active")
    registry.add("button.smart_kwl_filters_cleaned", "mark_filters_cleaned")
    return registry


def test_old_ids_are_renamed_and_unique_ids_kept():
    registry = _live_registry()
    before = {uid for _, uid in registry.entries.values()}
    init._async_migrate_entity_ids(_hass(registry), _entry())
    for old, new in OLD_TO_NEW.items():
        assert old not in registry.entries
        assert new in registry.entries
        assert registry.entries[new][1] == f"{ENTRY_ID}_{old.split('.', 1)[1]}"
    assert {uid for _, uid in registry.entries.values()} == before
    assert "sensor.smart_kwl_manual_override_until" in registry.entries
    assert "button.smart_kwl_filters_cleaned" in registry.entries


def test_migration_is_idempotent():
    registry = _live_registry()
    init._async_migrate_entity_ids(_hass(registry), _entry())
    snapshot = dict(registry.entries)
    init._async_migrate_entity_ids(_hass(registry), _entry())
    assert registry.entries == snapshot


def test_user_renamed_entity_is_untouched():
    registry = FakeRegistry()
    registry.add("sensor.kwl_stufe", "target_fan_level")
    init._async_migrate_entity_ids(_hass(registry), _entry())
    assert "sensor.kwl_stufe" in registry.entries
    assert "sensor.smart_kwl_target_fan_level" not in registry.entries


def test_taken_new_id_is_skipped_with_warning(caplog):
    registry = FakeRegistry()
    registry.add("sensor.check_log", "check_log")
    registry.entries["sensor.smart_kwl_check_log"] = ("sensor", "other_integration_id")
    registry.add("sensor.co2_combined", "co2_combined")
    with caplog.at_level(logging.WARNING):
        init._async_migrate_entity_ids(_hass(registry), _entry())
    assert registry.entries["sensor.check_log"] == ("sensor", f"{ENTRY_ID}_check_log")
    assert registry.entries["sensor.smart_kwl_check_log"] == ("sensor", "other_integration_id")
    assert "sensor.smart_kwl_co2_combined" in registry.entries  # others still migrate
    assert any("sensor.smart_kwl_check_log" in r.getMessage() for r in caplog.records)


def test_new_id_used_by_a_state_only_entity_is_skipped():
    registry = FakeRegistry()
    registry.add("sensor.check_log", "check_log")
    init._async_migrate_entity_ids(_hass(registry, states=["sensor.smart_kwl_check_log"]), _entry())
    assert "sensor.check_log" in registry.entries


def test_missing_entries_are_ignored():
    registry = FakeRegistry()
    init._async_migrate_entity_ids(_hass(registry), _entry())
    assert registry.entries == {}


def test_new_installs_get_prefixed_entity_ids():
    from test_entities import FakeController, _all_entities

    _, entities = _all_entities(FakeController())
    ids = sorted(e.entity_id for e in entities)
    assert all(eid.split(".", 1)[1].startswith("smart_kwl_") for eid in ids), ids
    assert set(OLD_TO_NEW.values()) <= set(ids)
    assert {
        "sensor.smart_kwl_manual_override_until",
        "sensor.smart_kwl_filter_days_since_cleaning",
        "sensor.smart_kwl_filter_last_cleaned",
        "binary_sensor.smart_kwl_manual_override_active",
        "number.smart_kwl_manual_override_level",
        "number.smart_kwl_manual_override_duration",
        "button.smart_kwl_filters_cleaned",
        "button.smart_kwl_apply_manual_override",
        "button.smart_kwl_cancel_manual_override",
    } <= set(ids)
    assert len(ids) == len(set(ids)) == 20
