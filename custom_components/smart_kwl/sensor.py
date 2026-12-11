"""Sensor entities for Smart KWL."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from homeassistant.components.sensor import SensorDeviceClass, SensorEntity, SensorStateClass
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import UnitOfTemperature
from homeassistant.core import Event, HomeAssistant, callback
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.event import async_track_state_change_event
from homeassistant.helpers.restore_state import RestoreEntity

from .const import (
    CONF_EXHAUST_TEMPERATURE_ENTITY,
    CONF_INCOMING_TEMPERATURE_ENTITY,
    CONF_OUTGOING_TEMPERATURE_ENTITY,
    CONF_OUTSIDE_TEMPERATURE_ENTITY,
    DOMAIN,
    prefixed_entity_id,
)
from .controller import SmartKwlController

# Maximum length of a Home Assistant state string.
MAX_STATE_LENGTH = 255


@dataclass(slots=True)
class TemperatureEntityConfig:
    key: str
    name: str
    unique_suffix: str


TEMP_CONFIGS: tuple[TemperatureEntityConfig, ...] = (
    TemperatureEntityConfig(CONF_INCOMING_TEMPERATURE_ENTITY, "Incoming Temperature", "incoming_temperature"),
    TemperatureEntityConfig(CONF_OUTGOING_TEMPERATURE_ENTITY, "Outgoing Temperature", "outgoing_temperature"),
    TemperatureEntityConfig(CONF_OUTSIDE_TEMPERATURE_ENTITY, "Outside Temperature", "outside_temperature"),
    TemperatureEntityConfig(CONF_EXHAUST_TEMPERATURE_ENTITY, "Exhaust Temperature", "exhaust_temperature"),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up Smart KWL sensors from config entry."""
    controller: SmartKwlController = hass.data[DOMAIN][entry.entry_id]

    entities: list[SensorEntity] = [
        SmartKwlStatusSensor(controller, entry, "Target Fan Level", "target_fan_level", "target_level"),
        SmartKwlStatusSensor(
            controller, entry, "Humidity Combined", "humidity_combined", "humidity_combined",
            unit="%", device_class=SensorDeviceClass.HUMIDITY, state_class=SensorStateClass.MEASUREMENT,
        ),
        SmartKwlStatusSensor(
            controller, entry, "CO2 Combined", "co2_combined", "co2_combined",
            unit="ppm", device_class=SensorDeviceClass.CO2, state_class=SensorStateClass.MEASUREMENT,
        ),
        SmartKwlStatusSensor(controller, entry, "Manual Override Until", "manual_override_until", "manual_override_until"),
        SmartKwlCheckLogSensor(controller, entry),
        SmartKwlStatusSensor(
            controller, entry, "Filter Days Since Cleaning", "filter_days_since_cleaning", "filter_days_since_cleaning",
            unit="d", device_class=SensorDeviceClass.DURATION, state_class=SensorStateClass.MEASUREMENT,
        ),
        SmartKwlStatusSensor(controller, entry, "Filter Last Cleaned", "filter_last_cleaned", "filter_last_cleaned"),
    ]

    for cfg in TEMP_CONFIGS:
        source_entity = entry.options.get(cfg.key, entry.data.get(cfg.key))
        if source_entity:
            entities.append(SmartKwlTemperatureSensor(controller, entry, cfg.name, cfg.unique_suffix, source_entity))

    async_add_entities(entities)


class SmartKwlBaseEntity(RestoreEntity):
    """Base entity for Smart KWL info entities."""

    _attr_has_entity_name = False
    # False: the controller calls the entity only when the shown data changed.
    _update_on_every_check = False

    def __init__(self, controller: SmartKwlController, entry: ConfigEntry, name: str, unique_suffix: str) -> None:
        self._controller = controller
        self._entry = entry
        self._attr_unique_id = f"{entry.entry_id}_{unique_suffix}"
        # New installs get the prefixed id; existing registry entries keep theirs.
        self.entity_id = prefixed_entity_id("sensor", unique_suffix)
        self._attr_name = name
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, entry.entry_id)},
            name=entry.title,
            manufacturer="Smart KWL",
        )
        self._remove_listener = None

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        await self._async_prepare()
        # Register last: if anything above raises, HA aborts adding the entity
        # and no listener may stay behind (it would run with hass = None).
        self._remove_listener = self._controller.add_listener(
            self._handle_controller_update, always=self._update_on_every_check
        )

    async def _async_prepare(self) -> None:
        """Subclass hook: restore state, subscribe to sources (before the controller listener)."""

    async def async_will_remove_from_hass(self) -> None:
        if self._remove_listener:
            self._remove_listener()
            self._remove_listener = None
        await super().async_will_remove_from_hass()

    @callback
    def _handle_controller_update(self) -> None:
        if self.hass is None:
            # Entity was never added (or already removed): nothing to write.
            return
        self.async_write_ha_state()


