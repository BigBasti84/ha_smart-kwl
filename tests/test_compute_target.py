"""Characterization tests for the control rules of SmartKwlController (v0.6.3).

Written against the 0.6.2 controller BEFORE the rules were moved to rules.py.
They pin the observable result of `_compute_target` (decision, detail_lines,
status values) and `_apply_manual_constraints` through the controller, so they
must keep passing unchanged after the refactor.
"""

from __future__ import annotations

import datetime as _dt
import types

from conftest import const, controller as controller_mod

FAN = "fan.kwl"
HUM_BATH = "sensor.humidity_bath"
HUM_KITCHEN = "sensor.humidity_kitchen"
CO2 = "sensor.co2_living"
AWAY = "binary_sensor.away"
SUMMER = "binary_sensor.summer"
OUTSIDE = "sensor.outside_temperature_src"
INCOMING = "sensor.incoming_temperature_src"

UTC = _dt.timezone.utc


class FakeStates:
    def __init__(self) -> None:
        self.data = {}

    def set(self, entity_id, state, **attributes) -> None:
        self.data[entity_id] = types.SimpleNamespace(state=state, attributes=attributes, context=None)

    def get(self, entity_id):
        return self.data.get(entity_id)


class FakeHass:
    def __init__(self) -> None:
        self.states = FakeStates()
        self.timers = []
        self.created = []

    def async_create_task(self, coro):
        # Store coroutines are not awaited here; close them to avoid warnings.
        self.created.append(getattr(coro, "__name__", repr(coro)))
        coro.close()


def _entry(**overrides):
    data = {
        const.CONF_FAN_ENTITY: FAN,
        const.CONF_MIN_FAN_LEVEL: 1,
        const.CONF_MAX_FAN_LEVEL: 8,
        const.CONF_DEFAULT_FAN_LEVEL: 3,
        const.CONF_AWAY_ENABLED: True,
        const.CONF_AWAY_SENSOR: AWAY,
        const.CONF_AWAY_FAN_LEVEL: 2,
        const.CONF_SUMMER_MODE_SENSOR: SUMMER,
        const.CONF_OUTSIDE_TEMPERATURE_ENTITY: OUTSIDE,
        const.CONF_INCOMING_TEMPERATURE_ENTITY: INCOMING,
        const.CONF_SUMMER_HEAT_DELTA: 5.0,
        const.CONF_SUMMER_HEAT_FAN_LEVEL: 1,
        const.CONF_NIGHT_ENABLED: True,
        const.CONF_NIGHT_START: "22:00:00",
        const.CONF_NIGHT_END: "06:00:00",
        const.CONF_NIGHT_MAX_FAN_LEVEL: 4,
        const.CONF_NIGHT_SUMMER_FAN_LEVEL: 5,
        const.CONF_HUMIDITY_CONFIGS: [
            {"entity_id": HUM_BATH, "min": 50.0, "max": 70.0},
            {"entity_id": HUM_KITCHEN, "min": 40.0, "max": 80.0},
        ],
        const.CONF_CO2_CONFIGS: [{"entity_id": CO2, "min": 800.0, "max": 1200.0}],
    }
    data.update(overrides)
    return types.SimpleNamespace(entry_id="abc", title="Smart KWL", data=data, options={})


def _make(states=None, at="12:00", **overrides):
    """Controller with idle sensors (overridable) and the local time fixed to `at`."""
    hass = FakeHass()
    defaults = {
        FAN: "on",
        HUM_BATH: "45",
        HUM_KITCHEN: "35",
        CO2: "600",
        AWAY: "off",
        SUMMER: "off",
        OUTSIDE: "10",
        INCOMING: "20",
    }
    defaults.update(states or {})
    for entity_id, state in defaults.items():
        if state is not None:
            hass.states.set(entity_id, state)
    ctrl = controller_mod.SmartKwlController(hass, _entry(**overrides))
    hour, minute = (int(p) for p in at.split(":"))
    fixed = _dt.datetime(2026, 12, 11, hour, minute, tzinfo=UTC)
    return hass, ctrl, fixed


