"""Runtime controller for Smart KWL."""

from __future__ import annotations

import asyncio
import logging
from collections import deque
from dataclasses import dataclass
from datetime import datetime, time, timedelta
from types import MappingProxyType
from typing import Any, Callable, Mapping

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import STATE_OFF, STATE_ON, STATE_UNAVAILABLE, STATE_UNKNOWN
from homeassistant.core import CALLBACK_TYPE, Context, Event, HomeAssistant, State, callback
from homeassistant.helpers.event import async_call_later, async_track_state_change_event, async_track_time_interval
from homeassistant.util import dt as dt_util

from .const import (
    CONF_AWAY_ENABLED,
    CONF_AWAY_FAN_LEVEL,
    CONF_AWAY_SENSOR,
    CONF_CHECK_INTERVAL,
    CONF_CO2_CONFIGS,
    CONF_DEBUG_CHECK_LOG,
    CONF_DEFAULT_FAN_LEVEL,
    CONF_FAN_ENTITY,
    CONF_HUMIDITY_CONFIGS,
    CONF_INCOMING_TEMPERATURE_ENTITY,
    CONF_MANUAL_INCREASE_HOLD_HOURS,
    CONF_MANUAL_OVERRIDE_DEFAULT_HOURS,
    CONF_MAX_FAN_LEVEL,
    CONF_MIN_FAN_LEVEL,
    CONF_NIGHT_ENABLED,
    CONF_NIGHT_END,
    CONF_NIGHT_MAX_FAN_LEVEL,
    CONF_NIGHT_START,
    CONF_NIGHT_SUMMER_FAN_LEVEL,
    CONF_OUTSIDE_TEMPERATURE_ENTITY,
    CONF_SENSOR_ENTITY_ID,
    CONF_SENSOR_MAX,
    CONF_SENSOR_MIN,
    CONF_SUMMER_HEAT_DELTA,
    CONF_SUMMER_HEAT_FAN_LEVEL,
    CONF_SUMMER_MODE_SENSOR,
    DEFAULT_CHECK_INTERVAL,
    DEFAULT_DEBUG_CHECK_LOG,
    DEFAULT_MANUAL_INCREASE_HOLD_HOURS,
    DEFAULT_MANUAL_OVERRIDE_DEFAULT_HOURS,
    DEFAULT_NIGHT_END,
    DEFAULT_NIGHT_START,
    DEFAULT_SUMMER_HEAT_DELTA,
    DEFAULT_SUMMER_HEAT_FAN_LEVEL,
)
from .filter_store import FilterStore, parse_last_cleaned
from .override_store import OverrideStore

_LOGGER = logging.getLogger(__name__)

# Number of entries kept in the change_history attribute (the dashboard shows 5).
CHANGE_HISTORY_SIZE = 5
# Number of check runs kept in check_history when the debug option is on.
CHECK_HISTORY_SIZE = 10
# Contexts of our own fan writes that are remembered for origin detection.
OWN_CONTEXT_MEMORY = 20
# State events of the humidity/CO2/away/summer sensors are collected for this
# many seconds and then handled by ONE recalculation. Events of the fan entity
# and user actions are never debounced.
SENSOR_DEBOUNCE_SECONDS = 3
# Status keys that only sensor.check_log shows. They change on every check and
# must not make the other entities write their state again.
CHECK_LOG_ONLY_STATUS_KEYS = frozenset(
    {"last_check_at", "last_action_line", "last_check_lines", "check_history"}
)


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
class KwlConfig:
    """Config entry data/options, parsed once per setup.

    The entry is reloaded on every options change (update listener in
    __init__.py), so parsing once at controller creation is sufficient.
    """

    fan_entity: str | None
    min_level: int
    max_level: int
    default_level: int
    away_enabled: bool
    away_sensor: str | None
    away_level: int
    night_enabled: bool
    night_start: time
    night_end: time
    night_max_level: int
    night_summer_level: int
    summer_heat_delta: float
    summer_heat_level: int
    summer_mode_sensor: str | None
    outside_entity: str | None
    incoming_entity: str | None
    check_interval: int
    hardware_hold_hours: int
    override_default_hours: int
    humidity_sensors: tuple[SensorThreshold, ...]
    co2_sensors: tuple[SensorThreshold, ...]
    debug_check_log: bool

    @classmethod
    def from_entry(cls, entry: ConfigEntry) -> KwlConfig:
        merged: dict[str, Any] = {**entry.data, **entry.options}

        def _int(key: str, default: Any) -> int:
            return int(merged.get(key, default))

        min_level = _int(CONF_MIN_FAN_LEVEL, 1)
        max_level = _int(CONF_MAX_FAN_LEVEL, 8)
        default_level = _int(CONF_DEFAULT_FAN_LEVEL, min_level)

        return cls(
            fan_entity=merged.get(CONF_FAN_ENTITY),
            min_level=min_level,
            max_level=max_level,
            default_level=default_level,
            away_enabled=bool(merged.get(CONF_AWAY_ENABLED, False)),
            away_sensor=merged.get(CONF_AWAY_SENSOR),
            away_level=_int(CONF_AWAY_FAN_LEVEL, min_level),
            night_enabled=bool(merged.get(CONF_NIGHT_ENABLED, False)),
            night_start=_parse_time(merged.get(CONF_NIGHT_START, DEFAULT_NIGHT_START), DEFAULT_NIGHT_START),
            night_end=_parse_time(merged.get(CONF_NIGHT_END, DEFAULT_NIGHT_END), DEFAULT_NIGHT_END),
            night_max_level=_int(CONF_NIGHT_MAX_FAN_LEVEL, max_level),
            night_summer_level=_int(CONF_NIGHT_SUMMER_FAN_LEVEL, default_level),
            summer_heat_delta=float(merged.get(CONF_SUMMER_HEAT_DELTA, DEFAULT_SUMMER_HEAT_DELTA)),
            summer_heat_level=_int(CONF_SUMMER_HEAT_FAN_LEVEL, DEFAULT_SUMMER_HEAT_FAN_LEVEL),
            summer_mode_sensor=merged.get(CONF_SUMMER_MODE_SENSOR),
            outside_entity=merged.get(CONF_OUTSIDE_TEMPERATURE_ENTITY),
            incoming_entity=merged.get(CONF_INCOMING_TEMPERATURE_ENTITY),
            check_interval=_int(CONF_CHECK_INTERVAL, DEFAULT_CHECK_INTERVAL),
            hardware_hold_hours=max(1, min(24, _int(CONF_MANUAL_INCREASE_HOLD_HOURS, DEFAULT_MANUAL_INCREASE_HOLD_HOURS))),
            override_default_hours=_int(CONF_MANUAL_OVERRIDE_DEFAULT_HOURS, DEFAULT_MANUAL_OVERRIDE_DEFAULT_HOURS),
            humidity_sensors=_sensor_thresholds(merged.get(CONF_HUMIDITY_CONFIGS, [])),
            co2_sensors=_sensor_thresholds(merged.get(CONF_CO2_CONFIGS, [])),
            debug_check_log=bool(merged.get(CONF_DEBUG_CHECK_LOG, DEFAULT_DEBUG_CHECK_LOG)),
        )


