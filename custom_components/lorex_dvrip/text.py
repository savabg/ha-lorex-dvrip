"""Zone name: the name the Save zone button uses (typing an existing name updates it)."""
from __future__ import annotations

from homeassistant.components.text import TextEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.restore_state import RestoreEntity

from .coordinator import LorexConfigEntry
from .entity import LorexEntity


async def async_setup_entry(hass: HomeAssistant, entry: LorexConfigEntry,
                            async_add_entities: AddConfigEntryEntitiesCallback) -> None:
    async_add_entities([ZoneNameText(entry.runtime_data, "zone_name")])


class ZoneNameText(LorexEntity, TextEntity, RestoreEntity):
    _attr_native_max = 40

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        if (last := await self.async_get_last_state()) is not None and last.state not in ("unknown", "unavailable"):
            self.coordinator.zone_name = last.state

    @property
    def native_value(self) -> str:
        return self.coordinator.zone_name

    async def async_set_value(self, value: str) -> None:
        self.coordinator.zone_name = value.strip()
        self.async_write_ha_state()
