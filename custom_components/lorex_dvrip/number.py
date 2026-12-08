"""Pan (x) and tilt (y) position. Setting one moves the camera there."""
from __future__ import annotations

from homeassistant.components.number import NumberEntity, NumberMode
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .coordinator import LorexConfigEntry, LorexCoordinator
from .entity import LorexEntity
from .settings import NUMBERS, SettingNumber, supported


async def async_setup_entry(hass: HomeAssistant, entry: LorexConfigEntry,
                            async_add_entities: AddConfigEntryEntitiesCallback) -> None:
    c = entry.runtime_data
    async_add_entities([PositionNumber(c, "pan", 0), PositionNumber(c, "tilt", 1),
                        *(SettingNumber(c, d) for d in supported(c, NUMBERS))])


class PositionNumber(LorexEntity, NumberEntity):
    _attr_native_min_value = -1.0
    _attr_native_max_value = 1.0
    _attr_native_step = 0.001
    _attr_mode = NumberMode.BOX

    def __init__(self, coordinator: LorexCoordinator, key: str, axis: int) -> None:
        super().__init__(coordinator, key)
        self._axis = axis

    @property
    def native_value(self) -> float | None:
        pos = self.coordinator.position
        return None if pos is None else pos[self._axis]

    async def async_set_native_value(self, value: float) -> None:
        x, y = self.coordinator.position or (0.0, 0.0)
        if self._axis == 0:
            x = value
        else:
            y = value
        await self.coordinator.async_move_to(x, y)