def _parse_time(value: Any, fallback: str) -> time:
    if isinstance(value, time):
        return value
    try:
        return time.fromisoformat(str(value))
    except ValueError:
        _LOGGER.warning("Smart KWL: invalid night time %r, using %s", value, fallback)
        return time.fromisoformat(fallback)


def _sensor_thresholds(configs: list[dict[str, Any]]) -> tuple[SensorThreshold, ...]:
    return tuple(
        SensorThreshold(
            entity_id=cfg[CONF_SENSOR_ENTITY_ID],
            minimum=float(cfg.get(CONF_SENSOR_MIN, 0.0)),
            maximum=float(cfg.get(CONF_SENSOR_MAX, 100.0)),
        )
        for cfg in configs
        if cfg.get(CONF_SENSOR_ENTITY_ID)
    )


class SmartKwlController:
    """Evaluate configured sensors and drive the target fan entity."""

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        self.hass = hass
        self.entry = entry
        self.config = KwlConfig.from_entry(entry)
        self._unsub_state: CALLBACK_TYPE | None = None
        self._unsub_interval: CALLBACK_TYPE | None = None
        self._unsub_post_start_check: CALLBACK_TYPE | None = None
        self._unsub_debounce: CALLBACK_TYPE | None = None
        self._last_apply: datetime | None = None
        self._last_level: int | None = None
        self._last_commanded_level: int | None = None
        self._listeners: list[Callable[[], None]] = []
        # Listeners that are called on every notify (sensor.check_log).
        self._always_listeners: list[Callable[[], None]] = []
        # What the entities showed at the last full notify (None = notify all).
        self._notified_snapshot: dict[str, Any] | None = None
        self._warned_unavailable: set[str] = set()
        self._warned_invalid: set[str] = set()
        self._filter_store: FilterStore | None = None
        self._override_store: OverrideStore | None = None
        self._last_fan_change_hardware: bool = False
        # Context ids of our own fan service calls (B2: exact own-write detection).
        self._own_context_ids: deque[str] = deque(maxlen=OWN_CONTEXT_MEMORY)
        # B1: serialize fan writes and coalesce recalculation requests.
        self._write_lock = asyncio.Lock()
        self._recalc_running = False
        self._recalc_pending = False
        self._recalc_pending_force = False
        self._manual_override_until: datetime | None = None
        self._manual_override_level: int | None = None
        self._pending_manual_override_level: int = self.config.default_level
        self._pending_manual_override_hours: int = self.config.override_default_hours
        self._status: dict[str, Any] = {
            "last_reason": "init",
            "target_level": None,
            "humidity_combined": None,
            "co2_combined": None,
            "summer_mode_active": False,
            "night_mode_active": False,
            "last_apply_success": None,
            "last_error": None,
            "last_apply": None,
            "last_check_at": None,
            "last_action_line": "",
            "last_check_lines": [],
            "check_history": [],
            "change_history": [],
            "manual_override_active": False,
            "manual_override_level": None,
            "manual_override_until": None,
            "manual_override_pending_level": self._pending_manual_override_level,
            "manual_override_pending_hours": self._pending_manual_override_hours,
            "filter_last_cleaned": None,
            "filter_days_since_cleaning": None,
        }

    async def async_start(self) -> None:
        """Start tracking configured entities and periodic checks."""
        cfg = self.config
        self._pending_manual_override_level = max(cfg.min_level, min(cfg.max_level, self._pending_manual_override_level))
        self._pending_manual_override_hours = max(1, min(24, self._pending_manual_override_hours))
        self._status["manual_override_pending_level"] = self._pending_manual_override_level
        self._status["manual_override_pending_hours"] = self._pending_manual_override_hours

        self._filter_store = FilterStore(self.hass, self.entry.entry_id)
        await self._filter_store.async_load()
        self._update_filter_status()

        self._override_store = OverrideStore(self.hass, self.entry.entry_id)
        await self._override_store.async_load()
        # Restore a previously active timed override if it has not yet expired.
        saved_level = self._override_store.override_level
        saved_until = self._override_store.override_until
        if saved_level is not None and saved_until is not None:
            try:
                restored_until = datetime.fromisoformat(saved_until)
                # Make timezone-aware if necessary for comparison with utcnow().
                if restored_until.tzinfo is None:
                    restored_until = dt_util.as_utc(restored_until)
                if restored_until > dt_util.utcnow():
                    self._set_override_state(saved_level, restored_until)
                    _LOGGER.info(
                        "Smart KWL: restored manual override level=%s until=%s",
                        saved_level,
                        restored_until.isoformat(),
                    )
                else:
                    # Override expired while HA was offline — clear storage.
                    await self._override_store.async_clear_override()
            except (ValueError, TypeError):
                await self._override_store.async_clear_override()

        entities = [cfg.fan_entity]
        entities.extend(s.entity_id for s in cfg.humidity_sensors)
        entities.extend(s.entity_id for s in cfg.co2_sensors)
        if cfg.away_sensor:
            entities.append(cfg.away_sensor)
        if cfg.summer_mode_sensor:
            entities.append(cfg.summer_mode_sensor)

        interval = timedelta(seconds=cfg.check_interval)
        self._unsub_state = async_track_state_change_event(
            self.hass, [e for e in entities if e], self._async_handle_state_event
        )
        self._unsub_interval = async_track_time_interval(self.hass, self._async_handle_interval_event, interval)

        await self._async_recalculate(force=True)

        # Run a second verification shortly after startup/reload to catch
        # late-restored entity states and enforce target speed if needed.
        if self._unsub_post_start_check is not None:
            self._unsub_post_start_check()
        self._unsub_post_start_check = async_call_later(self.hass, 20, self._async_post_start_check)

    async def async_stop(self) -> None:
        """Stop tracking configured entities."""
        if self._unsub_state is not None:
            self._unsub_state()
            self._unsub_state = None
        if self._unsub_interval is not None:
            self._unsub_interval()
            self._unsub_interval = None
        if self._unsub_post_start_check is not None:
            self._unsub_post_start_check()
            self._unsub_post_start_check = None
        self._cancel_debounce()

    @callback
    def _async_post_start_check(self, _now) -> None:
        """Re-run enforcement check shortly after startup/reload."""
        self._unsub_post_start_check = None
        self._schedule_recalculate(force=True)

    def add_listener(self, listener: Callable[[], None], always: bool = False) -> Callable[[], None]:
        """Register a callback for state updates used by info entities.

        Listeners are called when the data shown by the entities has changed.
        With always=True the listener is called on every notify, also after an
        unchanged check (sensor.check_log: its state contains last_check_at).
        """
        listeners = self._always_listeners if always else self._listeners
        listeners.append(listener)
        # A new entity must get the next update in any case.
        self._notified_snapshot = None

        def _remove() -> None:
            if listener in listeners:
                listeners.remove(listener)

        return _remove

    @property
    def status(self) -> Mapping[str, Any]:
        """Return a read-only view of the controller status for entity diagnostics.

        A view instead of a copy: every entity reads this on each state write,
        and copying the dict (with its history lists) each time is wasted work.
        """
        return MappingProxyType(self._status)

    def fan_state(self) -> State | None:
        """Return current fan state."""
        return self._state(self.config.fan_entity)

    def level_bounds(self) -> tuple[int, int]:
        """Return configured minimum and maximum fan levels."""
        return (self.config.min_level, self.config.max_level)

    def current_percentage(self) -> int | None:
        """Return current effective fan percentage for diagnostics and entities."""
        return self._fan_percentage(self.config.fan_entity)

    def current_level(self) -> int | None:
        """Return current effective fan level."""
        return self._percentage_to_level(self.current_percentage(), self.config.max_level)

    def pending_manual_override_level(self) -> int:
        """Return configured pending manual override level."""
        return self._pending_manual_override_level

    def pending_manual_override_hours(self) -> int:
        """Return configured pending manual override duration in hours."""
        return self._pending_manual_override_hours

    def set_pending_manual_override_level(self, level: int) -> None:
        """Update pending manual override level for dashboard control."""
        min_level, max_level = self.level_bounds()
        self._pending_manual_override_level = max(min_level, min(max_level, int(level)))
        self._status["manual_override_pending_level"] = self._pending_manual_override_level
        self._notify()

    def set_pending_manual_override_hours(self, hours: int) -> None:
        """Update pending manual override duration in hours."""
        self._pending_manual_override_hours = max(1, min(24, int(hours)))
        self._status["manual_override_pending_hours"] = self._pending_manual_override_hours
        self._notify()

    def _set_override_state(self, level: int, until: datetime) -> None:
        """Mark a timed manual override as active (dashboard or hardware)."""
        self._manual_override_level = level
        self._manual_override_until = until
        self._status["manual_override_active"] = True
        self._status["manual_override_level"] = level
        self._status["manual_override_until"] = until.isoformat()

    def _clear_override_state(self) -> None:
        self._manual_override_until = None
        self._manual_override_level = None
        self._status["manual_override_active"] = False
        self._status["manual_override_level"] = None
        self._status["manual_override_until"] = None

    async def async_apply_manual_override(self) -> bool:
        """Activate a fixed manual fan level for the configured duration."""
        if self._status.get("manual_override_active"):
            return False

        async with self._write_lock:
            min_level, max_level = self.level_bounds()
            level = max(min_level, min(max_level, int(self._pending_manual_override_level)))
            hours = max(1, min(24, int(self._pending_manual_override_hours)))
            now = dt_util.utcnow()

            self._set_override_state(level, now + timedelta(hours=hours))
            until = self._manual_override_until

            # Persist so the override survives HA restarts.
            if self._override_store is not None:
                await self._override_store.async_save_override(level, until.isoformat())

            decision = ControlDecision(
                level=level,
                percentage=self._level_to_percentage(level, max_level),
                reason="manual_override",
            )

            fan_entity = self.config.fan_entity
            before_percentage = self._fan_percentage(fan_entity)
            before_level = self._percentage_to_level(before_percentage, max_level)

            self._last_commanded_level = level
            self._last_apply = now

            success = await self._apply_fan_level_with_verification(decision)
            after_percentage = self._fan_percentage(fan_entity)
            after_level = self._percentage_to_level(after_percentage, max_level)

            self._status["target_level"] = level
            self._status["last_reason"] = "manual_override"
            self._status["last_apply_success"] = success
            self._status["last_apply"] = now.isoformat()
            detail = ["manual_override | target_level=%s | duration_hours=%s" % (level, hours)]
            if success:
                self._last_level = after_level if after_level is not None else level
                self._last_commanded_level = self._last_level
                self._status["last_error"] = None
                detail.append("manual_override | active_until=%s" % until.isoformat())
                status = "applied"
            else:
                self._status["last_error"] = "failed_to_verify_fan_speed"
                status = "verification_failed"
            self._append_check_run(
                detail,
                self._action_line(before_level, before_percentage, after_level, after_percentage, "manual_override", status),
            )

        self._notify()
        return success

    async def async_cancel_manual_override(self) -> None:
        """Cancel manual override (dashboard or hardware) and resume automatic control immediately."""
        if not self._status.get("manual_override_active"):
            return

        self._clear_override_state()

        # Clear persisted override.
        if self._override_store is not None:
            await self._override_store.async_clear_override()

        self._append_check_run(
            ["manual_override | cancelled=yes"],
            self._action_line(
                self.current_level(),
                self.current_percentage(),
                self.current_level(),
                self.current_percentage(),
                "manual_override_cancel",
                "cancelled",
            ),
        )

        await self._async_recalculate(force=True)
        self._notify()

    async def async_mark_filters_cleaned(self) -> None:
        """Record that filters have been cleaned right now."""
        if self._filter_store is not None:
            await self._filter_store.async_mark_cleaned()
            self._update_filter_status()
            self._notify()

    def _update_filter_status(self) -> None:
        """Recompute the filter cleaning age from store data into _status."""
        if self._filter_store is None:
            return
        last_cleaned = parse_last_cleaned(self._filter_store.last_cleaned)
        if last_cleaned is None:
            days_since = None
            formatted = self._filter_store.last_cleaned  # unparsable: show raw value (or None)
        else:
            days_since = (dt_util.now() - last_cleaned).days
            formatted = dt_util.as_local(last_cleaned).strftime("%d-%m-%Y")
        self._status["filter_last_cleaned"] = formatted
        self._status["filter_days_since_cleaning"] = days_since

    def _entity_snapshot(self) -> dict[str, Any]:
        """Return everything the entities show, except the check-log-only values."""
        snapshot: dict[str, Any] = {
            key: value for key, value in self._status.items() if key not in CHECK_LOG_ONLY_STATUS_KEYS
        }
        # binary_sensor "Ventilation On" shows the fan state itself.
        fan_entity = self.config.fan_entity
        fan_state = self.hass.states.get(fan_entity) if fan_entity else None
        snapshot["_fan_state"] = fan_state.state if fan_state is not None else None
        return snapshot

    def _notify(self) -> None:
        """Update the entities: check-log listeners always, the others only on change."""
        for listener in list(self._always_listeners):
            listener()
        snapshot = self._entity_snapshot()
        if snapshot == self._notified_snapshot:
            return
        self._notified_snapshot = snapshot
        for listener in list(self._listeners):
            listener()

    def _handle_external_manual_change(
        self,
        observed_level: int | None,
        now: datetime,
        detail_lines: list[str],
    ) -> None:
        """Detect fan level changes made on the physical control unit.

        A hardware change starts the same timed manual override as the
        dashboard's "Apply Manual Override" button: level = the level selected
        on the unit, duration = option manual_increase_hold_hours (default 2 h).
        Increases and decreases behave the same. It replaces any active override.
        """
        if observed_level is None:
            return
        if self._last_level is None:
            self._last_level = observed_level
            return
        if observed_level == self._last_level:
            return

        if not self._last_fan_change_hardware:
            self._last_level = observed_level
            detail_lines.append(
                "manual_external | ignored=non_hardware_origin | observed_level=%s" % observed_level
            )
            return

        # Fallback guards for controller writes whose state update arrives
        # later with a fresh context (e.g. the next poll of the unit), which
        # the context check in _async_handle_state_event cannot recognise.
        if self._last_commanded_level is not None and observed_level == self._last_commanded_level:
            self._last_level = observed_level
            detail_lines.append(
                "manual_external | ignored=matches_commanded_level | observed_level=%s" % observed_level
            )
            return
        if (
            self._last_apply is not None
            and self._last_commanded_level is not None
            and now - self._last_apply <= timedelta(seconds=30)
        ):
            self._last_level = observed_level
            detail_lines.append(
                "manual_external | ignored=controller_applied_window | observed_level=%s" % observed_level
            )
            return

        previous_level = self._last_level
        min_level, max_level = self.level_bounds()
        level = max(min_level, min(max_level, observed_level))
        until = now + timedelta(hours=self.config.hardware_hold_hours)
        self._set_override_state(level, until)
        if self._override_store is not None:
            self.hass.async_create_task(self._override_store.async_save_override(level, until.isoformat()))

        change_reason = "manual_hardware_increase" if observed_level > previous_level else "manual_hardware_decrease"
        detail_lines.append(
            "manual_external | type=hardware_override | level=%s | until=%s" % (level, until.isoformat())
        )
        self._append_change_history_event(now.isoformat(), previous_level, observed_level, change_reason)

        self._last_level = observed_level
        # The unit already runs at this level; treat it as the commanded level.
        self._last_commanded_level = level

    def _apply_manual_constraints(
        self,
        decision: ControlDecision,
        now: datetime,
        detail_lines: list[str],
    ) -> ControlDecision:
        """Apply an active timed manual override (dashboard or hardware) to the automation decision."""
        if self._manual_override_until is None or self._manual_override_level is None:
            return decision

        min_level, max_level = self.level_bounds()
        if now < self._manual_override_until:
            target_level = max(min_level, min(max_level, self._manual_override_level))
            self._status["manual_override_active"] = True
            self._status["manual_override_level"] = target_level
            self._status["manual_override_until"] = self._manual_override_until.isoformat()
            detail_lines.append(
                "manual_override | active=yes | level=%s | until=%s"
                % (target_level, self._manual_override_until.isoformat())
            )
            return ControlDecision(
                level=target_level,
                percentage=self._level_to_percentage(target_level, max_level),
                reason="manual_override",
            )

        self._clear_override_state()
        detail_lines.append("manual_override | active=no | reason=expired")
        if self._override_store is not None:
            self.hass.async_create_task(self._override_store.async_clear_override())
        return decision

    @callback
    def _schedule_recalculate(self, force: bool) -> None:
        """Schedule recalculation on the Home Assistant event loop."""
        self.hass.async_create_task(self._async_recalculate(force=force))

    @callback
    def _async_handle_state_event(self, event: Event) -> None:
        fan_entity = self.config.fan_entity
        if fan_entity and event.data.get("entity_id") == fan_entity:
            new_state = event.data.get("new_state")
            if new_state is not None:
                context = new_state.context
                own_write = context is not None and (
                    context.id in self._own_context_ids
                    or (context.parent_id is not None and context.parent_id in self._own_context_ids)
                )
                # Own writes are recognised exactly by their Context and never
                # count as a hardware change. Changes by a user or an automation
                # (user_id/parent_id set) are not hardware either.
                self._last_fan_change_hardware = (
                    not own_write
                    and context is not None
                    and context.user_id is None
                    and context.parent_id is None
                )

            # Fan changes (hardware/manual detection) are handled immediately.
            # State changes only queue recalculation; min interval applies writes.
            self._schedule_recalculate(force=False)
            return

        # Humidity/CO2/away/summer sensors: collect the events of a short
        # window and run one recalculation for all of them. The window starts
        # with the first event and is not extended by later ones.
        if self._unsub_debounce is None:
            self._unsub_debounce = async_call_later(
                self.hass, SENSOR_DEBOUNCE_SECONDS, self._async_handle_debounce_elapsed
            )

    @callback
    def _async_handle_debounce_elapsed(self, _now) -> None:
        """Run the one recalculation for the sensor events of the last window."""
        self._unsub_debounce = None
        self._schedule_recalculate(force=False)

    def _cancel_debounce(self) -> None:
        if self._unsub_debounce is not None:
            self._unsub_debounce()
            self._unsub_debounce = None

    async def _async_handle_interval_event(self, now) -> None:
        await self._async_recalculate(force=False)

    async def _async_recalculate(self, force: bool) -> None:
        """Run a recalculation, coalescing requests that arrive while one is running.

        At most one run is active; any number of requests during a run result
        in exactly one follow-up run (forced if any request was forced).
        """
        self._recalc_pending_force = self._recalc_pending_force or force
        if self._recalc_running:
            self._recalc_pending = True
            return
        self._recalc_running = True
        try:
            while True:
                self._recalc_pending = False
                run_force = self._recalc_pending_force
                self._recalc_pending_force = False
                async with self._write_lock:
                    await self._async_recalculate_once(run_force)
                if not self._recalc_pending:
                    break
        finally:
            self._recalc_running = False

    async def _async_recalculate_once(self, force: bool) -> None:
        # This run reads all current sensor states, so it also covers the
        # sensor events collected so far (no await before the states are read).
        self._cancel_debounce()
        # Keep the filter day counter current.
        self._update_filter_status()
        evaluation = self._compute_target()
        if evaluation is None:
            return

        cfg = self.config
        decision = evaluation.decision
        fan_entity = cfg.fan_entity
        target_ready = self._is_target_entity_ready(fan_entity)
        before_percentage = self._fan_percentage(fan_entity) if target_ready else None
        before_level = self._percentage_to_level(before_percentage, cfg.max_level)

        now = dt_util.utcnow()
        self._handle_external_manual_change(before_level, now, evaluation.detail_lines)
        decision = self._apply_manual_constraints(decision, now, evaluation.detail_lines)

        self._status["target_level"] = decision.level
        self._status["last_reason"] = decision.reason

        def _finish(after_level: int | None, after_percentage: int | None, status: str) -> None:
            self._append_check_run(
                evaluation.detail_lines,
                self._action_line(
                    before_level,
                    before_percentage,
                    after_level,
                    after_percentage,
                    decision.reason,
                    status,
                    sensor_value=decision.sensor_value,
                    sensor_threshold=decision.sensor_threshold,
                ),
            )
            self._notify()

        if not target_ready:
            evaluation.detail_lines.append(
                "sync_check | target_entity=%s | ready=no | action=defer" % fan_entity
            )
            _finish(before_level, before_percentage, "target_not_ready")
            return

        # Compare computed target with currently observed fan level.
        actual_matches_target = before_level is not None and before_level == decision.level
        if not actual_matches_target:
            evaluation.detail_lines.append(
                "sync_check | expected_level=%s | observed_level=%s | action=force_apply"
                % (decision.level, self._fmt_level(before_level))
            )

        interval = timedelta(seconds=cfg.check_interval)
        if (
            not force
            and actual_matches_target
            and self._last_apply is not None
            and now - self._last_apply < interval
        ):
            after_percentage = self._fan_percentage(fan_entity)
            _finish(self._percentage_to_level(after_percentage, cfg.max_level), after_percentage, "skipped_interval")
            return

        if self._last_level == decision.level and actual_matches_target and not force:
            after_percentage = self._fan_percentage(fan_entity)
            _finish(self._percentage_to_level(after_percentage, cfg.max_level), after_percentage, "unchanged")
            return

        self._last_commanded_level = decision.level
        self._last_apply = now

        success = await self._apply_fan_level_with_verification(decision)
        after_percentage = self._fan_percentage(fan_entity)
        after_level = self._percentage_to_level(after_percentage, cfg.max_level)
        self._status["last_apply_success"] = success
        self._status["last_apply"] = now.isoformat()
        if success:
            self._last_level = after_level if after_level is not None else decision.level
            self._last_commanded_level = self._last_level
            self._status["last_error"] = None
            _finish(after_level, after_percentage, "applied")
        else:
            self._status["last_error"] = "failed_to_verify_fan_speed"
            _finish(after_level, after_percentage, "verification_failed")

    def _compute_target(self) -> ControlEvaluation | None:
        cfg = self.config
        min_level = cfg.min_level
        max_level = cfg.max_level
        default_level = cfg.default_level

        if min_level > max_level:
            return None

        away_sensor = self._state(cfg.away_sensor, warn_unavailable=False) if cfg.away_enabled else None
        away_active = cfg.away_enabled and away_sensor is not None and away_sensor.state == STATE_ON

        base_level = cfg.away_level if away_active else default_level
        base_level = max(min_level, min(max_level, base_level))

        summer_heat_delta = cfg.summer_heat_delta
        summer_heat_level = max(min_level, min(max_level, cfg.summer_heat_level))
        outside_state = self._state(cfg.outside_entity, warn_unavailable=False)
        incoming_state = self._state(cfg.incoming_entity, warn_unavailable=False)
        outside_temp = self._float_state(outside_state) if outside_state is not None else None
        incoming_temp = self._float_state(incoming_state) if incoming_state is not None else None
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
        humidity_ratio, humidity_lines, humidity_current, _humidity_low, humidity_high = self._evaluate_sensor_group(
            "humidity", cfg.humidity_sensors
        )
        co2_ratio, co2_lines, co2_current, _co2_low, co2_high = self._evaluate_sensor_group("co2", cfg.co2_sensors)
        detail_lines.extend(humidity_lines)
        detail_lines.extend(co2_lines)

        self._status["humidity_combined"] = humidity_current
        self._status["co2_combined"] = co2_current

        demand_ratio = max(humidity_ratio, co2_ratio)

        sensor_reason = "idle"
        if humidity_ratio >= co2_ratio and humidity_ratio > 0:
            sensor_reason = "humidity"
        elif co2_ratio > 0:
            sensor_reason = "co2"

        target_level = base_level + int(round(demand_ratio * (max_level - base_level)))
        target_level = max(min_level, min(max_level, target_level))
        base_label = "away" if away_active else "default"
        reason = f"{sensor_reason}_base_{base_label}"
        if target_level <= base_level:
            reason = f"summer_heat_base_{base_label}" if summer_heat_active else f"idle_base_{base_label}"
        detail_lines.append(
            "summary | base_level=%s | humidity_ratio=%.2f | co2_ratio=%.2f | demand_ratio=%.2f | pre_night_level=%s"
            % (base_level, humidity_ratio, co2_ratio, demand_ratio, target_level)
        )

        summer_state = self._state(cfg.summer_mode_sensor, warn_unavailable=False)
        summer_active = summer_state is not None and summer_state.state == STATE_ON
        self._status["summer_mode_active"] = summer_active
        detail_lines.append(
            "summer_check | sensor=%s | active=%s"
            % (cfg.summer_mode_sensor or "none", "yes" if summer_active else "no")
        )

        night_active = self._is_night_active()
        self._status["night_mode_active"] = night_active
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

            night_max = max(min_level, min(max_level, cfg.night_max_level))
            night_target = max(min_level, min(night_max, night_target))
            target_level = night_target
            detail_lines.append("night_result | target_level=%s | night_max=%s" % (target_level, night_max))
        else:
            detail_lines.append("night_check | active=no")

        target_percentage = self._level_to_percentage(target_level, max_level)
        detail_lines.append("target | level=%s | percentage=%s | reason=%s" % (target_level, target_percentage, reason))

        sensor_value: float | None = None
        sensor_threshold: float | None = None
        if target_level > base_level and sensor_reason == "humidity":
            sensor_value = humidity_current
            sensor_threshold = humidity_high
        elif target_level > base_level and sensor_reason == "co2":
            sensor_value = co2_current
            sensor_threshold = co2_high

        return ControlEvaluation(
            decision=ControlDecision(
                level=target_level,
                percentage=target_percentage,
                reason=reason,
                sensor_value=sensor_value,
                sensor_threshold=sensor_threshold,
            ),
            detail_lines=detail_lines,
        )

    def _is_night_active(self) -> bool:
        cfg = self.config
        if not cfg.night_enabled:
            return False

        start = cfg.night_start
        end = cfg.night_end
        now = dt_util.now().time()

        if start <= end:
            return start <= now < end
        return now >= start or now < end

    def _evaluate_sensor_group(
        self,
        kind: str,
        sensors: tuple[SensorThreshold, ...],
    ) -> tuple[float, list[str], float | None, float | None, float | None]:
        ratio = 0.0
        lines: list[str] = []
        combined_value: float | None = None
        combined_low: float | None = None
        combined_high: float | None = None

        for sensor in sensors:
            entity_id = sensor.entity_id
            min_v = sensor.minimum
            max_v = sensor.maximum
            state = self._state(entity_id)
            if state is None:
                lines.append(
                    "%s_check | sensor=%s | min=%.2f | max=%.2f | measured=unavailable | result=skipped"
                    % (kind, entity_id, min_v, max_v)
                )
                continue

            value = self._float_state(state)
            if value is None:
                self._warn_invalid_once(entity_id, f"Entity {entity_id} has non-numeric state '{state.state}'. Falling back to ignore this sensor until valid.")
                lines.append(
                    "%s_check | sensor=%s | min=%.2f | max=%.2f | measured=%s | result=invalid"
                    % (kind, entity_id, min_v, max_v, state.state)
                )
                continue

            sensor_ratio = self._scale_to_unit(value, min_v, max_v)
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
        return ratio, lines, combined_value, combined_low, combined_high

    async def _apply_fan_level_with_verification(self, decision: ControlDecision) -> bool:
        fan_entity = self.config.fan_entity
        if not fan_entity:
            _LOGGER.warning("No target entity configured. Cannot apply fan level.")
            return False

        # Try once and retry once if verification fails.
        for attempt in (1, 2):
            # Own Context per write so the resulting state change is recognised
            # as ours and never as a hardware change (B2).
            context = Context()
            self._own_context_ids.append(context.id)
            try:
                if fan_entity.startswith("fan."):
                    await self.hass.services.async_call(
                        "fan",
                        "set_percentage",
                        {"entity_id": fan_entity, "percentage": decision.percentage},
                        blocking=True,
                        context=context,
                    )
                elif fan_entity.startswith("climate."):
                    await self.hass.services.async_call(
                        "climate",
                        "set_fan_mode",
                        {"entity_id": fan_entity, "fan_mode": str(decision.level)},
                        blocking=True,
                        context=context,
                    )
                else:
                    _LOGGER.warning("Unsupported target entity domain for %s", fan_entity)
                    return False
            except Exception as err:  # pragma: no cover - defensive runtime fallback
                _LOGGER.warning("Failed to call service for %s: %s", fan_entity, err)
                continue

            await asyncio.sleep(1)

            actual_percentage = self._fan_percentage(fan_entity)
            if actual_percentage is not None and abs(actual_percentage - decision.percentage) <= 5:
                return True

            _LOGGER.warning(
                "Fan percentage verification failed on attempt %s for %s. Expected=%s, actual=%s",
                attempt,
                fan_entity,
                decision.percentage,
                actual_percentage,
            )

        return False

    def _fan_percentage(self, fan_entity: str | None) -> int | None:
        if not fan_entity:
            return None
        fan_state = self.hass.states.get(fan_entity)
        if fan_state is None:
            self._warn_unavailable_once(fan_entity, f"Target entity {fan_entity} is unavailable. Falling back until it returns.")
            return None
        self._clear_unavailable_warning(fan_entity)

        if fan_state.state == STATE_OFF:
            return 0

        max_level = self.config.max_level

        if fan_entity.startswith("climate."):
            raw_mode = fan_state.attributes.get("fan_mode")
            try:
                level = int(raw_mode)
            except (TypeError, ValueError):
                self._warn_invalid_once(
                    fan_entity,
                    f"Climate entity {fan_entity} has invalid fan_mode '{raw_mode}'. Falling back until valid.",
                )
                return None
            self._clear_invalid_warning(fan_entity)
            return self._level_to_percentage(level, max_level)

        raw_percentage = fan_state.attributes.get("percentage")
        if raw_percentage is None:
            self._warn_invalid_once(
                fan_entity,
                f"Fan entity {fan_entity} has no percentage attribute. Falling back until available.",
            )
            return None

        try:
            percentage = int(raw_percentage)
            self._clear_invalid_warning(fan_entity)
            return percentage
        except (TypeError, ValueError):
            self._warn_invalid_once(
                fan_entity,
                f"Fan entity {fan_entity} has invalid percentage '{raw_percentage}'. Falling back until valid.",
            )
            return None

    def _is_target_entity_ready(self, fan_entity: str | None) -> bool:
        """Return whether the configured target entity is ready for writes/verification."""
        if not fan_entity:
            return False
        fan_state = self.hass.states.get(fan_entity)
        if fan_state is None:
            return False
        if fan_state.state in {STATE_UNKNOWN, STATE_UNAVAILABLE}:
            return False

        if fan_entity.startswith("climate."):
            return fan_state.attributes.get("fan_mode") is not None

        if fan_entity.startswith("fan."):
            return fan_state.state == STATE_OFF or fan_state.attributes.get("percentage") is not None

        return True

    def _append_check_run(self, detail_lines: list[str], action_line: str) -> None:
        timestamp = dt_util.now().isoformat()
        # last_check_at changes on every check; sensor.check_log uses it in its
        # state so the dashboard (triggers_update) re-renders after each check.
        self._status["last_check_at"] = timestamp
        self._status["last_action_line"] = action_line

        if self.config.debug_check_log:
            lines = [f"check_run | at={timestamp}"] + detail_lines + [action_line]
            history: list[list[str]] = [lines] + list(self._status.get("check_history", []))
            self._status["check_history"] = history[:CHECK_HISTORY_SIZE]
            self._status["last_check_lines"] = lines

        change = self._parse_action_change(action_line)
        if change is not None:
            before_level, after_level, reason = change
            self._append_change_history_event(timestamp, before_level, after_level, reason)

    def _append_change_history_event(
        self,
        timestamp: str,
        before_level: int,
        after_level: int,
        reason: str,
    ) -> None:
        """Append a level-change event for the dashboard's "last changes" list."""
        entry = {
            "at": timestamp,
            "before_level": str(before_level),
            "after_level": str(after_level),
            "reason": reason,
        }
        change_history = [entry] + list(self._status.get("change_history", []))
        self._status["change_history"] = change_history[:CHANGE_HISTORY_SIZE]

    @staticmethod
    def _parse_action_change(action_line: str) -> tuple[int, int, str] | None:
        """Extract (before_level, after_level, reason) from an action line if the level changed."""
        if not action_line.startswith("action |"):
            return None

        def _extract(field: str) -> str | None:
            token = f"{field}="
            if token not in action_line:
                return None
            return action_line.split(token, 1)[1].split(" |", 1)[0].strip()

        before_raw = _extract("before_level")
        after_raw = _extract("after_level")
        if before_raw is None or after_raw is None:
            return None

        before_level = before_raw.split(" ", 1)[0]
        after_level = after_raw.split(" ", 1)[0]
        if before_level in {"n/a", "None"} or after_level in {"n/a", "None"}:
            return None
        if before_level == after_level:
            return None
        try:
            return int(before_level), int(after_level), _extract("reason") or "unknown"
        except ValueError:
            return None

    @staticmethod
    def _fmt_level(level: int | None) -> str:
        return "n/a" if level is None else str(level)

    @staticmethod
    def _fmt_percentage(percentage: int | None) -> str:
        return "n/a" if percentage is None else f"{percentage}%"

    def _action_line(
        self,
        before_level: int | None,
        before_percentage: int | None,
        after_level: int | None,
        after_percentage: int | None,
        reason: str,
        status: str,
        sensor_value: float | None = None,
        sensor_threshold: float | None = None,
    ) -> str:
        base = (
            "action | before_level=%s (%s) | after_level=%s (%s) | reason=%s | status=%s"
            % (
                self._fmt_level(before_level),
                self._fmt_percentage(before_percentage),
                self._fmt_level(after_level),
                self._fmt_percentage(after_percentage),
                reason,
                status,
            )
        )
        if sensor_value is not None:
            base += " | sensor_value=%.2f" % sensor_value
        if sensor_threshold is not None:
            base += " | sensor_threshold=%.2f" % sensor_threshold
        return base

    @staticmethod
    def _percentage_to_level(percentage: int | None, max_level: int) -> int | None:
        if percentage is None or max_level <= 0:
            return None
        return max(0, min(max_level, int(round((percentage / 100) * max_level))))

    @staticmethod
    def _level_to_percentage(level: int, max_level: int) -> int:
        if max_level <= 0:
            return 0
        return max(1, min(100, int(round((level / max_level) * 100))))

    def _state(self, entity_id: str | None, warn_unavailable: bool = True) -> State | None:
        if not entity_id:
            return None
        state = self.hass.states.get(entity_id)
        if state is None:
            if warn_unavailable:
                self._warn_unavailable_once(entity_id, f"Entity {entity_id} is missing/unavailable. Falling back until it returns.")
            return None
        if state.state in {STATE_UNKNOWN, STATE_UNAVAILABLE}:
            if warn_unavailable:
                self._warn_unavailable_once(entity_id, f"Entity {entity_id} state is {state.state}. Falling back until it becomes available.")
            return None
        self._clear_unavailable_warning(entity_id)
        return state

    def _warn_unavailable_once(self, entity_id: str, message: str) -> None:
        if entity_id in self._warned_unavailable:
            return
        self._warned_unavailable.add(entity_id)
        _LOGGER.warning(message)

    def _clear_unavailable_warning(self, entity_id: str) -> None:
        self._warned_unavailable.discard(entity_id)

    def _warn_invalid_once(self, entity_id: str, message: str) -> None:
        if entity_id in self._warned_invalid:
            return
        self._warned_invalid.add(entity_id)
        _LOGGER.warning(message)

    def _clear_invalid_warning(self, entity_id: str) -> None:
        self._warned_invalid.discard(entity_id)

    @staticmethod
    def _float_state(state: State) -> float | None:
        try:
            return float(state.state)
        except (TypeError, ValueError):
            return None

    @staticmethod
    def _scale_to_unit(value: float, minimum: float, maximum: float) -> float:
        if maximum <= minimum:
            return 1.0 if value >= maximum else 0.0
        if value <= minimum:
            return 0.0
        if value >= maximum:
            return 1.0
        return (value - minimum) / (maximum - minimum)
