"""Select entities for Aurora Matrix (ASP-882A/ASP-442A) outputs."""

from __future__ import annotations

import re

from homeassistant.components.select import SelectEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from . import COORDINATOR
from .const import DOMAIN
from .coordinator import Asp882aCoordinator

_WHITESPACE_RE = re.compile(r"\s+")
_LEADING_INTEGER_RE = re.compile(r"^\s*(-?\d+)")


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    coordinator: Asp882aCoordinator = hass.data[DOMAIN][entry.entry_id][COORDINATOR]
    async_add_entities(
        Asp882aOutputSelect(coordinator, idx) for idx in range(coordinator.output_count)
    )


class Asp882aOutputSelect(CoordinatorEntity[Asp882aCoordinator], SelectEntity):
    """Select for one matrix output."""

    _attr_has_entity_name = True

    def __init__(self, coordinator: Asp882aCoordinator, index: int) -> None:
        super().__init__(coordinator)
        self._index = index
        self._base_name = f"Output {index + 1}"
        self._attr_name = self._base_name
        self._attr_unique_id = (
            f"{coordinator.config_entry.entry_id}_output_{index + 1}"
        )
        self._attr_device_info = coordinator.device_info

    def _sanitize_label(self, label: str | None) -> str | None:
        if label is None:
            return None
        sanitized = _WHITESPACE_RE.sub(" ", label.strip())
        return sanitized or None

    def _input_label(self, n: int) -> str | None:
        if n <= 0:
            return None

        labels = self.coordinator.data.input_labels
        idx = n - 1
        if idx >= len(labels):
            return None

        return self._sanitize_label(labels[idx])

    def _output_label(self) -> str | None:
        labels = self.coordinator.data.output_labels
        if self._index >= len(labels):
            return None

        return self._sanitize_label(labels[self._index])

    def _routed_input_label(self, route: int) -> str | None:
        if route == 9:
            return "Mute"
        return self._input_label(route)

    def _format_input_option(self, n: int) -> str:
        if n == 0:
            return "0: Unrouted"
        if n == 9:
            return "9: Mute"

        label = self._input_label(n)
        if label is None:
            return f"{n}: Input {n}"

        return f"{n}: {label}"

    def _option_from_input(self, value: int) -> str:
        if self.coordinator.show_route_labels:
            return self._format_input_option(value)
        return str(value)

    def _parse_option(self, option: str) -> int:
        match = _LEADING_INTEGER_RE.match(option)
        if not match:
            raise ValueError(f"Invalid input selection: {option}")
        return int(match.group(1))

    @property
    def name(self) -> str | None:
        output_label = self._output_label()
        if output_label is None:
            return self._base_name
        return f"{self._base_name} — {output_label}"

    @property
    def options(self) -> list[str]:
        values = list(range(1, self.coordinator.input_max + 1))
        capabilities = self.coordinator.transport_capabilities
        if capabilities.supports_unroute_token:
            values.insert(0, 0)
        if capabilities.supports_mute_token:
            values.append(9)

        return [self._option_from_input(val) for val in values]

    @property
    def current_option(self) -> str:
        current = self.coordinator.data.route[self._index]
        return self._option_from_input(current)

    @property
    def extra_state_attributes(self) -> dict[str, object]:
        current = self.coordinator.data.route[self._index]
        output_number = self._index + 1
        output_label = self._output_label()
        routed_input_label = self._routed_input_label(current)

        if routed_input_label is None:
            display_subheader = "Mute" if current == 9 else f"Input {current}"
        else:
            display_subheader = routed_input_label

        return {
            "current_input": current,
            "current_input_label": self._input_label(current),
            "input_labels": [
                self._sanitize_label(label)
                for label in self.coordinator.data.input_labels
            ],
            "output_label": output_label,
            "routed_input_label": routed_input_label,
            "routed_input": current,
            "output_number": output_number,
            "display_header": output_label or f"Output {output_number}",
            "display_subheader": display_subheader,
        }

    async def async_select_option(self, option: str) -> None:
        input_num = self._parse_option(option)
        capabilities = self.coordinator.transport_capabilities

        if input_num == 9:
            if not capabilities.supports_mute_token:
                raise ValueError(f"Invalid input selection: {option}")
        elif input_num == 0:
            if not capabilities.supports_unroute_token:
                raise ValueError(f"Invalid input selection: {option}")
        elif input_num < 0 or input_num > self.coordinator.input_max:
            raise ValueError(f"Invalid input selection: {option}")

        await self.coordinator.async_set_single_output(self._index + 1, input_num)
