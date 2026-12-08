"""Base entity: one device per camera."""
from __future__ import annotations

from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN
from .coordinator import LorexCoordinator


class LorexEntity(CoordinatorEntity[LorexCoordinator]):
    _attr_has_entity_name = True

    def __init__(self, coordinator: LorexCoordinator, key: str) -> None:
        super().__init__(coordinator)
        info = coordinator.info
        serial = coordinator.config_entry.unique_id
        self._attr_unique_id = f"{serial}_{key}"
        self._attr_translation_key = key
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, serial)},
            manufacturer=info.vendor if info else "Lorex",
            model=info.model if info else None,
            sw_version=info.firmware if info else None,
            serial_number=serial,
            name=f"{info.vendor if info else 'Lorex'} {info.model if info else ''}".strip(),
        )