def _compute(states=None, at="12:00", **overrides):
    hass, ctrl, fixed = _make(states, at, **overrides)
    dt_util = controller_mod.dt_util
    original_now = dt_util.now
    dt_util.now = lambda: fixed
    try:
        evaluation = ctrl._compute_target()
    finally:
        dt_util.now = original_now
    return ctrl, evaluation


def _decision(evaluation):
    d = evaluation.decision
    return (d.level, d.percentage, d.reason, d.sensor_value, d.sensor_threshold)


def _status(ctrl):
    s = ctrl.status
    return (s["humidity_combined"], s["co2_combined"], s["summer_mode_active"], s["night_mode_active"])


# --------------------------------------------------------------------------- day


def test_idle_default():
    ctrl, ev = _compute()
    assert _decision(ev) == (3, 38, "idle_base_default", None, None)
    assert ev.detail_lines == [
        "summer_heat_check | outside=10.00 | incoming=20.00 | delta=-10.00 | threshold=5.00 | active=no | base_level=3",
        "humidity_check | sensor=sensor.humidity_bath | min=50.00 | max=70.00 | measured=45.00 | result=0.00",
        "humidity_check | sensor=sensor.humidity_kitchen | min=40.00 | max=80.00 | measured=35.00 | result=0.00",
        "humidity_check | group_worst_result=0.00",
        "co2_check | sensor=sensor.co2_living | min=800.00 | max=1200.00 | measured=600.00 | result=0.00",
        "co2_check | group_worst_result=0.00",
        "summary | base_level=3 | humidity_ratio=0.00 | co2_ratio=0.00 | demand_ratio=0.00 | pre_night_level=3",
        "summer_check | sensor=binary_sensor.summer | active=no",
        "night_check | active=no",
        "target | level=3 | percentage=38 | reason=idle_base_default",
    ]
    # Both humidity sensors at ratio 0: the later one (ratio >= group ratio) is shown.
    assert _status(ctrl) == (35.0, 600.0, False, False)


def test_humidity_demand():
    ctrl, ev = _compute({HUM_BATH: "60"})  # ratio 0.5 -> 3 + round(0.5 * 5) = 5
    assert _decision(ev) == (5, 62, "humidity_base_default", 60.0, 70.0)
    assert ev.detail_lines[1] == (
        "humidity_check | sensor=sensor.humidity_bath | min=50.00 | max=70.00 | measured=60.00 | result=0.50"
    )
    assert ev.detail_lines[3] == "humidity_check | group_worst_result=0.50"
    assert ev.detail_lines[6] == (
        "summary | base_level=3 | humidity_ratio=0.50 | co2_ratio=0.00 | demand_ratio=0.50 | pre_night_level=5"
    )
    assert ev.detail_lines[-1] == "target | level=5 | percentage=62 | reason=humidity_base_default"
    # The bath sensor has the highest ratio, the kitchen sensor (ratio 0 < 0.5) is not shown.
    assert _status(ctrl) == (60.0, 600.0, False, False)


def test_co2_demand_wins_over_humidity():
    ctrl, ev = _compute({HUM_BATH: "55", CO2: "1100"})  # 0.25 vs 0.75 -> 3 + round(3.75) = 7
    assert _decision(ev) == (7, 88, "co2_base_default", 1100.0, 1200.0)
    assert _status(ctrl) == (55.0, 1100.0, False, False)


def test_equal_ratios_prefer_humidity():
    _ctrl, ev = _compute({HUM_BATH: "60", CO2: "1000"})  # 0.5 and 0.5
    assert _decision(ev) == (5, 62, "humidity_base_default", 60.0, 70.0)


def test_small_demand_rounds_to_base_is_idle():
    _ctrl, ev = _compute({HUM_BATH: "51"})  # ratio 0.05 -> round(0.25) = 0
    assert _decision(ev) == (3, 38, "idle_base_default", None, None)
    assert ev.detail_lines[6] == (
        "summary | base_level=3 | humidity_ratio=0.05 | co2_ratio=0.00 | demand_ratio=0.05 | pre_night_level=3"
    )


