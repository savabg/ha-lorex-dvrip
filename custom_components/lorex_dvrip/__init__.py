"""Lorex / Dahua cameras over DVRIP: privacy mode, pan/tilt, zones."""
from __future__ import annotations

from homeassistant.const import Platform
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed, ConfigEntryNotReady

from .coordinator import LorexConfigEntry, LorexCoordinator
from .dvrip import DVRIPError

PLATFORMS = [Platform.BINARY_SENSOR, Platform.BUTTON, Platform.NUMBER, Platform.SELECT, Platform.SWITCH, Platform.TEXT]


async def async_setup_entry(hass: HomeAssistant, entry: LorexConfigEntry) -> bool:
    coordinator = LorexCoordinator(hass, entry)
    try:
        await coordinator.async_start()
    except (ConfigEntryAuthFailed, ConfigEntryNotReady):
        await coordinator.async_stop()
        raise
    except DVRIPError as err:
        await coordinator.async_stop()
        raise ConfigEntryNotReady(str(err)) from err
    entry.runtime_data = coordinator
    entry.async_on_unload(entry.add_update_listener(_options_updated))
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True


async def _options_updated(hass: HomeAssistant, entry: LorexConfigEntry) -> None:
    entry.runtime_data.async_update_listeners()


async def async_unload_entry(hass: HomeAssistant, entry: LorexConfigEntry) -> bool:
    ok = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if ok:
        await entry.runtime_data.async_stop()
    return ok
