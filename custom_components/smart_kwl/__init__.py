"""Smart KWL integration."""

from __future__ import annotations

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er

from .const import DOMAIN
from .controller import SmartKwlController

PLATFORMS = ["sensor", "binary_sensor", "button", "number"]

# Entities removed in the cleanup after 0.5.2: (platform domain, unique_id suffix).
# Their registry entries are deleted so they do not linger as "unavailable".
REMOVED_ENTITIES: tuple[tuple[str, str], ...] = (
    ("sensor", "target_fan_percentage"),
    ("sensor", "humidity_low"),
    ("sensor", "humidity_high"),
    ("sensor", "co2_low"),
    ("sensor", "co2_high"),
    ("sensor", "manual_override_level_status"),
    ("sensor", "external_manual_hold"),
    ("sensor", "filter_days_remaining"),
    ("sensor", "filter_months_remaining"),
    ("sensor", "filter_cleaning_status"),
    ("sensor", "filter_lifetime_source"),
    ("fan", "manual_fan"),
)


def _async_remove_obsolete_entities(hass: HomeAssistant, entry: ConfigEntry) -> None:
    registry = er.async_get(hass)
    for platform_domain, suffix in REMOVED_ENTITIES:
        entity_id = registry.async_get_entity_id(platform_domain, DOMAIN, f"{entry.entry_id}_{suffix}")
        if entity_id is not None:
            registry.async_remove(entity_id)


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Set up Smart KWL from a config entry."""
    _async_remove_obsolete_entities(hass, entry)

    controller = SmartKwlController(hass, entry)
    await controller.async_start()

    hass.data.setdefault(DOMAIN, {})[entry.entry_id] = controller
    entry.async_on_unload(entry.add_update_listener(async_reload_entry))
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Unload a Smart KWL config entry."""
    unload_ok = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if not unload_ok:
        # Platforms are still loaded; keep the controller running for them.
        return False
    controller: SmartKwlController | None = hass.data.get(DOMAIN, {}).pop(entry.entry_id, None)
    if controller is not None:
        await controller.async_stop()
    return True


async def async_reload_entry(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Reload config entry when options are updated."""
    await hass.config_entries.async_reload(entry.entry_id)
