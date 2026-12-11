"""Controller: debounce of sensor events and entity updates only on change (v0.6.2)."""

from __future__ import annotations

import asyncio
import types

from conftest import const, controller as controller_mod

FAN = "fan.kwl"
HUMIDITY = "sensor.humidity_bath"
CO2 = "sensor.co2_living"
AWAY = "binary_sensor.away"
SUMMER = "binary_sensor.summer"


async def _no_sleep(_seconds) -> None:
    return None


# The fan write verification waits 1 s; not needed with the fake fan.
controller_mod.asyncio = types.SimpleNamespace(Lock=asyncio.Lock, sleep=_no_sleep)


class FakeStates:
    def __init__(self) -> None:
        self.data = {}

    def set(self, entity_id, state, **attributes) -> None:
        self.data[entity_id] = types.SimpleNamespace(state=state, attributes=attributes, context=None)

    def get(self, entity_id):
        return self.data.get(entity_id)


class FakeServices:
    def __init__(self, states) -> None:
        self.states = states
        self.calls = []

    async def async_call(self, domain, service, data, blocking=False, context=None) -> None:
        self.calls.append((domain, service, dict(data)))
        self.states.set(data["entity_id"], "on", percentage=data["percentage"])


class FakeHass:
    def __init__(self) -> None:
        self.states = FakeStates()
        self.services = FakeServices(self.states)
        self.timers = []
        self.tasks = []

    def async_create_task(self, coro):
        task = asyncio.ensure_future(coro)
        self.tasks.append(task)
        return task

    async def drain(self) -> None:
        while self.tasks:
            tasks, self.tasks = self.tasks, []
            await asyncio.gather(*tasks)

    def pending_timers(self):
        return [t for t in self.timers if not t["cancelled"] and not t.get("fired")]

    def fire(self, timer) -> None:
        timer["fired"] = True
        timer["action"](None)


def _entry():
    data = {
        const.CONF_FAN_ENTITY: FAN,
        const.CONF_MIN_FAN_LEVEL: 1,
        const.CONF_MAX_FAN_LEVEL: 4,
        const.CONF_DEFAULT_FAN_LEVEL: 2,
        const.CONF_AWAY_SENSOR: AWAY,
        const.CONF_SUMMER_MODE_SENSOR: SUMMER,
        const.CONF_HUMIDITY_CONFIGS: [{"entity_id": HUMIDITY, "min": 45.0, "max": 60.0}],
        const.CONF_CO2_CONFIGS: [{"entity_id": CO2, "min": 700.0, "max": 900.0}],
    }
    return types.SimpleNamespace(entry_id="abc", title="Smart KWL", data=data, options={})


def _setup():
    """Controller with the fan at the default level 2 (50 %) and idle sensors."""
    hass = FakeHass()
    hass.states.set(FAN, "on", percentage=50)
    hass.states.set(HUMIDITY, "40")
    hass.states.set(CO2, "600")
    hass.states.set(AWAY, "off")
    hass.states.set(SUMMER, "off")
    ctrl = controller_mod.SmartKwlController(hass, _entry())
    runs = []
    original = ctrl._async_recalculate_once

    async def _counting(force):
        runs.append(force)
        await original(force)

    ctrl._async_recalculate_once = _counting
    return hass, ctrl, runs


def _event(entity_id, context=None):
    new_state = types.SimpleNamespace(context=context)
    return types.SimpleNamespace(data={"entity_id": entity_id, "new_state": new_state})


def _run(coro_func):
    asyncio.run(coro_func())


def test_sensor_events_in_window_cause_one_recalculation():
    async def scenario():
        hass, ctrl, runs = _setup()
        for entity_id in (HUMIDITY, CO2, AWAY, SUMMER, HUMIDITY, CO2):
            ctrl._async_handle_state_event(_event(entity_id))
        await hass.drain()
        assert runs == []  # nothing before the window has elapsed
        timers = hass.pending_timers()
        assert len(timers) == 1
        assert timers[0]["delay"] == controller_mod.SENSOR_DEBOUNCE_SECONDS
        assert 2 <= controller_mod.SENSOR_DEBOUNCE_SECONDS <= 5

        hass.fire(timers[0])
        await hass.drain()
        assert runs == [False]

        # The next event opens a new window.
        ctrl._async_handle_state_event(_event(HUMIDITY))
        assert len(hass.pending_timers()) == 1

    _run(scenario)


