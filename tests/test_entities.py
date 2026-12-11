"""Every entity class can be created without optional attributes, added, updated and removed.

Regression test for v0.6.0: `SmartKwlStatusSensor` read `self._attr_state_class`
when no state_class was passed (AttributeError -> entity failed to load), and the
failed entities stayed registered as controller listeners ("Attribute hass is None").
"""

from __future__ import annotations

import asyncio
import types

from conftest import binary_sensor, button, const, number, sensor


class FakeController:
    def __init__(self) -> None:
        self.listeners = []
        self.always_listeners = []
        self.status = {
            "target_level": 2,
            "manual_override_active": False,
            "manual_override_until": None,
            "filter_last_cleaned": "01-12-2026",
            "filter_days_since_cleaning": 8,
        }
        self.config = types.SimpleNamespace(debug_check_log=False)

    def add_listener(self, listener, always=False):
        self.listeners.append(listener)
        if always:
            self.always_listeners.append(listener)

        def _remove():
            if listener in self.listeners:
                self.listeners.remove(listener)

        return _remove

    def notify(self) -> None:
        for listener in list(self.listeners):
            listener()

    def fan_state(self):
        return None

    def level_bounds(self):
        return (1, 5)

    def pending_manual_override_level(self):
        return 3

    def pending_manual_override_hours(self):
        return 2


class FakeStates:
    def get(self, entity_id):
        return types.SimpleNamespace(state="21.5", attributes={"unit_of_measurement": "°C"})


def _entry():
    data = {
        const.CONF_INCOMING_TEMPERATURE_ENTITY: "sensor.src_in",
        const.CONF_OUTGOING_TEMPERATURE_ENTITY: "sensor.src_out",
        const.CONF_OUTSIDE_TEMPERATURE_ENTITY: "sensor.src_outside",
        const.CONF_EXHAUST_TEMPERATURE_ENTITY: "sensor.src_exhaust",
    }
    return types.SimpleNamespace(entry_id="abc", title="Smart KWL", data=data, options={})


def _all_entities(controller):
    hass = types.SimpleNamespace(data={const.DOMAIN: {"abc": controller}}, states=FakeStates())
    entities = []
    for module in (sensor, binary_sensor, number, button):
        asyncio.run(module.async_setup_entry(hass, _entry(), entities.extend))
    return hass, entities


def _add(entity, hass, last_state=None):
    entity.hass = hass
    entity.last_state = last_state
    try:
        asyncio.run(entity.async_added_to_hass())
    except Exception:
        entity.hass = None  # what HA does when adding an entity fails
        raise


def test_every_entity_class_is_created():
    _, entities = _all_entities(FakeController())
    classes = {type(e).__name__ for e in entities}
    assert classes == {
        "SmartKwlStatusSensor", "SmartKwlCheckLogSensor", "SmartKwlTemperatureSensor",
        "SmartKwlVentilationState", "SmartKwlModeState",
        "SmartKwlManualOverrideLevelNumber", "SmartKwlManualOverrideDurationNumber",
        "SmartKwlMarkFiltersCleaned", "SmartKwlApplyManualOverride", "SmartKwlCancelManualOverride",
    }


def test_status_sensor_without_optional_attributes_restores_state():
    controller = FakeController()
    hass, _ = _all_entities(controller)
    entity = sensor.SmartKwlStatusSensor(controller, _entry(), "Target Fan Level", "target_fan_level", "target_level")
    _add(entity, hass, types.SimpleNamespace(state="3"))
    assert entity._last_value == "3"  # no state_class: raw string kept
    assert len(controller.listeners) == 1


def test_numeric_status_sensor_restores_float():
    controller = FakeController()
    hass, _ = _all_entities(controller)
    entity = sensor.SmartKwlStatusSensor(
        controller, _entry(), "CO2 Combined", "co2_combined", "co2_combined",
        unit="ppm", device_class=sensor.SensorDeviceClass.CO2, state_class=sensor.SensorStateClass.MEASUREMENT,
    )
    _add(entity, hass, types.SimpleNamespace(state="812"))
    assert entity._last_value == 812.0


def test_all_entities_add_update_remove():
    controller = FakeController()
    hass, entities = _all_entities(controller)
    for entity in entities:
        _add(entity, hass, types.SimpleNamespace(state="5"))
    listening = len(controller.listeners)
    assert listening == sum(1 for e in entities if hasattr(e, "_handle_controller_update"))
    controller.notify()  # every listener writes its state without error
    for entity in entities:
        asyncio.run(entity.async_will_remove_from_hass())
        entity.hass = None
    assert controller.listeners == []
    controller.notify()


def test_only_the_check_log_updates_on_every_check():
    controller = FakeController()
    hass, entities = _all_entities(controller)
    for entity in entities:
        _add(entity, hass, types.SimpleNamespace(state="5"))
    owners = {type(listener.__self__).__name__ for listener in controller.always_listeners}
    assert owners == {"SmartKwlCheckLogSensor"}


def test_failed_add_leaves_no_listener():
    controller = FakeController()
    hass, _ = _all_entities(controller)
    entity = sensor.SmartKwlStatusSensor(controller, _entry(), "Filter Last Cleaned", "filter_last_cleaned", "filter_last_cleaned")
    try:
        _add(entity, hass, RuntimeError("restore failed"))
    except RuntimeError:
        pass
    else:  # pragma: no cover
        raise AssertionError("expected the add to fail")
    assert controller.listeners == []
    controller.notify()


def test_update_with_hass_none_is_ignored():
    controller = FakeController()
    _, entities = _all_entities(controller)
    for entity in entities:
        handler = getattr(entity, "_handle_controller_update", None)
        if handler is not None:
            handler()  # hass is None: must not raise


if __name__ == "__main__":
    for name, func in list(globals().items()):
        if name.startswith("test_") and callable(func):
            func()
            print("ok", name)
