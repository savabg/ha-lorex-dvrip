"""Zone select: picking a zone moves the camera there. Services save/delete zones."""
from __future__ import annotations

import voluptuous as vol

from homeassistant.components.select import SelectEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers import config_validation as cv, entity_platform
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .coordinator import LorexConfigEntry
from .entity import LorexEntity
from .settings import SELECTS, SettingSelect, supported

SERVICE_SAVE_ZONE = "save_zone"
SERVICE_DELETE_ZONE = "delete_zone"
SERVICE_MOVE_TO = "move_to"


async def async_setup_entry(hass: HomeAssistant, entry: LorexConfigEntry,
                            async_add_entities: AddConfigEntryEntitiesCallback) -> None:
    c = entry.runtime_data
    async_add_entities([ZoneSelect(c, "zone"), *(SettingSelect(c, d) for d in supported(c, SELECTS))])
    platform = entity_platform.async_get_current_platform()
    platform.async_register_entity_service(
        SERVICE_SAVE_ZONE, {vol.Required("name"): cv.string}, "async_save_zone")
    platform.async_register_entity_service(
        SERVICE_DELETE_ZONE, {vol.Required("name"): cv.string}, "async_delete_zone")
    platform.async_register_entity_service(
        SERVICE_MOVE_TO,
        {vol.Required("x"): vol.Coerce(float), vol.Required("y"): vol.Coerce(float)},
        "async_move_to")


class ZoneSelect(LorexEntity, SelectEntity):
    @property
    def options(self) -> list[str]:
        return list(self.coordinator.zones)

    @property
    def current_option(self) -> str | None:
        return self.coordinator.current_zone()

    async def async_select_option(self, option: str) -> None:
        await self.coordinator.async_goto_zone(option)

    async def async_save_zone(self, name: str) -> None:
        await self.coordinator.async_save_zone(name)

    async def async_delete_zone(self, name: str) -> None:
        await self.coordinator.async_delete_zone(name)

    async def async_move_to(self, x: float, y: float) -> None:
        await self.coordinator.async_move_to(x, y)