def test_values_exactly_on_thresholds():
    _ctrl, ev = _compute({HUM_BATH: "50", HUM_KITCHEN: "40", CO2: "800"})
    assert _decision(ev) == (3, 38, "idle_base_default", None, None)
    _ctrl, ev = _compute({HUM_BATH: "70"})
    assert _decision(ev) == (8, 100, "humidity_base_default", 70.0, 70.0)
    assert ev.detail_lines[1].endswith("measured=70.00 | result=1.00")
    _ctrl, ev = _compute({CO2: "1500"})
    assert _decision(ev) == (8, 100, "co2_base_default", 1500.0, 1200.0)


def test_unavailable_invalid_and_missing_sensors():
    ctrl, ev = _compute({HUM_BATH: "unavailable", HUM_KITCHEN: "abc", CO2: None})
    assert _decision(ev) == (3, 38, "idle_base_default", None, None)
    assert ev.detail_lines[1:6] == [
        "humidity_check | sensor=sensor.humidity_bath | min=50.00 | max=70.00 | measured=unavailable | result=skipped",
        "humidity_check | sensor=sensor.humidity_kitchen | min=40.00 | max=80.00 | measured=abc | result=invalid",
        "humidity_check | group_worst_result=0.00",
        "co2_check | sensor=sensor.co2_living | min=800.00 | max=1200.00 | measured=unavailable | result=skipped",
        "co2_check | group_worst_result=0.00",
    ]
    assert _status(ctrl) == (None, None, False, False)
    assert HUM_BATH in ctrl._warned_unavailable
    assert CO2 in ctrl._warned_unavailable
    assert HUM_KITCHEN in ctrl._warned_invalid


def test_unknown_sensor_state_is_skipped():
    _ctrl, ev = _compute({HUM_BATH: "unknown", HUM_KITCHEN: "79"})
    assert ev.detail_lines[1].endswith("measured=unavailable | result=skipped")
    assert _decision(ev)[2] == "humidity_base_default"


def test_no_sensors_configured():
    ctrl, ev = _compute(**{const.CONF_HUMIDITY_CONFIGS: [], const.CONF_CO2_CONFIGS: []})
    assert ev.detail_lines[1:5] == [
        "humidity_check | sensor=none | result=not_configured",
        "humidity_check | group_worst_result=0.00",
        "co2_check | sensor=none | result=not_configured",
        "co2_check | group_worst_result=0.00",
    ]
    assert _decision(ev) == (3, 38, "idle_base_default", None, None)
    assert _status(ctrl) == (None, None, False, False)


def test_sensor_with_min_equal_max_is_a_switch():
    cfg = [{"entity_id": HUM_BATH, "min": 60.0, "max": 60.0}]
    _ctrl, ev = _compute({HUM_BATH: "59.9"}, **{const.CONF_HUMIDITY_CONFIGS: cfg})
    assert _decision(ev)[0] == 3
    _ctrl, ev = _compute({HUM_BATH: "60"}, **{const.CONF_HUMIDITY_CONFIGS: cfg})
    assert _decision(ev) == (8, 100, "humidity_base_default", 60.0, 60.0)


def test_min_greater_than_max_returns_none():
    ctrl, ev = _compute(**{const.CONF_MIN_FAN_LEVEL: 5, const.CONF_MAX_FAN_LEVEL: 4})
    assert ev is None
    assert _status(ctrl) == (None, None, False, False)


def test_default_level_is_clamped_to_bounds():
    _ctrl, ev = _compute(**{const.CONF_DEFAULT_FAN_LEVEL: 12})
    assert _decision(ev) == (8, 100, "idle_base_default", None, None)
    _ctrl, ev = _compute(**{const.CONF_DEFAULT_FAN_LEVEL: 0, const.CONF_MIN_FAN_LEVEL: 2})
    assert _decision(ev) == (2, 25, "idle_base_default", None, None)


# -------------------------------------------------------------------------- away


def test_away_mode():
    ctrl, ev = _compute({AWAY: "on"})
    assert _decision(ev) == (2, 25, "idle_base_away", None, None)
    assert ev.detail_lines[0].endswith("active=no | base_level=2")
    ctrl, ev = _compute({AWAY: "on", CO2: "1000"})  # 2 + round(0.5 * 6) = 5
    assert _decision(ev) == (5, 62, "co2_base_away", 1000.0, 1200.0)