class SmartKwlStatusSensor(SmartKwlBaseEntity, SensorEntity):
    """Expose one controller status value as a sensor."""

    # Defaults: only set per instance when passed, so they must exist on the class.
    _attr_state_class: SensorStateClass | None = None

    def __init__(
        self,
        controller: SmartKwlController,
        entry: ConfigEntry,
        name: str,
        unique_suffix: str,
        status_key: str,
        unit: str | None = None,
        device_class: SensorDeviceClass | None = None,
        state_class: SensorStateClass | None = None,
    ) -> None:
        super().__init__(controller, entry, name, unique_suffix)
        self._status_key = status_key
        self._last_value: Any = None
        if unit is not None:
            self._attr_native_unit_of_measurement = unit
        if device_class is not None:
            self._attr_device_class = device_class
        if state_class is not None:
            self._attr_state_class = state_class

    async def _async_prepare(self) -> None:
        state = await self.async_get_last_state()
        if state is not None and state.state not in {"unknown", "unavailable", "none"}:
            restored: Any = state.state
            if getattr(self, "_attr_state_class", None) is not None:
                # Numeric sensors need a number, not the stored state string.
                try:
                    restored = float(restored)
                except (TypeError, ValueError):
                    restored = None
            self._last_value = restored

    @property
    def native_value(self) -> Any:
        value = self._controller.status.get(self._status_key)
        if value is None:
            return self._last_value
        self._last_value = value
        return value


class SmartKwlCheckLogSensor(SmartKwlBaseEntity, SensorEntity):
    """Last check result; the state changes on every check (dashboard re-render trigger)."""

    # Keep the lists out of the recorder database; they stay in the live state.
    _unrecorded_attributes = frozenset({"last_check_lines", "check_history", "change_history"})
    # The state contains last_check_at and must update on every check.
    _update_on_every_check = True

    def __init__(self, controller: SmartKwlController, entry: ConfigEntry) -> None:
        super().__init__(controller, entry, "Check Log", "check_log")

    @property
    def native_value(self) -> str:
        status = self._controller.status
        at = status.get("last_check_at")
        action = status.get("last_action_line") or "no_checks_yet"
        value = f"{at} | {action}" if at else str(action)
        return value[:MAX_STATE_LENGTH]

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        status = self._controller.status
        attributes: dict[str, Any] = {
            "last_reason": status.get("last_reason"),
            "change_history": status.get("change_history", []),
        }
        if self._controller.config.debug_check_log:
            attributes["last_check_lines"] = status.get("last_check_lines", [])
            attributes["check_history"] = status.get("check_history", [])
        return attributes


class SmartKwlTemperatureSensor(SmartKwlBaseEntity, SensorEntity):
    """Mirror a configured source temperature sensor; updates when the source changes."""

    _attr_device_class = SensorDeviceClass.TEMPERATURE
    _attr_state_class = SensorStateClass.MEASUREMENT

    def __init__(
        self,
        controller: SmartKwlController,
        entry: ConfigEntry,
        name: str,
        unique_suffix: str,
        source_entity: str,
    ) -> None:
        super().__init__(controller, entry, name, unique_suffix)
        self._source_entity = source_entity

    async def _async_prepare(self) -> None:
        self.async_on_remove(
            async_track_state_change_event(self.hass, [self._source_entity], self._handle_source_change)
        )

    @callback
    def _handle_source_change(self, _event: Event) -> None:
        if self.hass is None:
            return
        self.async_write_ha_state()

    @property
    def native_value(self) -> float | None:
        state = self.hass.states.get(self._source_entity)
        if state is None:
            return None
        try:
            return float(state.state)
        except (TypeError, ValueError):
            return None

    @property
    def native_unit_of_measurement(self) -> str | None:
        # Fall back to °C (the Vallox sources) so the temperature device class
        # always has a valid unit, also while the source is not loaded yet.
        state = self.hass.states.get(self._source_entity)
        unit = state.attributes.get("unit_of_measurement") if state is not None else None
        return str(unit) if unit else UnitOfTemperature.CELSIUS
