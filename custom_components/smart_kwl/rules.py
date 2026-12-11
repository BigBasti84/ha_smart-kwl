"""Control rules of Smart KWL as pure functions.

No Home Assistant imports: the controller collects the inputs (config values,
sensor states as plain strings, local time, override state) and these
functions return the decision plus the check-log detail lines. That keeps the
rules testable without Home Assistant (tests/test_rules.py).
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, time
from typing import Protocol, Sequence

STATE_ON = "on"

OVERRIDE_NONE = "none"
OVERRIDE_ACTIVE = "active"
OVERRIDE_EXPIRED = "expired"


@dataclass(slots=True)
class ControlDecision:
    """Computed ventilation target."""

    level: int
    percentage: int
    reason: str
    sensor_value: float | None = None
    sensor_threshold: float | None = None


@dataclass(slots=True)
class ControlEvaluation:
    """Full control evaluation with details for diagnostics."""

    decision: ControlDecision
    detail_lines: list[str]


@dataclass(slots=True, frozen=True)
class SensorThreshold:
    """One configured humidity/CO2 sensor with its scaling range."""

    entity_id: str
    minimum: float
    maximum: float


@dataclass(slots=True, frozen=True)
class SensorReading:
    """A configured sensor with its current state.

    `state` is None when the entity is missing, unknown or unavailable.
    """

    sensor: SensorThreshold
    state: str | None


@dataclass(slots=True)
class SensorGroupResult:
    """Result of one sensor group (humidity or CO2)."""

    ratio: float
    lines: list[str]
    # Value and range of the sensor with the highest ratio (None if no valid value).
    value: float | None
    low: float | None
    high: float | None
    # (entity_id, raw state) of sensors with a non-numeric state.
    invalid: list[tuple[str, str]]


class RuleConfig(Protocol):
    """The config values the rules read (satisfied by controller.KwlConfig)."""

    min_level: int
    max_level: int
    default_level: int
    away_enabled: bool
    away_level: int
    night_enabled: bool
    night_start: time
    night_end: time
    night_max_level: int
    night_summer_level: int
    summer_heat_delta: float
    summer_heat_level: int
    summer_mode_sensor: str | None


@dataclass(slots=True, frozen=True)
class RuleInputs:
    """Current readings for one evaluation (states None = missing/unknown/unavailable)."""

    away_state: str | None
    summer_mode_state: str | None
    outside_state: str | None
    incoming_state: str | None
    humidity: SensorGroupResult
    co2: SensorGroupResult
    local_time: time


@dataclass(slots=True)
class TargetResult:
    """Evaluation plus the status values the entities show."""

    evaluation: ControlEvaluation
    humidity_combined: float | None
    co2_combined: float | None
    summer_mode_active: bool
    night_mode_active: bool


@dataclass(slots=True)
class OverrideResult:
    """Result of applying a timed manual override to the automatic decision."""

    decision: ControlDecision
    state: str  # OVERRIDE_NONE, OVERRIDE_ACTIVE or OVERRIDE_EXPIRED
    level: int | None = None
    detail_line: str | None = None


def clamp(value: int, minimum: int, maximum: int) -> int:
    return max(minimum, min(maximum, value))


def parse_float(raw: str | None) -> float | None:
    if raw is None:
        return None
    try:
        return float(raw)
    except (TypeError, ValueError):
        return None


def scale_to_unit(value: float, minimum: float, maximum: float) -> float:
    if maximum <= minimum:
        return 1.0 if value >= maximum else 0.0
    if value <= minimum:
        return 0.0
    if value >= maximum:
        return 1.0
    return (value - minimum) / (maximum - minimum)


def level_to_percentage(level: int, max_level: int) -> int:
    if max_level <= 0:
        return 0
    return max(1, min(100, int(round((level / max_level) * 100))))


def percentage_to_level(percentage: int | None, max_level: int) -> int | None:
    if percentage is None or max_level <= 0:
        return None
    return max(0, min(max_level, int(round((percentage / 100) * max_level))))


def is_night_active(enabled: bool, start: time, end: time, local_time: time) -> bool:
    """Night window [start, end); a window with start > end runs over midnight."""
    if not enabled:
        return False
    if start <= end:
        return start <= local_time < end
    return local_time >= start or local_time < end


def evaluate_sensor_group(kind: str, readings: Sequence[SensorReading]) -> SensorGroupResult:
    """Scale every sensor to 0..1 over its range; the group result is the highest ratio."""
    ratio = 0.0
    lines: list[str] = []
    invalid: list[tuple[str, str]] = []
    combined_value: float | None = None
    combined_low: float | None = None
    combined_high: float | None = None

    for reading in readings:
        entity_id = reading.sensor.entity_id
        min_v = reading.sensor.minimum
        max_v = reading.sensor.maximum
        if reading.state is None:
            lines.append(
                "%s_check | sensor=%s | min=%.2f | max=%.2f | measured=unavailable | result=skipped"
                % (kind, entity_id, min_v, max_v)
            )
            continue

        value = parse_float(reading.state)
        if value is None:
            invalid.append((entity_id, reading.state))
            lines.append(
                "%s_check | sensor=%s | min=%.2f | max=%.2f | measured=%s | result=invalid"
                % (kind, entity_id, min_v, max_v, reading.state)
            )
            continue

        sensor_ratio = scale_to_unit(value, min_v, max_v)
        ratio = max(ratio, sensor_ratio)
        if combined_value is None or sensor_ratio >= ratio:
            combined_value = value
            combined_low = min_v
            combined_high = max_v
        lines.append(
            "%s_check | sensor=%s | min=%.2f | max=%.2f | measured=%.2f | result=%.2f"
            % (kind, entity_id, min_v, max_v, value, sensor_ratio)
        )

    if not lines:
        lines.append("%s_check | sensor=none | result=not_configured" % kind)

    lines.append("%s_check | group_worst_result=%.2f" % (kind, ratio))
    return SensorGroupResult(ratio, lines, combined_value, combined_low, combined_high, invalid)


def compute_target(cfg: RuleConfig, inputs: RuleInputs) -> TargetResult | None:
    """Compute the target fan level from config and current readings.

    Order: base level (default or away), summer heat lowers the base, humidity
    and CO2 demand scale the level between base and max, night mode replaces
    the result with the fixed night level. Returns None if min > max level.
    """
    min_level = cfg.min_level
    max_level = cfg.max_level
    default_level = cfg.default_level

    if min_level > max_level:
        return None

    away_active = cfg.away_enabled and inputs.away_state == STATE_ON

    base_level = cfg.away_level if away_active else default_level
    base_level = clamp(base_level, min_level, max_level)

    summer_heat_delta = cfg.summer_heat_delta
    summer_heat_level = clamp(cfg.summer_heat_level, min_level, max_level)
    outside_temp = parse_float(inputs.outside_state)
    incoming_temp = parse_float(inputs.incoming_state)
    summer_heat_active = False
    if not away_active and outside_temp is not None and incoming_temp is not None:
        summer_heat_active = (outside_temp - incoming_temp) > summer_heat_delta
        if summer_heat_active:
            base_level = min(base_level, summer_heat_level)

    detail_lines: list[str] = []
    detail_lines.append(
        "summer_heat_check | outside=%s | incoming=%s | delta=%.2f | threshold=%.2f | active=%s | base_level=%s"
        % (
            "%.2f" % outside_temp if outside_temp is not None else "unavailable",
            "%.2f" % incoming_temp if incoming_temp is not None else "unavailable",
            (outside_temp - incoming_temp) if outside_temp is not None and incoming_temp is not None else 0.0,
            summer_heat_delta,
            "yes" if summer_heat_active else "no",
            base_level,
        )
    )
    humidity = inputs.humidity
    co2 = inputs.co2
    detail_lines.extend(humidity.lines)
    detail_lines.extend(co2.lines)

    demand_ratio = max(humidity.ratio, co2.ratio)

    sensor_reason = "idle"
    if humidity.ratio >= co2.ratio and humidity.ratio > 0:
        sensor_reason = "humidity"
    elif co2.ratio > 0:
        sensor_reason = "co2"

    target_level = base_level + int(round(demand_ratio * (max_level - base_level)))
    target_level = clamp(target_level, min_level, max_level)
    base_label = "away" if away_active else "default"
    reason = f"{sensor_reason}_base_{base_label}"
    if target_level <= base_level:
        reason = f"summer_heat_base_{base_label}" if summer_heat_active else f"idle_base_{base_label}"
    detail_lines.append(
        "summary | base_level=%s | humidity_ratio=%.2f | co2_ratio=%.2f | demand_ratio=%.2f | pre_night_level=%s"
        % (base_level, humidity.ratio, co2.ratio, demand_ratio, target_level)
    )

    summer_active = inputs.summer_mode_state == STATE_ON
    detail_lines.append(
        "summer_check | sensor=%s | active=%s"
        % (cfg.summer_mode_sensor or "none", "yes" if summer_active else "no")
    )

    night_active = is_night_active(cfg.night_enabled, cfg.night_start, cfg.night_end, inputs.local_time)
    if night_active:
        # Intentional (user decision on REVIEW.md B9): at night the target is
        # the fixed night/default level; humidity and CO2 demand is ignored so
        # the fan does not get louder during the night.
        night_target = default_level
        if summer_active:
            night_target = cfg.night_summer_level
            reason = "night_summer"
            detail_lines.append("night_check | active=yes | summer_mode=on")
        else:
            reason = "night"
            detail_lines.append("night_check | active=yes | summer_mode=off")

        night_max = clamp(cfg.night_max_level, min_level, max_level)
        night_target = clamp(night_target, min_level, night_max)
        target_level = night_target
        detail_lines.append("night_result | target_level=%s | night_max=%s" % (target_level, night_max))
    else:
        detail_lines.append("night_check | active=no")

    target_percentage = level_to_percentage(target_level, max_level)
    detail_lines.append("target | level=%s | percentage=%s | reason=%s" % (target_level, target_percentage, reason))

    sensor_value: float | None = None
    sensor_threshold: float | None = None
    if target_level > base_level and sensor_reason == "humidity":
        sensor_value = humidity.value
        sensor_threshold = humidity.high
    elif target_level > base_level and sensor_reason == "co2":
        sensor_value = co2.value
        sensor_threshold = co2.high

    return TargetResult(
        evaluation=ControlEvaluation(
            decision=ControlDecision(
                level=target_level,
                percentage=target_percentage,
                reason=reason,
                sensor_value=sensor_value,
                sensor_threshold=sensor_threshold,
            ),
            detail_lines=detail_lines,
        ),
        humidity_combined=humidity.value,
        co2_combined=co2.value,
        summer_mode_active=summer_active,
        night_mode_active=night_active,
    )


def apply_manual_override(
    decision: ControlDecision,
    override_level: int | None,
    override_until: datetime | None,
    now: datetime,
    min_level: int,
    max_level: int,
) -> OverrideResult:
    """Apply an active timed manual override (dashboard or hardware) to the automatic decision.

    Active while now < until: the override level (clamped) replaces the
    decision. From `until` on the override has expired and the automatic
    decision applies.
    """
    if override_until is None or override_level is None:
        return OverrideResult(decision=decision, state=OVERRIDE_NONE)

    if now < override_until:
        target_level = clamp(override_level, min_level, max_level)
        return OverrideResult(
            decision=ControlDecision(
                level=target_level,
                percentage=level_to_percentage(target_level, max_level),
                reason="manual_override",
            ),
            state=OVERRIDE_ACTIVE,
            level=target_level,
            detail_line="manual_override | active=yes | level=%s | until=%s"
            % (target_level, override_until.isoformat()),
        )

    return OverrideResult(
        decision=decision,
        state=OVERRIDE_EXPIRED,
        detail_line="manual_override | active=no | reason=expired",
    )
