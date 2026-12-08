"""Motion and person events pushed by the camera (eventManager.attach)."""
from __future__ import annotations

from homeassistant.components.binary_sensor import (
    BinarySensorDeviceClass,
    BinarySensorEntity,
    BinarySensorEntityDescription,
)
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .coordinator import LorexConfigEntry, LorexCoordinator
from .entity import LorexEntity

SENSORS = (
    BinarySensorEntityDescription(key="motion", device_class=BinarySensorDeviceClass.MOTION),
    BinarySensorEntityDescription(key="person", device_class=BinarySensorDeviceClass.OCCUPANCY),
)


async def async_setup_entry(hass: HomeAssistant, entry: LorexConfigEntry,
                            async_add_entities: AddConfigEntryEntitiesCallback) -> None:
    async_add_entities(EventSensor(entry.runtime_data, d) for d in SENSORS)


class EventSensor(LorexEntity, BinarySensorEntity):
    def __init__(self, coordinator: LorexCoordinator, description: BinarySensorEntityDescription) -> None:
        super().__init__(coordinator, description.key)
        self.entity_description = description

    @property
    def is_on(self) -> bool:
        return self.coordinator.events.get(self.entity_description.key, False)
