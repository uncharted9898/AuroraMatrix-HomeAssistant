"""Binary sensors for Aurora Matrix (ASP-882A/ASP-442A) signal/device presence."""

from __future__ import annotations

from homeassistant.components.binary_sensor import BinarySensorEntity
from homeassistant.const import EntityCategory
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from . import COORDINATOR
from .const import DOMAIN
from .coordinator import Asp882aCoordinator


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    coordinator: Asp882aCoordinator = hass.data[DOMAIN][entry.entry_id][COORDINATOR]

    entities = [
        Asp882aInputSignalBinarySensor(coordinator, idx)
        for idx in range(coordinator.input_max)
    ] + [
        Asp882aOutputDeviceBinarySensor(coordinator, idx)
        for idx in range(coordinator.output_count)
    ]

    async_add_entities(entities)


class _BaseAsp882aBinarySensor(CoordinatorEntity[Asp882aCoordinator], BinarySensorEntity):
    _attr_has_entity_name = True

    def __init__(self, coordinator: Asp882aCoordinator, index: int) -> None:
        super().__init__(coordinator)
        self._index = index
        self._attr_device_info = coordinator.device_info
        self._attr_entity_category = EntityCategory.DIAGNOSTIC


class Asp882aInputSignalBinarySensor(_BaseAsp882aBinarySensor):
    """Input HPIN signal state."""

    def __init__(self, coordinator: Asp882aCoordinator, index: int) -> None:
        super().__init__(coordinator, index)
        self._attr_name = f"Input {index + 1} Signal"
        self._attr_unique_id = f"{coordinator.config_entry.entry_id}_input_{index + 1}_signal"

    @property
    def is_on(self) -> bool:
        return self.coordinator.data.hpin[self._index]

    @property
    def available(self) -> bool:
        return super().available and self.coordinator.signals_available


class Asp882aOutputDeviceBinarySensor(_BaseAsp882aBinarySensor):
    """Output HPOUT device state."""

    def __init__(self, coordinator: Asp882aCoordinator, index: int) -> None:
        super().__init__(coordinator, index)
        self._attr_name = f"Output {index + 1} Device"
        self._attr_unique_id = f"{coordinator.config_entry.entry_id}_output_{index + 1}_device"

    @property
    def is_on(self) -> bool:
        return self.coordinator.data.hpout[self._index]

    @property
    def available(self) -> bool:
        return super().available and self.coordinator.signals_available
