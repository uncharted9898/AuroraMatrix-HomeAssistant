"""Transport abstractions for Aurora Matrix."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Protocol


@dataclass(frozen=True, slots=True)
class TransportCapabilities:
    """Feature capabilities for a transport backend."""

    supports_ignore_token: bool
    supports_mute_token: bool
    supports_unroute_token: bool


@dataclass(slots=True)
class Labels:
    """Input/output/preset labels."""

    input_labels: list[str | None]
    output_labels: list[str | None]
    preset_labels: list[str | None]


class Asp882aTransport(Protocol):
    """Contract consumed by coordinator/entities/services."""

    capabilities: TransportCapabilities

    async def async_get_route_map(self) -> list[int]: ...

    async def async_set_route_map(self, tokens: list[int | str]) -> None: ...

    async def async_set_single_output(self, output: int, token: int | str) -> None: ...

    async def async_get_labels(self) -> Labels: ...

    async def async_set_input_labels(self, labels: list[str | None]) -> None: ...

    async def async_set_output_labels(self, labels: list[str | None]) -> None: ...

    async def async_set_preset_labels(self, labels: list[str | None]) -> None: ...

    async def async_get_system_info(self) -> dict[str, Any]: ...

    async def async_preset_recall(self, preset: int) -> None: ...

    async def async_preset_store(self, preset: int) -> None: ...

    async def async_edid_learn_default(self, default: int, input_: int) -> None: ...

    async def async_edid_learn_display(self, output: int, input_: int) -> None: ...

    async def async_edid_set_auto(self, mode: int) -> None: ...

    async def async_edid_view(self) -> str | dict[str, int | str | list[str]]: ...
