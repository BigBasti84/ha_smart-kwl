"""Unit tests for the pure control rules in rules.py (no Home Assistant needed)."""

from __future__ import annotations

import datetime as _dt
import importlib
import types

import conftest  # noqa: F401  (registers the sk_pkg package)

rules = importlib.import_module("sk_pkg.rules")

UTC = _dt.timezone.utc


def _cfg(**overrides):
    values = dict(
        min_level=1,
        max_level=8,
        default_level=3,
        away_enabled=True,
        away_level=2,
        night_enabled=False,
        night_start=_dt.time(22, 0),
        night_end=_dt.time(6, 0),
        night_max_level=4,
        night_summer_level=5,
        summer_heat_delta=5.0,
        summer_heat_level=1,
        summer_mode_sensor="binary_sensor.summer",
    )
    values.update(overrides)
    return types.SimpleNamespace(**values)


def _sensor(entity_id="sensor.h", minimum=50.0, maximum=70.0):
    return rules.SensorThreshold(entity_id, minimum, maximum)


def _group(kind="humidity", *readings):
    return rules.evaluate_sensor_group(kind, [rules.SensorReading(s, v) for s, v in readings])


def _inputs(humidity=None, co2=None, **overrides):
    values = dict(
        away_state="off",
        summer_mode_state="off",
        outside_state="10",
        incoming_state="20",
        humidity=humidity or _group("humidity"),
        co2=co2 or _group("co2"),
        local_time=_dt.time(12, 0),
    )
    values.update(overrides)
    return rules.RuleInputs(**values)


# ------------------------------------------------------------------ helpers


def test_scale_to_unit():
    assert rules.scale_to_unit(50, 50, 70) == 0.0
    assert rules.scale_to_unit(49, 50, 70) == 0.0
    assert rules.scale_to_unit(60, 50, 70) == 0.5
    assert rules.scale_to_unit(70, 50, 70) == 1.0
    assert rules.scale_to_unit(90, 50, 70) == 1.0
    # min >= max: a switch at max
    assert rules.scale_to_unit(59.9, 60, 60) == 0.0
    assert rules.scale_to_unit(60, 60, 60) == 1.0
    assert rules.scale_to_unit(45, 60, 50) == 0.0
    assert rules.scale_to_unit(55, 60, 50) == 1.0


def test_level_percentage_conversion():
    assert rules.level_to_percentage(3, 8) == 38
    assert rules.level_to_percentage(8, 8) == 100
    assert rules.level_to_percentage(0, 8) == 1  # never below 1 %
    assert rules.level_to_percentage(3, 0) == 0
    assert rules.percentage_to_level(38, 8) == 3
    assert rules.percentage_to_level(0, 8) == 0
    assert rules.percentage_to_level(150, 8) == 8
    assert rules.percentage_to_level(None, 8) is None
    assert rules.percentage_to_level(50, 0) is None


def test_parse_float_and_clamp():
    assert rules.parse_float("21.5") == 21.5
    assert rules.parse_float("abc") is None
    assert rules.parse_float(None) is None
    assert rules.clamp(0, 1, 8) == 1
    assert rules.clamp(9, 1, 8) == 8
    assert rules.clamp(5, 1, 8) == 5


def test_night_window_over_midnight():
    start, end = _dt.time(22, 0), _dt.time(6, 0)
    assert rules.is_night_active(True, start, end, _dt.time(22, 0)) is True
    assert rules.is_night_active(True, start, end, _dt.time(21, 59, 59)) is False
    assert rules.is_night_active(True, start, end, _dt.time(0, 0)) is True
    assert rules.is_night_active(True, start, end, _dt.time(5, 59, 59)) is True
    assert rules.is_night_active(True, start, end, _dt.time(6, 0)) is False
    assert rules.is_night_active(False, start, end, _dt.time(23, 0)) is False


def test_night_window_same_day_and_empty():
    start, end = _dt.time(1, 0), _dt.time(5, 0)
    assert rules.is_night_active(True, start, end, _dt.time(1, 0)) is True
    assert rules.is_night_active(True, start, end, _dt.time(5, 0)) is False
    assert rules.is_night_active(True, start, end, _dt.time(23, 0)) is False
    same = _dt.time(3, 0)
    assert rules.is_night_active(True, same, same, _dt.time(3, 0)) is False


