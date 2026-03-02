"""Switch entities for Aurora Matrix (ASP-882A/ASP-442A) controls."""

from __future__ import annotations

from homeassistant.components.switch import SwitchEntity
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

    entities: list[SwitchEntity] = [
        Asp882aKeypadLockSwitch(coordinator),
        Asp882aEdidAutoSwitch(coordinator),
        *(Asp882aHdcpInputSwitch(coordinator, idx) for idx in range(coordinator.input_max)),
    ]

    async_add_entities(entities)


class _Asp882aControlSwitch(CoordinatorEntity[Asp882aCoordinator], SwitchEntity):
    _attr_has_entity_name = True

    def __init__(self, coordinator: Asp882aCoordinator) -> None:
        super().__init__(coordinator)
        self._attr_device_info = coordinator.device_info


class Asp882aKeypadLockSwitch(_Asp882aControlSwitch):
    def __init__(self, coordinator: Asp882aCoordinator) -> None:
        super().__init__(coordinator)
        self._attr_name = "Keypad Lock"
        self._attr_unique_id = f"{coordinator.config_entry.entry_id}_keypad_lock"


    @property
    def available(self) -> bool:
        return super().available

    @property
    def assumed_state(self) -> bool:
        return self.coordinator.data.keypad_lock is None

    @property
    def is_on(self) -> bool:
        return bool(self.coordinator.data.keypad_lock)

    async def async_turn_on(self, **kwargs: object) -> None:
        await self.coordinator.async_set_keypad_lock(True)

    async def async_turn_off(self, **kwargs: object) -> None:
        await self.coordinator.async_set_keypad_lock(False)


class Asp882aEdidAutoSwitch(_Asp882aControlSwitch):
    def __init__(self, coordinator: Asp882aCoordinator) -> None:
        super().__init__(coordinator)
        self._attr_name = "EDID Auto"
        self._attr_unique_id = f"{coordinator.config_entry.entry_id}_edid_auto"


    @property
    def available(self) -> bool:
        return self.coordinator.data.edid_auto is not None and super().available

    @property
    def is_on(self) -> bool:
        return bool(self.coordinator.data.edid_auto)

    async def async_turn_on(self, **kwargs: object) -> None:
        await self.coordinator.async_set_edid_auto(True)

    async def async_turn_off(self, **kwargs: object) -> None:
        await self.coordinator.async_set_edid_auto(False)


class Asp882aHdcpInputSwitch(_Asp882aControlSwitch):
    def __init__(self, coordinator: Asp882aCoordinator, index: int) -> None:
        super().__init__(coordinator)
        self._index = index
        item = index + 1
        self._attr_name = f"HDCP Input {item}"
        self._attr_unique_id = f"{coordinator.config_entry.entry_id}_hdcp_input_{item}"

    @property
    def available(self) -> bool:
        return super().available

    @property
    def assumed_state(self) -> bool:
        return self.coordinator.data.hdcp_in is None

    @property
    def is_on(self) -> bool:
        hdcp_in = self.coordinator.data.hdcp_in
        if hdcp_in is None:
            return False
        return hdcp_in[self._index]

    async def _async_set(self, enabled: bool) -> None:
        hdcp_in = self.coordinator.data.hdcp_in
        if hdcp_in is None:
            mask = [True] * self.coordinator.input_max
        else:
            mask = hdcp_in.copy()

        mask[self._index] = enabled
        await self.coordinator.async_set_hdcp_in(mask)

    async def async_turn_on(self, **kwargs: object) -> None:
        await self._async_set(True)

    async def async_turn_off(self, **kwargs: object) -> None:
        await self._async_set(False)
