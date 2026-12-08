"""Privacy mode switch (lens turns away, stream goes dark)."""
from __future__ import annotations

from typing import Any

from homeassistant.components.switch import SwitchEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .coordinator import LorexConfigEntry
from .entity import LorexEntity
from .settings import SWITCHES, SettingSwitch, supported


async def async_setup_entry(hass: HomeAssistant, entry: LorexConfigEntry,
                            async_add_entities: AddConfigEntryEntitiesCallback) -> None:
    c = entry.runtime_data
    async_add_entities([PrivacySwitch(c, "privacy"),
                        *(SettingSwitch(c, d) for d in supported(c, SWITCHES))])


class PrivacySwitch(LorexEntity, SwitchEntity):
    @property
    def is_on(self) -> bool | None:
        return (self.coordinator.data or {}).get("privacy")

    async def async_turn_on(self, **kwargs: Any) -> None:
        await self.coordinator.async_set_privacy(True)

    async def async_turn_off(self, **kwargs: Any) -> None:
        await self.coordinator.async_set_privacy(False)
