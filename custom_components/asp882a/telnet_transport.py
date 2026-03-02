"""Telnet transport wrapper."""

from __future__ import annotations

from .client import Asp882aClient
from .transport import Labels, TransportCapabilities


class Asp882aTelnetTransport:
    """Expose Asp882aClient via transport contract."""

    capabilities = TransportCapabilities(
        supports_ignore_token=True,
        supports_mute_token=True,
        supports_unroute_token=True,
    )

    def __init__(self, client: Asp882aClient) -> None:
        self._client = client

    async def async_get_route_map(self) -> list[int]:
        await self._client.async_query_rt()
        return self._client.state.route

    async def async_set_route_map(self, tokens: list[int | str]) -> None:
        await self._client.async_set_route_map(tokens)

    async def async_set_single_output(self, output: int, token: int | str) -> None:
        await self._client.async_set_single_output(output, int(token))

    async def async_get_labels(self) -> Labels:
        profile = self._client.profile
        input_labels = [await self._client.async_query_input_label(idx) for idx in range(1, profile.input_max + 1)]
        output_labels = [await self._client.async_query_output_label(idx) for idx in range(1, profile.output_count + 1)]
        preset_labels = [await self._client.async_query_preset_label(idx) for idx in range(1, profile.preset_max + 1)]
        return Labels(input_labels=input_labels, output_labels=output_labels, preset_labels=preset_labels)

    async def async_set_input_labels(self, labels: list[str | None]) -> None:
        for idx, label in enumerate(labels, start=1):
            await self._client.async_set_input_label(idx, label or "")

    async def async_set_output_labels(self, labels: list[str | None]) -> None:
        for idx, label in enumerate(labels, start=1):
            await self._client.async_set_output_label(idx, label or "")

    async def async_set_preset_labels(self, labels: list[str | None]) -> None:
        for idx, label in enumerate(labels, start=1):
            await self._client.async_set_preset_label(idx, label or "")

    async def async_get_system_info(self) -> dict[str, str | int]:
        await self._client.async_query_vr()
        await self._client.async_query_edid_auto()
        state = self._client.state
        return {"fwvr": state.firmware, "ip": state.ip_address, "autoedid": int(bool(state.edid_auto))}

    async def async_preset_recall(self, preset: int) -> None:
        await self._client.async_preset_recall(preset)

    async def async_preset_store(self, preset: int) -> None:
        await self._client.async_preset_store(preset)

    async def async_edid_learn_default(self, default: int, input_: int) -> None:
        await self._client.async_edid_learn("".join("F" if idx == input_ else "X" for idx in range(1, self._client.profile.input_max + 1)))

    async def async_edid_learn_display(self, output: int, input_: int) -> None:
        await self._client.async_edid_learn("".join(str(output) if idx == input_ else "X" for idx in range(1, self._client.profile.input_max + 1)))

    async def async_edid_set_auto(self, mode: int) -> None:
        await self._client.async_set_edid_auto(bool(mode))

    async def async_edid_view(self):
        return await self._client.async_edid_read(1)
