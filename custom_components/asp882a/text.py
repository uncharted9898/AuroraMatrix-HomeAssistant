"""Text entities for Aurora Matrix (ASP-882A/ASP-442A) labels."""

from __future__ import annotations

from homeassistant.components.text import TextEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from . import COORDINATOR
from .const import DOMAIN, PRESET_MIN
from .coordinator import Asp882aCoordinator


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    coordinator: Asp882aCoordinator = hass.data[DOMAIN][entry.entry_id][COORDINATOR]

    entities: list[TextEntity] = []
    for index in range(coordinator.input_max):
        entities.append(Asp882aInputLabelText(coordinator, index))
    for index in range(coordinator.output_count):
        entities.append(Asp882aOutputLabelText(coordinator, index))
    for preset in range(PRESET_MIN, coordinator.preset_max + 1):
        entities.append(Asp882aPresetLabelText(coordinator, preset))

    async_add_entities(entities)


class _Asp882aLabelText(CoordinatorEntity[Asp882aCoordinator], TextEntity):
    _attr_has_entity_name = True
    _attr_native_max = 16

    def __init__(self, coordinator: Asp882aCoordinator) -> None:
        super().__init__(coordinator)
        self._attr_device_info = coordinator.device_info


class Asp882aInputLabelText(_Asp882aLabelText):
    def __init__(self, coordinator: Asp882aCoordinator, index: int) -> None:
        super().__init__(coordinator)
        self._index = index
        item = index + 1
        self._attr_name = f"Input {item} Label"
        self._attr_unique_id = f"{coordinator.config_entry.entry_id}_input_{item}_label"

    @property
    def native_value(self) -> str:
        return self.coordinator.data.input_labels[self._index] or ""

    async def async_set_value(self, value: str) -> None:
        await self.coordinator.async_set_input_label(self._index + 1, value)


class Asp882aOutputLabelText(_Asp882aLabelText):
    def __init__(self, coordinator: Asp882aCoordinator, index: int) -> None:
        super().__init__(coordinator)
        self._index = index
        item = index + 1
        self._attr_name = f"Output {item} Label"
        self._attr_unique_id = f"{coordinator.config_entry.entry_id}_output_{item}_label"

    @property
    def native_value(self) -> str:
        return self.coordinator.data.output_labels[self._index] or ""

    async def async_set_value(self, value: str) -> None:
        await self.coordinator.async_set_output_label(self._index + 1, value)


class Asp882aPresetLabelText(_Asp882aLabelText):
    def __init__(self, coordinator: Asp882aCoordinator, preset: int) -> None:
        super().__init__(coordinator)
        self._preset = preset
        self._attr_name = f"Preset {preset} Label"
        self._attr_unique_id = f"{coordinator.config_entry.entry_id}_preset_{preset}_label"

    @property
    def native_value(self) -> str:
        return self.coordinator.data.preset_labels[self._preset - PRESET_MIN] or ""

    async def async_set_value(self, value: str) -> None:
        await self.coordinator.async_set_preset_label(self._preset, value)