# ------------------------------------------------------------ sensor groups


def test_group_not_configured():
    result = _group("co2")
    assert (result.ratio, result.value, result.low, result.high, result.invalid) == (0.0, None, None, None, [])
    assert result.lines == ["co2_check | sensor=none | result=not_configured", "co2_check | group_worst_result=0.00"]


def test_group_missing_and_invalid_sensors():
    a, b = _sensor("sensor.a"), _sensor("sensor.b")
    result = _group("humidity", (a, None), (b, "n/a"))
    assert result.ratio == 0.0
    assert result.value is None
    assert result.invalid == [("sensor.b", "n/a")]
    assert result.lines == [
        "humidity_check | sensor=sensor.a | min=50.00 | max=70.00 | measured=unavailable | result=skipped",
        "humidity_check | sensor=sensor.b | min=50.00 | max=70.00 | measured=n/a | result=invalid",
        "humidity_check | group_worst_result=0.00",
    ]


def test_group_worst_sensor_wins():
    a, b = _sensor("sensor.a", 50, 70), _sensor("sensor.b", 40, 80)
    result = _group("humidity", (a, "65"), (b, "50"))  # 0.75 vs 0.25
    assert result.ratio == 0.75
    assert (result.value, result.low, result.high) == (65.0, 50, 70)
    result = _group("humidity", (a, "55"), (b, "70"))  # 0.25 vs 0.75
    assert (result.value, result.high) == (70.0, 80)


def test_group_equal_ratio_shows_later_sensor():
    a, b = _sensor("sensor.a", 50, 70), _sensor("sensor.b", 40, 80)
    result = _group("humidity", (a, "45"), (b, "35"))  # both 0
    assert (result.ratio, result.value, result.high) == (0.0, 35.0, 80)


def test_group_values_on_thresholds():
    a = _sensor("sensor.a", 50, 70)
    assert _group("humidity", (a, "50")).ratio == 0.0
    assert _group("humidity", (a, "70")).ratio == 1.0
    assert _group("humidity", (a, "70")).lines[0].endswith("measured=70.00 | result=1.00")


# ----------------------------------------------------------- compute_target


def _decision(result):
    d = result.evaluation.decision
    return (d.level, d.percentage, d.reason, d.sensor_value, d.sensor_threshold)


def test_min_greater_than_max():
    assert rules.compute_target(_cfg(min_level=5, max_level=4), _inputs()) is None


def test_idle_and_base_clamping():
    result = rules.compute_target(_cfg(), _inputs())
    assert _decision(result) == (3, 38, "idle_base_default", None, None)
    assert (result.summer_mode_active, result.night_mode_active) == (False, False)
    assert _decision(rules.compute_target(_cfg(default_level=12), _inputs()))[0] == 8
    assert _decision(rules.compute_target(_cfg(default_level=0, min_level=2), _inputs()))[0] == 2


def test_humidity_and_co2_demand():
    hum = _group("humidity", (_sensor("sensor.h", 50, 70), "60"))  # 0.5
    co2 = _group("co2", (_sensor("sensor.c", 800, 1200), "1100"))  # 0.75
    result = rules.compute_target(_cfg(), _inputs(humidity=hum))
    assert _decision(result) == (5, 62, "humidity_base_default", 60.0, 70.0)
    assert result.humidity_combined == 60.0
    result = rules.compute_target(_cfg(), _inputs(humidity=hum, co2=co2))
    assert _decision(result) == (7, 88, "co2_base_default", 1100.0, 1200.0)
    co2_equal = _group("co2", (_sensor("sensor.c", 800, 1200), "1000"))  # 0.5 = humidity
    assert _decision(rules.compute_target(_cfg(), _inputs(humidity=hum, co2=co2_equal)))[2] == "humidity_base_default"


def test_demand_that_rounds_to_base_is_idle():
    hum = _group("humidity", (_sensor("sensor.h", 50, 70), "51"))
    assert _decision(rules.compute_target(_cfg(), _inputs(humidity=hum))) == (3, 38, "idle_base_default", None, None)


def test_away():
    assert _decision(rules.compute_target(_cfg(), _inputs(away_state="on")))[:3] == (2, 25, "idle_base_away")
    assert _decision(rules.compute_target(_cfg(away_enabled=False), _inputs(away_state="on")))[2] == "idle_base_default"
    assert _decision(rules.compute_target(_cfg(), _inputs(away_state=None)))[2] == "idle_base_default"