def test_away_disabled_or_sensor_unavailable():
    _ctrl, ev = _compute({AWAY: "on"}, **{const.CONF_AWAY_ENABLED: False})
    assert _decision(ev)[2] == "idle_base_default"
    _ctrl, ev = _compute({AWAY: "unavailable"})
    assert _decision(ev)[2] == "idle_base_default"
    _ctrl, ev = _compute({AWAY: None})
    assert _decision(ev)[2] == "idle_base_default"


# ------------------------------------------------------------------- summer heat


def test_summer_heat_lowers_base():
    ctrl, ev = _compute({OUTSIDE: "30", INCOMING: "22"})
    assert ev.detail_lines[0] == (
        "summer_heat_check | outside=30.00 | incoming=22.00 | delta=8.00 | threshold=5.00 | active=yes | base_level=1"
    )
    assert _decision(ev) == (1, 12, "summer_heat_base_default", None, None)


def test_summer_heat_delta_exactly_on_threshold_is_inactive():
    _ctrl, ev = _compute({OUTSIDE: "27", INCOMING: "22"})
    assert "| active=no | base_level=3" in ev.detail_lines[0]


def test_summer_heat_with_demand():
    _ctrl, ev = _compute({OUTSIDE: "30", INCOMING: "22", HUM_BATH: "60"})  # 1 + round(0.5 * 7) = 5
    assert _decision(ev) == (5, 62, "humidity_base_default", 60.0, 70.0)


def test_summer_heat_ignored_when_away_or_temperature_missing():
    _ctrl, ev = _compute({OUTSIDE: "30", INCOMING: "22", AWAY: "on"})
    assert "| active=no | base_level=2" in ev.detail_lines[0]
    _ctrl, ev = _compute({OUTSIDE: "unavailable", INCOMING: "22"})
    assert ev.detail_lines[0] == (
        "summer_heat_check | outside=unavailable | incoming=22.00 | delta=0.00 | threshold=5.00 | active=no | base_level=3"
    )
    _ctrl, ev = _compute({OUTSIDE: "30", INCOMING: "warm"})
    assert "| incoming=unavailable | delta=0.00 |" in ev.detail_lines[0]


def test_summer_mode_sensor_status():
    ctrl, ev = _compute({SUMMER: "on"})
    assert ev.detail_lines[7] == "summer_check | sensor=binary_sensor.summer | active=yes"
    assert _status(ctrl)[2] is True
    ctrl, ev = _compute(**{const.CONF_SUMMER_MODE_SENSOR: None})
    assert ev.detail_lines[7] == "summer_check | sensor=none | active=no"


# ------------------------------------------------------------------------- night


def test_night_ignores_humidity_and_co2():
    ctrl, ev = _compute({HUM_BATH: "70", CO2: "1200"}, at="23:00")
    assert _decision(ev) == (3, 38, "night", None, None)
    assert ev.detail_lines[-4:] == [
        "summer_check | sensor=binary_sensor.summer | active=no",
        "night_check | active=yes | summer_mode=off",
        "night_result | target_level=3 | night_max=4",
        "target | level=3 | percentage=38 | reason=night",
    ]
    assert ev.detail_lines[6] == (
        "summary | base_level=3 | humidity_ratio=1.00 | co2_ratio=1.00 | demand_ratio=1.00 | pre_night_level=8"
    )
    assert _status(ctrl) == (70.0, 1200.0, False, True)


def test_night_summer_level_capped_by_night_max():
    _ctrl, ev = _compute({SUMMER: "on"}, at="02:30")
    assert _decision(ev) == (4, 50, "night_summer", None, None)
    assert ev.detail_lines[-3:] == [
        "night_check | active=yes | summer_mode=on",
        "night_result | target_level=4 | night_max=4",
        "target | level=4 | percentage=50 | reason=night_summer",
    ]


