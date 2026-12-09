"""Minimal Home Assistant stand-ins so the entity modules can be imported without HA.

The stubs mimic the behaviour that matters for the entity tests:
- `SensorEntity` does NOT define `_attr_state_class` (like HA, where it is only
  an annotation), so reading it unguarded raises AttributeError.
- `Entity.async_write_ha_state` raises RuntimeError while `hass` is None.

The component folder is registered as a bare package `sk_pkg` (its __init__.py
is not executed) and `sk_pkg.controller` is replaced by a stub module.
"""

from __future__ import annotations

import dataclasses
import enum
import importlib
import pathlib
import sys
import types

if sys.version_info < (3, 10):  # local runs on old Pythons: ignore dataclass(slots=...)
    _orig_dataclass = dataclasses.dataclass

    def _dataclass(*args, **kwargs):
        kwargs.pop("slots", None)
        return _orig_dataclass(*args, **kwargs)

    dataclasses.dataclass = _dataclass

_COMPONENT = pathlib.Path(__file__).resolve().parents[1] / "custom_components" / "smart_kwl"


def _module(name: str, **attrs) -> types.ModuleType:
    mod = types.ModuleType(name)
    mod.__dict__.update(attrs)
    sys.modules[name] = mod
    return mod


class Entity:
    hass = None
    platform = None

    def __init__(self, *args, **kwargs) -> None:  # pragma: no cover - never called with args
        pass

    async def async_added_to_hass(self) -> None:
        return None

    async def async_will_remove_from_hass(self) -> None:
        return None

    def async_on_remove(self, func) -> None:
        self.__dict__.setdefault("_on_remove", []).append(func)

    def async_write_ha_state(self) -> None:
        if self.hass is None:
            raise RuntimeError(f"Attribute hass is None for {self!r}")
        self.__dict__["writes"] = self.__dict__.get("writes", 0) + 1


class RestoreEntity(Entity):
    last_state = None

    async def async_get_last_state(self):
        if isinstance(self.last_state, Exception):
            raise self.last_state
        return self.last_state


class SensorEntity(Entity):
    """No `_attr_state_class`, `_attr_device_class` or unit defaults (as in HA)."""


class BinarySensorEntity(Entity):
    pass


class NumberEntity(Entity):
    pass


class ButtonEntity(Entity):
    pass


class SensorDeviceClass(str, enum.Enum):
    HUMIDITY = "humidity"
    CO2 = "carbon_dioxide"
    DURATION = "duration"
    TEMPERATURE = "temperature"


class SensorStateClass(str, enum.Enum):
    MEASUREMENT = "measurement"


def callback(func):
    return func


def async_track_state_change_event(hass, entity_ids, action):
    return lambda: None


_module("homeassistant")
_module("homeassistant.components")
_module("homeassistant.components.sensor", SensorEntity=SensorEntity, SensorDeviceClass=SensorDeviceClass,
        SensorStateClass=SensorStateClass)
_module("homeassistant.components.binary_sensor", BinarySensorEntity=BinarySensorEntity)
_module("homeassistant.components.number", NumberEntity=NumberEntity)
_module("homeassistant.components.button", ButtonEntity=ButtonEntity)
_module("homeassistant.config_entries", ConfigEntry=object)
_module("homeassistant.const", STATE_OFF="off", STATE_ON="on", UnitOfTemperature=types.SimpleNamespace(CELSIUS="°C"))
_module("homeassistant.core", Event=object, HomeAssistant=object, callback=callback)
_module("homeassistant.helpers")
_module("homeassistant.helpers.device_registry", DeviceInfo=dict)
_module("homeassistant.helpers.entity_platform", AddEntitiesCallback=object)
_module("homeassistant.helpers.event", async_track_state_change_event=async_track_state_change_event)
_module("homeassistant.helpers.restore_state", RestoreEntity=RestoreEntity)

_pkg = types.ModuleType("sk_pkg")
_pkg.__path__ = [str(_COMPONENT)]
sys.modules["sk_pkg"] = _pkg
_module("sk_pkg.controller", SmartKwlController=object)

const = importlib.import_module("sk_pkg.const")
sensor = importlib.import_module("sk_pkg.sensor")
binary_sensor = importlib.import_module("sk_pkg.binary_sensor")
number = importlib.import_module("sk_pkg.number")
button = importlib.import_module("sk_pkg.button")
