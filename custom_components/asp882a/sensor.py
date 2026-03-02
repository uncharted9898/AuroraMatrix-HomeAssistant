"""Sensor platform for Aurora Matrix (ASP-882A/ASP-442A)."""

from __future__ import annotations

from homeassistant.components.sensor import SensorEntity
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
    async_add_entities(
        [
            Asp882aFirmwareSensor(coordinator),
            Asp882aIntegrationDiagnosticsSensor(coordinator),
        ]
    )


class Asp882aFirmwareSensor(CoordinatorEntity[Asp882aCoordinator], SensorEntity):
    """Firmware version sensor."""

    _attr_has_entity_name = True
    _attr_name = "Firmware Version"

    def __init__(self, coordinator: Asp882aCoordinator) -> None:
        super().__init__(coordinator)
        self._attr_unique_id = f"{coordinator.config_entry.entry_id}_firmware"
        self._attr_device_info = coordinator.device_info
        self._attr_entity_category = EntityCategory.DIAGNOSTIC

    @property
    def native_value(self) -> str | None:
        return self.coordinator.data.firmware


class Asp882aIntegrationDiagnosticsSensor(CoordinatorEntity[Asp882aCoordinator], SensorEntity):
    """Transport and hydration diagnostics sensor."""

    _attr_has_entity_name = True
    _attr_name = "Integration Diagnostics"

    def __init__(self, coordinator: Asp882aCoordinator) -> None:
        super().__init__(coordinator)
        self._attr_unique_id = f"{coordinator.config_entry.entry_id}_integration_diagnostics"
        self._attr_device_info = coordinator.device_info
        self._attr_entity_category = EntityCategory.DIAGNOSTIC

    @property
    def native_value(self) -> str:
        return self.coordinator.active_transport

    @property
    def extra_state_attributes(self) -> dict[str, object]:
        return self.coordinator.diagnostics