def test_night_default_capped_by_night_max():
    _ctrl, ev = _compute(at="23:00", **{const.CONF_DEFAULT_FAN_LEVEL: 6})
    assert _decision(ev) == (4, 50, "night", None, None)


def test_night_uses_default_level_even_when_away():
    _ctrl, ev = _compute({AWAY: "on"}, at="23:00")
    assert _decision(ev) == (3, 38, "night", None, None)


def test_night_window_over_midnight_boundaries():
    assert _decision(_compute(at="22:00")[1])[2] == "night"
    assert _decision(_compute(at="21:59")[1])[2] == "idle_base_default"
    assert _decision(_compute(at="00:00")[1])[2] == "night"
    assert _decision(_compute(at="05:59")[1])[2] == "night"
    assert _decision(_compute(at="06:00")[1])[2] == "idle_base_default"


def test_night_window_same_day_and_disabled():
    same_day = {const.CONF_NIGHT_START: "01:00:00", const.CONF_NIGHT_END: "05:00:00"}
    assert _decision(_compute(at="01:00", **same_day)[1])[2] == "night"
    assert _decision(_compute(at="05:00", **same_day)[1])[2] == "idle_base_default"
    assert _decision(_compute(at="23:00", **same_day)[1])[2] == "idle_base_default"
    ctrl, ev = _compute(at="23:00", **{const.CONF_NIGHT_ENABLED: False})
    assert _decision(ev)[2] == "idle_base_default"
    assert _status(ctrl)[3] is False


# ---------------------------------------------------------------- manual override


def test_manual_override_active_replaces_decision():
    hass, ctrl, _fixed = _make()
    now = _dt.datetime(2026, 12, 11, 12, 0, tzinfo=UTC)
    until = now + _dt.timedelta(hours=2)
    ctrl._set_override_state(6, until)
    auto = controller_mod.ControlDecision(level=3, percentage=38, reason="idle_base_default")
    lines = []
    decision = ctrl._apply_manual_constraints(auto, now, lines)
    assert (decision.level, decision.percentage, decision.reason, decision.sensor_value) == (
        6, 75, "manual_override", None
    )
    assert lines == ["manual_override | active=yes | level=6 | until=%s" % until.isoformat()]
    assert ctrl.status["manual_override_active"] is True
    assert ctrl.status["manual_override_level"] == 6
    assert ctrl.status["manual_override_until"] == until.isoformat()
    assert hass.created == []


def test_manual_override_level_is_clamped():
    _hass, ctrl, _fixed = _make()
    now = _dt.datetime(2026, 12, 11, 12, 0, tzinfo=UTC)
    ctrl._set_override_state(11, now + _dt.timedelta(minutes=1))
    auto = controller_mod.ControlDecision(level=3, percentage=38, reason="idle_base_default")
    lines = []
    decision = ctrl._apply_manual_constraints(auto, now, lines)
    assert (decision.level, decision.percentage) == (8, 100)
    assert ctrl.status["manual_override_level"] == 8


def test_manual_override_expiry():
    hass, ctrl, _fixed = _make()
    now = _dt.datetime(2026, 12, 11, 12, 0, tzinfo=UTC)
    ctrl._set_override_state(6, now)  # expires exactly now
    auto = controller_mod.ControlDecision(level=3, percentage=38, reason="idle_base_default", sensor_value=1.0)
    lines = []
    decision = ctrl._apply_manual_constraints(auto, now, lines)
    assert decision is auto
    assert lines == ["manual_override | active=no | reason=expired"]
    assert ctrl.status["manual_override_active"] is False
    assert ctrl.status["manual_override_level"] is None
    assert ctrl.status["manual_override_until"] is None
    assert ctrl._manual_override_until is None
    assert hass.created == []  # no store in this setup


def test_no_override_keeps_decision():
    _hass, ctrl, _fixed = _make()
    auto = controller_mod.ControlDecision(level=3, percentage=38, reason="idle_base_default")
    lines = []
    assert ctrl._apply_manual_constraints(auto, _dt.datetime.now(UTC), lines) is auto
    assert lines == []


if __name__ == "__main__":
    for name, func in list(globals().items()):
        if name.startswith("test_") and callable(func):
            func()
            print("ok", name)
