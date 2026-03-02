"""HTTP CGI transport for Aurora Matrix."""

from __future__ import annotations

import asyncio
from typing import Any

from aiohttp import ClientError, ClientSession
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .const import PRESET_MIN
from .transport import Labels, TransportCapabilities


class Asp882aHttpCgiClient:
    """Client for matrix control over m.cgi POST calls."""

    capabilities = TransportCapabilities(
        supports_ignore_token=False,
        supports_mute_token=True,
        supports_unroute_token=False,
    )

    def __init__(
        self,
        host: str,
        port: int = 80,
        timeout: float = 3.0,
        *,
        hass=None,
        session: ClientSession | None = None,
    ) -> None:
        self._host = host
        self._port = port
        self._timeout = timeout
        self._endpoint = f"http://{host}:{port}/m.cgi"
        self._edid_endpoint = f"http://{host}:{port}/edid.txt"
        self._hass = hass
        self._session = session
        self._lock = asyncio.Lock()

    @property
    def _http_session(self) -> ClientSession:
        if self._session is not None:
            return self._session
        if self._hass is None:
            raise RuntimeError("hass or session is required for HTTP CGI client")
        self._session = async_get_clientsession(self._hass)
        return self._session

    async def _post(self, param1: str, **params: Any) -> dict[str, Any] | list[Any]:
        payload: dict[str, str] = {"param1": str(param1)}
        for key, value in params.items():
            payload[key] = str(value)

        try:
            async with self._http_session.post(
                self._endpoint,
                data=payload,
                timeout=self._timeout,
            ) as response:
                response.raise_for_status()
                return await response.json(content_type=None)
        except ClientError as err:
            raise ConnectionError(f"HTTP CGI request failed: {err}") from err

    async def async_get_route_map(self) -> list[int]:
        data = await self._post("1")
        if not isinstance(data, list):
            raise ValueError("Unexpected route map payload")

        route: list[int] = []
        for item in data:
            if not isinstance(item, dict) or "i" not in item:
                raise ValueError("Unexpected route map item")
            route.append(int(item["i"]))
        return route

    async def async_get_labels(self) -> Labels:
        data = await self._post("2")
        if not isinstance(data, dict):
            raise ValueError("Unexpected labels payload")

        def _parse(values: Any) -> list[str | None]:
            if not isinstance(values, list):
                return []
            parsed: list[str | None] = []
            for item in values:
                if isinstance(item, dict):
                    raw = item.get("n")
                else:
                    raw = item
                if raw is None:
                    parsed.append(None)
                    continue
                text = str(raw).strip()
                parsed.append(text or None)
            return parsed

        return Labels(
            input_labels=_parse(data.get("input_labels", data.get("input", data.get("in")))),
            output_labels=_parse(data.get("output_labels", data.get("output", data.get("out")))),
            preset_labels=_parse(data.get("preset_labels", data.get("map", data.get("preset")))),
        )

    async def async_get_system_info(self) -> dict[str, Any]:
        data = await self._post("3")
        if not isinstance(data, dict):
            raise ValueError("Unexpected system info payload")
        return data

    async def async_set_route_map(self, tokens: list[int | str]) -> None:
        body = "".join(self._normalize_http_route_tokens(tokens))
        data = await self._post("4", param2=body)
        self._ensure_success(data, "set_route_map")

    async def async_set_single_output(self, output: int, token: int | str) -> None:
        async with self._lock:
            current = await self.async_get_route_map()
            if not 1 <= output <= len(current):
                raise ValueError(f"output must be 1..{len(current)}")
            normalized = self._normalize_http_route_tokens([token])[0]
            current[output - 1] = int(normalized)
            await self.async_set_route_map(current)

    async def async_preset_recall(self, preset: int) -> None:
        if preset < PRESET_MIN:
            raise ValueError(f"preset must be >= {PRESET_MIN}")
        self._ensure_success(await self._post("5", param2=preset), "preset_recall")

    async def async_preset_store(self, preset: int) -> None:
        if preset < PRESET_MIN:
            raise ValueError(f"preset must be >= {PRESET_MIN}")
        self._ensure_success(await self._post("6", param2=preset), "preset_store")

    async def async_factory_default(self) -> None:
        self._ensure_success(await self._post("7", param2=1), "factory_default")

    async def async_set_input_labels(self, labels: list[str | None]) -> None:
        params = {f"param{idx + 2}": labels[idx] or "" for idx in range(len(labels))}
        self._ensure_success(await self._post("11", **params), "set_input_labels")

    async def async_set_output_labels(self, labels: list[str | None]) -> None:
        params = {f"param{idx + 2}": labels[idx] or "" for idx in range(len(labels))}
        self._ensure_success(await self._post("12", **params), "set_output_labels")

    async def async_set_preset_labels(self, labels: list[str | None]) -> None:
        params = {f"param{idx + 2}": labels[idx] or "" for idx in range(len(labels))}
        self._ensure_success(await self._post("13", **params), "set_preset_labels")

    async def async_edid_learn_default(self, default: int, input_: int) -> None:
        self._ensure_success(await self._post("8", param2=f"{default}{input_}"), "edid_learn_default")

    async def async_edid_learn_display(self, output: int, input_: int) -> None:
        self._ensure_success(await self._post("9", param2=f"{output}{input_}"), "edid_learn_display")

    async def async_edid_set_auto(self, mode: int) -> None:
        self._ensure_success(await self._post("10", param2=mode), "edid_set_auto")

    async def async_edid_view(self) -> str:
        self._ensure_success(await self._post("14"), "edid_view")
        async with self._http_session.get(self._edid_endpoint, timeout=self._timeout) as response:
            response.raise_for_status()
            return await response.text()

    @staticmethod
    def _normalize_http_route_tokens(outputs: list[int | str]) -> list[str]:
        tokens: list[str] = []
        for value in outputs:
            token = str(value).strip().upper()
            if token == "0":
                raise ValueError("Unroute not supported by HTTP API; use Mute token 9")
            if token == "X":
                raise ValueError("Ignore token X is not supported directly by HTTP API")
            if token == "9":
                tokens.append(token)
                continue
            if token.isdigit() and int(token) >= 1:
                tokens.append(token)
                continue
            raise ValueError("output values must be >=1 or 9")
        return tokens

    @staticmethod
    def _ensure_success(data: dict[str, Any] | list[Any], operation: str) -> None:
        if isinstance(data, dict) and int(data.get("status", 0)) == 1:
            return
        raise ValueError(f"HTTP CGI {operation} failed: {data}")