def test_debounced_recalculation_uses_latest_sensor_values():
    async def scenario():
        hass, ctrl, _runs = _setup()
        await ctrl._async_recalculate(force=True)
        assert ctrl.status["target_level"] == 2
        hass.states.set(HUMIDITY, "70")
        ctrl._async_handle_state_event(_event(HUMIDITY))
        hass.fire(hass.pending_timers()[0])
        await hass.drain()
        assert ctrl.status["target_level"] == 4
        assert hass.services.calls[-1] == ("fan", "set_percentage", {"entity_id": FAN, "percentage": 100})

    _run(scenario)


def test_fan_event_is_handled_immediately():
    async def scenario():
        hass, ctrl, runs = _setup()
        ctrl._async_handle_state_event(_event(FAN, controller_mod.Context()))
        assert hass.pending_timers() == []
        await hass.drain()
        assert runs == [False]
        assert ctrl._last_fan_change_hardware is True

    _run(scenario)


def test_hardware_change_still_starts_override():
    async def scenario():
        hass, ctrl, _runs = _setup()
        await ctrl._async_recalculate(force=True)
        ctrl._last_apply = None  # outside the 30 s "controller applied" window
        hass.states.set(FAN, "on", percentage=75)  # level 3 selected on the unit
        ctrl._async_handle_state_event(_event(FAN, controller_mod.Context()))
        await hass.drain()
        assert ctrl.status["manual_override_active"] is True
        assert ctrl.status["manual_override_level"] == 3
        assert ctrl.status["target_level"] == 3

    _run(scenario)


def test_recalculation_cancels_pending_window():
    async def scenario():
        hass, ctrl, runs = _setup()
        ctrl._async_handle_state_event(_event(HUMIDITY))
        assert len(hass.pending_timers()) == 1
        await ctrl._async_handle_interval_event(None)  # periodic check covers the event
        assert runs == [False]
        assert hass.pending_timers() == []

    _run(scenario)


def test_stop_cancels_pending_window():
    async def scenario():
        hass, ctrl, runs = _setup()
        ctrl._async_handle_state_event(_event(CO2))
        await ctrl.async_stop()
        assert hass.pending_timers() == []
        assert ctrl._unsub_debounce is None
        assert runs == []

    _run(scenario)


def test_unchanged_check_updates_only_the_check_log():
    async def scenario():
        hass, ctrl, _runs = _setup()
        calls = {"entity": 0, "check_log": 0}
        ctrl.add_listener(lambda: calls.__setitem__("entity", calls["entity"] + 1))
        ctrl.add_listener(lambda: calls.__setitem__("check_log", calls["check_log"] + 1), always=True)

        await ctrl._async_recalculate(force=True)
        assert calls == {"entity": 1, "check_log": 1}
        first_check = ctrl.status["last_check_at"]

        await asyncio.sleep(0.002)
        await ctrl._async_recalculate(force=False)
        await ctrl._async_recalculate(force=False)
        assert calls == {"entity": 1, "check_log": 3}
        assert ctrl.status["last_check_at"] != first_check

        hass.states.set(HUMIDITY, "50")  # shown by sensor.smart_kwl_humidity_combined
        await ctrl._async_recalculate(force=False)
        assert calls == {"entity": 2, "check_log": 4}

        hass.states.set(FAN, "off")  # shown by binary_sensor "Ventilation On"
        ctrl._notify()
        assert calls == {"entity": 3, "check_log": 5}

    _run(scenario)


def test_user_actions_update_entities():
    async def scenario():
        _hass, ctrl, _runs = _setup()
        calls = []
        ctrl.add_listener(lambda: calls.append(1))
        ctrl.set_pending_manual_override_level(3)
        ctrl.set_pending_manual_override_hours(5)
        assert len(calls) == 2
        ctrl.set_pending_manual_override_hours(5)  # same value: nothing new to show
        assert len(calls) == 2
        assert await ctrl.async_apply_manual_override() is True
        assert len(calls) == 3
        await ctrl.async_cancel_manual_override()
        assert len(calls) >= 4
        assert ctrl.status["manual_override_active"] is False

    _run(scenario)


def test_new_listener_gets_the_next_update():
    async def scenario():
        _hass, ctrl, _runs = _setup()
        await ctrl._async_recalculate(force=True)
        calls = []
        ctrl.add_listener(lambda: calls.append(1))
        await ctrl._async_recalculate(force=False)  # unchanged, but the listener is new
        assert len(calls) == 1
        await ctrl._async_recalculate(force=False)
        assert len(calls) == 1

    _run(scenario)


if __name__ == "__main__":
    for name, func in list(globals().items()):
        if name.startswith("test_") and callable(func):
            func()
            print("ok", name)
