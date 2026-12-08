"""Camera settings exposed as configuration entities (switch / number / select).

Each setting reads and writes one key of one config section. Sections the
camera doesn't have are skipped, so other Lorex/Dahua models get what they support.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from homeassistant.components.number import NumberEntity, NumberEntityDescription, NumberMode
from homeassistant.components.select import SelectEntity, SelectEntityDescription
from homeassistant.components.switch import SwitchEntity, SwitchEntityDescription
from homeassistant.const import EntityCategory

from .coordinator import LorexCoordinator
from .entity import LorexEntity


@dataclass(frozen=True, kw_only=True)
class SettingMixin:
    section: str
    field: str


@dataclass(frozen=True, kw_only=True)
class SettingSwitchDescription(SwitchEntityDescription, SettingMixin):
    entity_category: EntityCategory | None = EntityCategory.CONFIG


@dataclass(frozen=True, kw_only=True)
class SettingNumberDescription(NumberEntityDescription, SettingMixin):
    entity_category: EntityCategory | None = EntityCategory.CONFIG


@dataclass(frozen=True, kw_only=True)
class SettingSelectDescription(SelectEntityDescription, SettingMixin):
    entity_category: EntityCategory | None = EntityCategory.CONFIG
    values: dict[str, str]  # option key -> camera value


SWITCHES = (
    SettingSwitchDescription(key="motion_detection", section="MotionDetect", field="Enable"),
    SettingSwitchDescription(key="person_detection", section="SmartMotionDetect", field="Enable"),
    SettingSwitchDescription(key="mirror", section="VideoImageControl", field="Mirror"),
    SettingSwitchDescription(key="flip", section="VideoImageControl", field="Flip"),
)
NUMBERS = (
    SettingNumberDescription(key="motion_sensitivity", section="MotionDetect", field="Level",
                             native_min_value=1, native_max_value=6, native_step=1,
                             mode=NumberMode.SLIDER),
)
SELECTS = (
    SettingSelectDescription(key="person_sensitivity", section="SmartMotionDetect", field="Sensitivity",
                             values={"low": "Low", "middle": "Middle", "high": "High"}),
    # VideoInDayNight is a list of profiles (day / night / normal); all are set together
    SettingSelectDescription(key="day_night", section="VideoInDayNight", field="Mode",
                             values={"auto": "Brightness", "color": "Color", "black_white": "BlackWhite"}),
)


def _get(table: Any, field: str) -> Any:
    if isinstance(table, list):
        table = table[0] if table else {}
    return table.get(field) if isinstance(table, dict) else None


def _setter(field: str, value: Any):
    def mutate(table: Any) -> None:
        for t in table if isinstance(table, list) else [table]:
            t[field] = value
    return mutate


def supported(coordinator: LorexCoordinator, descriptions):
    return [d for d in descriptions if _get(coordinator.config(d.section), d.field) is not None]


class SettingEntity(LorexEntity):
    entity_description: SettingSwitchDescription | SettingNumberDescription | SettingSelectDescription

    def __init__(self, coordinator: LorexCoordinator, description) -> None:
        super().__init__(coordinator, description.key)
        self.entity_description = description

    @property
    def _value(self) -> Any:
        d = self.entity_description
        return _get(self.coordinator.config(d.section), d.field)

    @property
    def available(self) -> bool:
        return super().available and self._value is not None

    async def _write(self, value: Any) -> None:
        d = self.entity_description
        await self.coordinator.async_update_config(d.section, _setter(d.field, value))


class SettingSwitch(SettingEntity, SwitchEntity):
    @property
    def is_on(self) -> bool | None:
        v = self._value
        return None if v is None else bool(v)

    async def async_turn_on(self, **kwargs: Any) -> None:
        await self._write(True)

    async def async_turn_off(self, **kwargs: Any) -> None:
        await self._write(False)


class SettingNumber(SettingEntity, NumberEntity):
    @property
    def native_value(self) -> float | None:
        return self._value

    async def async_set_native_value(self, value: float) -> None:
        await self._write(int(value))


class SettingSelect(SettingEntity, SelectEntity):
    @property
    def options(self) -> list[str]:
        return list(self.entity_description.values)

    @property
    def current_option(self) -> str | None:
        v = self._value
        return next((k for k, cam in self.entity_description.values.items() if cam == v), None)

    async def async_select_option(self, option: str) -> None:
        await self._write(self.entity_description.values[option])
