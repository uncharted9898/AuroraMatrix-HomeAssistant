"""Button entities for Aurora Matrix (ASP-882A/ASP-442A) actions."""

from __future__ import annotations

from homeassistant.components.button import ButtonEntity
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

    entities: list[ButtonEntity] = [Asp882aRefreshLabelsButton(coordinator)]
    for preset in range(PRESET_MIN, coordinator.preset_max + 1):
        entities.append(Asp882aPresetRecallButton(coordinator, preset))
        entities.append(Asp882aPresetStoreButton(coordinator, preset))

    async_add_entities(entities)


class _Asp882aButton(CoordinatorEntity[Asp882aCoordinator], ButtonEntity):
    _attr_has_entity_name = True

    def __init__(self, coordinator: Asp882aCoordinator) -> None:
        super().__init__(coordinator)
        self._attr_device_info = coordinator.device_info


class _Asp882aPresetButton(_Asp882aButton):
    def __init__(self, coordinator: Asp882aCoordinator, preset: int) -> None:
        super().__init__(coordinator)
        self._preset = preset


class Asp882aRefreshLabelsButton(_Asp882aButton):
    """Fetch all labels once on demand."""

    def __init__(self, coordinator: Asp882aCoordinator) -> None:
        super().__init__(coordinator)
        self._attr_name = "Refresh Labels"
        self._attr_unique_id = f"{coordinator.config_entry.entry_id}_refresh_labels"

    async def async_press(self) -> None:
        await self.coordinator.async_refresh_labels()


class Asp882aPresetRecallButton(_Asp882aPresetButton):
    """Recall routing preset."""

    def __init__(self, coordinator: Asp882aCoordinator, preset: int) -> None:
        super().__init__(coordinator, preset)
        self._attr_name = f"Recall Preset {preset}"
        self._attr_unique_id = f"{coordinator.config_entry.entry_id}_preset_{preset}_recall"

    async def async_press(self) -> None:
        await self.coordinator.async_preset_recall(self._preset)


class Asp882aPresetStoreButton(_Asp882aPresetButton):
    """Store current routing into preset."""

    def __init__(self, coordinator: Asp882aCoordinator, preset: int) -> None:
        super().__init__(coordinator, preset)
        self._attr_name = f"Store Preset {preset}"
        self._attr_unique_id = f"{coordinator.config_entry.entry_id}_preset_{preset}_store"

    async def async_press(self) -> None:
        await self.coordinator.async_preset_store(self._preset)