def test_summer_heat():
    result = rules.compute_target(_cfg(), _inputs(outside_state="30", incoming_state="22"))
    assert _decision(result)[:3] == (1, 12, "summer_heat_base_default")
    assert result.evaluation.detail_lines[0] == (
        "summer_heat_check | outside=30.00 | incoming=22.00 | delta=8.00 | threshold=5.00 | active=yes | base_level=1"
    )
    # exactly on the delta: not active
    assert _decision(rules.compute_target(_cfg(), _inputs(outside_state="27", incoming_state="22")))[0] == 3
    # missing temperature or away: not active
    result = rules.compute_target(_cfg(), _inputs(outside_state=None, incoming_state="22"))
    assert "outside=unavailable | incoming=22.00 | delta=0.00" in result.evaluation.detail_lines[0]
    assert _decision(rules.compute_target(_cfg(), _inputs(outside_state="30", incoming_state="22", away_state="on")))[0] == 2


def test_night_ignores_demand_and_caps_level():
    hum = _group("humidity", (_sensor("sensor.h", 50, 70), "70"))
    night = _cfg(night_enabled=True)
    result = rules.compute_target(night, _inputs(humidity=hum, local_time=_dt.time(23, 0)))
    assert _decision(result) == (3, 38, "night", None, None)
    assert result.night_mode_active is True
    assert result.evaluation.detail_lines[-3:] == [
        "night_check | active=yes | summer_mode=off",
        "night_result | target_level=3 | night_max=4",
        "target | level=3 | percentage=38 | reason=night",
    ]
    result = rules.compute_target(night, _inputs(summer_mode_state="on", local_time=_dt.time(2, 0)))
    assert _decision(result)[:3] == (4, 50, "night_summer")  # night_summer_level 5 capped to night max 4
    assert result.summer_mode_active is True
    result = rules.compute_target(_cfg(night_enabled=True, default_level=6), _inputs(local_time=_dt.time(23, 0)))
    assert _decision(result)[0] == 4
    result = rules.compute_target(night, _inputs(local_time=_dt.time(6, 0)))
    assert _decision(result)[2] == "idle_base_default"


def test_summer_check_line_without_sensor():
    result = rules.compute_target(_cfg(summer_mode_sensor=None), _inputs(summer_mode_state=None))
    assert "summer_check | sensor=none | active=no" in result.evaluation.detail_lines


# ---------------------------------------------------------- manual override


def _auto():
    return rules.ControlDecision(level=3, percentage=38, reason="idle_base_default")


def test_override_none():
    auto = _auto()
    result = rules.apply_manual_override(auto, None, None, _dt.datetime.now(UTC), 1, 8)
    assert (result.decision, result.state, result.detail_line) == (auto, rules.OVERRIDE_NONE, None)
    until = _dt.datetime.now(UTC) + _dt.timedelta(hours=1)
    assert rules.apply_manual_override(auto, None, until, _dt.datetime.now(UTC), 1, 8).state == rules.OVERRIDE_NONE


def test_override_active_and_clamped():
    now = _dt.datetime(2026, 12, 11, 12, 0, tzinfo=UTC)
    until = now + _dt.timedelta(microseconds=1)
    result = rules.apply_manual_override(_auto(), 6, until, now, 1, 8)
    assert result.state == rules.OVERRIDE_ACTIVE
    assert (result.decision.level, result.decision.percentage, result.decision.reason) == (6, 75, "manual_override")
    assert result.detail_line == "manual_override | active=yes | level=6 | until=%s" % until.isoformat()
    result = rules.apply_manual_override(_auto(), 11, until, now, 1, 8)
    assert (result.level, result.decision.level) == (8, 8)


def test_override_expiry():
    now = _dt.datetime(2026, 12, 11, 12, 0, tzinfo=UTC)
    auto = _auto()
    for until in (now, now - _dt.timedelta(hours=1)):
        result = rules.apply_manual_override(auto, 6, until, now, 1, 8)
        assert result.state == rules.OVERRIDE_EXPIRED
        assert result.decision is auto
        assert result.detail_line == "manual_override | active=no | reason=expired"


if __name__ == "__main__":
    for name, func in list(globals().items()):
        if name.startswith("test_") and callable(func):
            func()
            print("ok", name)
