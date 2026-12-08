"""Pan/tilt step buttons, home view and position resync."""
from __future__ import annotations

from collections.abc import Callable, Coroutine
from dataclasses import dataclass
from typing import Any

from homeassistant.components.button import ButtonEntity, ButtonEntityDescription
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .const import HOME_ZONE
from .coordinator import LorexConfigEntry, LorexCoordinator
from .entity import LorexEntity


@dataclass(frozen=True, kw_only=True)
class LorexButtonDescription(ButtonEntityDescription):
    press: Callable[[LorexCoordinator], Coroutine[Any, Any, None]]


BUTTONS = (
    LorexButtonDescription(key="pan_left", press=lambda c: c.async_step("left")),
    LorexButtonDescription(key="pan_right", press=lambda c: c.async_step("right")),
    LorexButtonDescription(key="tilt_up", press=lambda c: c.async_step("up")),
    LorexButtonDescription(key="tilt_down", press=lambda c: c.async_step("down")),
    LorexButtonDescription(key="home", press=lambda c: c.async_goto_zone(HOME_ZONE)),
    LorexButtonDescription(key="resync", entity_category=EntityCategory.CONFIG,
                           press=lambda c: c.async_resync()),
    LorexButtonDescription(key="save_zone", press=lambda c: c.async_save_named_zone()),
    LorexButtonDescription(key="delete_zone", press=lambda c: c.async_delete_current_zone()),
)


async def async_setup_entry(hass: HomeAssistant, entry: LorexConfigEntry,
                            async_add_entities: AddConfigEntryEntitiesCallback) -> None:
    async_add_entities(LorexButton(entry.runtime_data, d) for d in BUTTONS)


class LorexButton(LorexEntity, ButtonEntity):
    entity_description: LorexButtonDescription

    def __init__(self, coordinator: LorexCoordinator, description: LorexButtonDescription) -> None:
        super().__init__(coordinator, description.key)
        self.entity_description = description

    async def async_press(self) -> None:
        await self.entity_description.press(self.coordinator)
