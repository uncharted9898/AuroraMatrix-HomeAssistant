"""Data coordinator for Aurora Matrix (ASP-882A/ASP-442A)."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from datetime import datetime, timezone
from datetime import timedelta
import logging
import time
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .client import Asp882aClient, Asp882aState, PROFILES_BY_OUTPUTS, PROFILE_882A
from .const import (
    CONF_KEEPALIVE,
    CONF_PASSWORD,
    CONF_POLL_INTERVAL,
    CONF_SHOW_ROUTE_LABELS,
    CONF_TRANSPORT,
    CONF_USERNAME,
    DEFAULT_KEEPALIVE,
    DEFAULT_POLL_INTERVAL,
    DEFAULT_SHOW_ROUTE_LABELS,
    DEFAULT_TIMEOUT,
    DEFAULT_TRANSPORT,
    DOMAIN,
    TRANSPORT_AUTO,
    TRANSPORT_HTTP_CGI,
    TRANSPORT_TELNET,
)
from .http_cgi_client import Asp882aHttpCgiClient
from .probe import BackoffProbe
from .transport import Asp882aTransport, TransportCapabilities

_LOGGER = logging.getLogger(__name__)
_NO_TRANSPORT_CAPABILITIES = TransportCapabilities(
    supports_ignore_token=False,
    supports_mute_token=False,
    supports_unroute_token=False,
)


class Asp882aCoordinator(DataUpdateCoordinator[Asp882aState]):
    """Coordinate ASP-882A updates from both poll and push."""

    config_entry: ConfigEntry

    @staticmethod
    def _normalize_password(password: object) -> str | None:
        if isinstance(password, str):
            return password or None
        return None

    @staticmethod
    def _error_text(err: Exception) -> str:
        text = str(err).strip()
        return text or err.__class__.__name__

    def __init__(self, hass: HomeAssistant, config_entry: ConfigEntry) -> None:
        self.hass = hass
        self.config_entry = config_entry
        timeout = float(config_entry.options.get("timeout", config_entry.data.get("timeout", DEFAULT_TIMEOUT)))
        keepalive = bool(config_entry.options.get(CONF_KEEPALIVE, config_entry.data.get(CONF_KEEPALIVE, DEFAULT_KEEPALIVE)))

        username = config_entry.options.get(CONF_USERNAME, config_entry.data.get(CONF_USERNAME))
        raw_password = config_entry.options.get(CONF_PASSWORD, config_entry.data.get(CONF_PASSWORD))
        password = self._normalize_password(raw_password)

        self.client = Asp882aClient(
            host=config_entry.data["host"],
            port=config_entry.data["port"],
            timeout=timeout,
            keepalive=keepalive,
            username=username,
            password=password,
            on_push_update=self._handle_push_update,
        )
        self._aux_telnet_client = Asp882aClient(
            host=config_entry.data["host"],
            port=config_entry.data["port"],
            timeout=timeout,
            keepalive=keepalive,
            username=username,
            password=password,
            on_push_update=None,
        )
        self.http_client = Asp882aHttpCgiClient(
            host=config_entry.data["host"],
            port=80,
            timeout=timeout,
            hass=hass,
        )

        self._transport: Asp882aTransport | None = None
        self._configured_transport = str(config_entry.options.get(CONF_TRANSPORT, config_entry.data.get(CONF_TRANSPORT, DEFAULT_TRANSPORT)))
        self._active_transport = self._configured_transport

        self._vr_probe = BackoffProbe(max_attempts=3, min_interval_s=60)
        self._kl_probe = BackoffProbe(max_attempts=3, min_interval_s=60)
        self._aedid_probe = BackoffProbe(max_attempts=3, min_interval_s=60)
        self._hdcpin_probe = BackoffProbe(max_attempts=3, min_interval_s=60)
        self._http_labels_probe = BackoffProbe(max_attempts=9999, min_interval_s=30)
        self._http_system_probe = BackoffProbe(max_attempts=9999, min_interval_s=30)
        self._telnet_labels_probe = BackoffProbe(max_attempts=9999, min_interval_s=300)

        self._http_profile = PROFILE_882A
        self._aux_telnet_last_ok: float | None = None
        self._last_telnet_ok: datetime | None = None
        self._last_http_ok: datetime | None = None
        self._last_labels_ok: datetime | None = None
        self._last_telnet_error: str | None = None
        self._last_http_error: str | None = None

        self._auto_promote_telnet_probe = BackoffProbe(max_attempts=9999, min_interval_s=60)

        poll_interval = int(config_entry.options.get(CONF_POLL_INTERVAL, config_entry.data.get(CONF_POLL_INTERVAL, DEFAULT_POLL_INTERVAL)))
        self._poll_interval_s = poll_interval
        update_interval = timedelta(seconds=poll_interval) if poll_interval > 0 else None
        super().__init__(hass, _LOGGER, name=f"{DOMAIN}_{config_entry.entry_id}", update_interval=update_interval)

    @property
    def using_http(self) -> bool:
        return self._active_transport == TRANSPORT_HTTP_CGI

    @property
    def configured_transport(self) -> str:
        return self._configured_transport

    @property
    def active_transport(self) -> str:
        return self._active_transport

    @property
    def supports_mute_token(self) -> bool:
        return self.transport_capabilities.supports_mute_token

    @property
    def transport_capabilities(self) -> TransportCapabilities:
        if self._transport is None:
            return _NO_TRANSPORT_CAPABILITIES
        return self._transport.capabilities

    @property
    def device_info(self) -> dict[str, object]:
        return {
            "identifiers": {(DOMAIN, self.config_entry.entry_id)},
            "manufacturer": "Aurora Multimedia",
            "model": self.model,
            "name": self.config_entry.title,
        }

    @property
    def output_count(self) -> int:
        return self._http_profile.output_count if self.using_http else self.client.profile.output_count

    @property
    def input_max(self) -> int:
        return self._http_profile.input_max if self.using_http else self.client.profile.input_max

    @property
    def preset_max(self) -> int:
        return self._http_profile.preset_max if self.using_http else self.client.profile.preset_max

    @property
    def model(self) -> str:
        return self._http_profile.model_name if self.using_http else self.client.profile.model_name

    @property
    def show_route_labels(self) -> bool:
        return bool(self.config_entry.options.get(CONF_SHOW_ROUTE_LABELS, DEFAULT_SHOW_ROUTE_LABELS))

    @property
    def signals_available(self) -> bool:
        if not self.using_http:
            return True
        if self._aux_telnet_last_ok is None:
            return False
        stale_after_s = max(self._poll_interval_s * 2, 60)
        return (time.monotonic() - self._aux_telnet_last_ok) <= stale_after_s

    @property
    def diagnostics(self) -> dict[str, Any]:
        state = self.client.state
        input_labels = state.input_labels
        output_labels = state.output_labels
        preset_labels = state.preset_labels

        return {
            "configured_transport": self.configured_transport,
            "active_transport": self.active_transport,
            "host": self.config_entry.data.get("host"),
            "telnet_port": self.config_entry.data.get("port"),
            "http_port": 80,
            "port": 80 if self.using_http else self.config_entry.data.get("port"),
            "model": self.model,
            "firmware": state.firmware,
            "connected": state.connected,
            "last_rx": state.last_rx.isoformat() if state.last_rx is not None else None,
            "last_telnet_ok": self._last_telnet_ok.isoformat() if self._last_telnet_ok is not None else None,
            "last_http_ok": self._last_http_ok.isoformat() if self._last_http_ok is not None else None,
            "last_labels_ok": self._last_labels_ok.isoformat() if self._last_labels_ok is not None else None,
            "last_telnet_error": self._last_telnet_error,
            "last_http_error": self._last_http_error,
            "signals_available": self.signals_available,
            "show_route_labels": self.show_route_labels,
            "input_labels_total": len(input_labels),
            "input_labels_populated": sum(1 for value in input_labels if value),
            "output_labels_total": len(output_labels),
            "output_labels_populated": sum(1 for value in output_labels if value),
            "preset_labels_total": len(preset_labels),
            "preset_labels_populated": sum(1 for value in preset_labels if value),
        }

    async def _probe_with_backoff(self, probe: BackoffProbe, query_factory: Callable[[], Awaitable[object]]) -> None:
        now = time.monotonic()
        if not probe.should_attempt(now):
            return
        probe.record_attempt(now)
        try:
            await query_factory()
        except (TimeoutError, asyncio.TimeoutError):
            probe.record_failure()
        else:
            probe.record_success()

    async def _async_setup(self) -> None:
        if self._configured_transport == TRANSPORT_HTTP_CGI:
            await self._activate_http()
            await self._async_refresh_http_state(force_labels=True, force_system=True)
            await self._async_try_aux_telnet_probe()
            return

        if self._configured_transport == TRANSPORT_AUTO:
            try:
                await self._activate_telnet()
                await self.client.async_query_rt()
                self._last_telnet_ok = datetime.now(timezone.utc)
                self._last_telnet_error = None
                await self._async_try_telnet_aux_hydration()
                await self._probe_with_backoff(self._vr_probe, self.client.async_query_vr)
                return
            except Exception as err:  # noqa: BLE001
                self._last_telnet_error = self._error_text(err)
                _LOGGER.debug("Telnet setup failed in AUTO mode; falling back to HTTP CGI: %s", err)
                await self.client.async_close()
                await self._activate_http()
                await self._async_refresh_http_state(force_labels=True, force_system=True)
                return

        await self._activate_telnet()
        await self.client.async_query_rt()
        await self.client.async_query_hpin()
        await self.client.async_query_hpout()
        await self._maybe_refresh_telnet_labels(force=True)
        await self._probe_with_backoff(self._vr_probe, self.client.async_query_vr)

    async def _async_try_aux_telnet_probe(self) -> None:
        """Best-effort telnet probe while running HTTP transport.

        Some values are only exposed over telnet and should be hydrated when available,
        without failing HTTP setup/refresh when telnet is blocked.
        """
        try:
            await self._aux_telnet_client.async_connect()
            await self._aux_telnet_client.async_query_keypad_lock(timeout=0.6)
            await self._aux_telnet_client.async_query_edid_auto(timeout=0.6)
            await self._aux_telnet_client.async_query_hdcp_in(timeout=0.6)
            await self._aux_telnet_client.async_query_hpin(timeout=0.6)
            await self._aux_telnet_client.async_query_hpout(timeout=0.6)

            aux_state = self._aux_telnet_client.state
            self.client._state.keypad_lock = aux_state.keypad_lock
            self.client._state.edid_auto = aux_state.edid_auto
            self.client._state.hdcp_in = aux_state.hdcp_in.copy() if aux_state.hdcp_in is not None else None
            self.client._state.hpin = aux_state.hpin.copy()
            self.client._state.hpout = aux_state.hpout.copy()

            self._last_telnet_ok = datetime.now(timezone.utc)
            self._last_telnet_error = None
            self._aux_telnet_last_ok = time.monotonic()
            self.async_set_updated_data(self.client.state)
        except Exception as err:  # noqa: BLE001
            self._last_telnet_error = self._error_text(err)
            _LOGGER.debug("Aux telnet probe skipped/failed while on HTTP transport: %s", err)
        finally:
            await self._aux_telnet_client.async_close()

    async def _async_try_telnet_aux_hydration(self) -> None:
        """Best-effort hydration for optional telnet-only data.

        Failures here should not break setup/refresh because RT already confirms
        control connectivity.
        """
        try:
            await self.client.async_query_hpin()
            await self.client.async_query_hpout()
            await self._maybe_refresh_telnet_labels(force=True)
        except Exception as err:  # noqa: BLE001
            _LOGGER.debug("Optional telnet hydration skipped/failed: %s", err)

    async def _async_try_promote_http_to_telnet(self) -> bool:
        """In AUTO mode, periodically try switching active transport back to telnet."""
        now = time.monotonic()
        if not self._auto_promote_telnet_probe.should_attempt(now):
            return False

        self._auto_promote_telnet_probe.record_attempt(now)
        try:
            await self.client.async_connect()
            await self.client.async_query_rt()
            self._last_telnet_ok = datetime.now(timezone.utc)
            self._last_telnet_error = None
            await self._async_try_telnet_aux_hydration()
            await self._probe_with_backoff(self._vr_probe, self.client.async_query_vr)
            self._active_transport = TRANSPORT_TELNET
            from .telnet_transport import Asp882aTelnetTransport

            self._transport = Asp882aTelnetTransport(self.client)
            _LOGGER.debug("AUTO transport promotion succeeded; switching back to telnet")
            return True
        except Exception as err:  # noqa: BLE001
            self._last_telnet_error = self._error_text(err)
            self._auto_promote_telnet_probe.record_failure()
            _LOGGER.debug("AUTO transport promotion attempt failed: %s", err)
            try:
                await self.client.async_close()
            except asyncio.CancelledError:
                pass
            return False

    async def _activate_http(self) -> None:
        self._active_transport = TRANSPORT_HTTP_CGI
        self._transport = self.http_client
        self._auto_promote_telnet_probe.succeeded = False
        self._auto_promote_telnet_probe.exhausted = False

    async def _activate_telnet(self) -> None:
        self._active_transport = TRANSPORT_TELNET
        from .telnet_transport import Asp882aTelnetTransport

        await self.client.async_connect()
        self._transport = Asp882aTelnetTransport(self.client)

    async def _async_update_data(self) -> Asp882aState:
        try:
            if self.using_http:
                state = await self._async_refresh_http_state()
                if self._configured_transport == TRANSPORT_AUTO:
                    promoted = await self._async_try_promote_http_to_telnet()
                    if promoted:
                        return self.client.state
                await self._async_try_aux_telnet_probe()
                return state

            await self.client.async_refresh()
            self._last_telnet_ok = datetime.now(timezone.utc)
            self._last_telnet_error = None
            probe_timeout = 0.6
            await self._probe_with_backoff(self._vr_probe, self.client.async_query_vr)
            await self._probe_with_backoff(self._kl_probe, lambda: self.client.async_query_keypad_lock(timeout=probe_timeout))
            await self._probe_with_backoff(self._aedid_probe, lambda: self.client.async_query_edid_auto(timeout=probe_timeout))
            await self._probe_with_backoff(self._hdcpin_probe, lambda: self.client.async_query_hdcp_in(timeout=probe_timeout))
            await self._maybe_refresh_telnet_labels()
            return self.client.state
        except Exception as err:  # noqa: BLE001
            self._last_telnet_error = self._error_text(err)
            if self._configured_transport == TRANSPORT_AUTO and not self.using_http:
                _LOGGER.debug("AUTO mode telnet refresh failed; temporarily using HTTP CGI: %s", err)
                await self.client.async_close()
                await self._activate_http()
                try:
                    state = await self._async_refresh_http_state()
                except Exception as http_err:  # noqa: BLE001
                    self._last_http_error = self._error_text(http_err)
                    raise UpdateFailed(f"Failed to refresh asp882a state: {http_err}") from http_err
                await self._async_try_aux_telnet_probe()
                return state
            raise UpdateFailed(f"Failed to refresh asp882a state: {err}") from err

    async def _async_refresh_http_state(self, *, force_labels: bool = False, force_system: bool = False) -> Asp882aState:
        try:
            route = await self.http_client.async_get_route_map()
        except Exception as err:  # noqa: BLE001
            self._last_http_error = self._error_text(err)
            if self.client.state.route:
                self.client._state.connected = False
                return self.client.state
            raise

        self._last_http_ok = datetime.now(timezone.utc)
        self._last_http_error = None
        if len(route) in PROFILES_BY_OUTPUTS:
            self._http_profile = PROFILES_BY_OUTPUTS[len(route)]

        self.client._state.route = route
        self.client._state.connected = True
        self.client._state.hpin = [False] * self.input_max
        self.client._state.hpout = [False] * self.output_count

        now = time.monotonic()
        should_labels = force_labels or self._http_labels_probe.should_attempt(now)
        if should_labels:
            self._http_labels_probe.record_attempt(now)
            try:
                labels = await self.http_client.async_get_labels()
            except Exception as err:  # noqa: BLE001
                self._http_labels_probe.record_failure()
                self._last_http_error = self._error_text(err)
                _LOGGER.debug("HTTP labels refresh failed; preserving previous labels: %s", err)
            else:
                self.client.cache_labels(labels.input_labels, labels.output_labels, labels.preset_labels)
                self._http_labels_probe.record_success()
                self._last_labels_ok = datetime.now(timezone.utc)

        should_system = force_system or self._http_system_probe.should_attempt(now)
        if should_system:
            self._http_system_probe.record_attempt(now)
            try:
                self._apply_system_info(await self.http_client.async_get_system_info())
            except Exception as err:  # noqa: BLE001
                self._http_system_probe.record_failure()
                self._last_http_error = self._error_text(err)
                _LOGGER.debug("HTTP system refresh failed; preserving previous system info: %s", err)
            else:
                self._http_system_probe.record_success()

        return self.client.state

    def _labels_need_hydration(self, state: Asp882aState) -> bool:
        if not state.input_labels or not state.output_labels:
            return True

        has_any_input_labels = any(label for label in state.input_labels)
        has_any_output_labels = any(label for label in state.output_labels)
        has_any_preset_labels = any(label for label in state.preset_labels)

        if not (has_any_input_labels and has_any_output_labels and has_any_preset_labels):
            return True

        if self.show_route_labels:
            if any(not label for label in state.input_labels):
                return True
            if any(not label for label in state.output_labels):
                return True

        return False

    async def _maybe_refresh_telnet_labels(self, *, force: bool = False) -> None:
        now = time.monotonic()
        if not force:
            if not self._labels_need_hydration(self.client.state):
                return
            if not self._telnet_labels_probe.should_attempt(now):
                return

        self._telnet_labels_probe.record_attempt(now)
        try:
            profile = self.client.profile
            input_labels = [await self.client.async_query_input_label(idx) for idx in range(1, profile.input_max + 1)]
            output_labels = [await self.client.async_query_output_label(idx) for idx in range(1, profile.output_count + 1)]
            preset_labels = [await self.client.async_query_preset_label(idx) for idx in range(1, profile.preset_max + 1)]
            self.client.cache_labels(input_labels, output_labels, preset_labels)
            self._telnet_labels_probe.record_success()
            self._last_labels_ok = datetime.now(timezone.utc)
        except Exception as err:  # noqa: BLE001
            self._telnet_labels_probe.record_failure()
            _LOGGER.debug("Telnet label refresh skipped/failed: %s", err)

    def _apply_system_info(self, system_info: dict[str, Any]) -> None:
        fw = system_info.get("fwvr") or system_info.get("firmware") or system_info.get("vr")
        if fw is not None:
            self.client._state.firmware = str(fw)
        autoedid = system_info.get("autoedid")
        if autoedid is not None:
            try:
                self.client._state.edid_auto = bool(int(autoedid))
            except (TypeError, ValueError):
                self.client._state.edid_auto = bool(autoedid)
        ip = system_info.get("ip")
        if ip:
            self.client._state.ip_address = str(ip)

    async def _handle_push_update(self, state: Asp882aState) -> None:
        self.hass.loop.call_soon_threadsafe(self.async_set_updated_data, state)

    async def async_set_single_output(self, output: int, input_: int) -> Asp882aState:
        if self.using_http:
            await self.http_client.async_set_single_output(output, input_)
            return await self._async_refresh_http_state(force_labels=False, force_system=False)
        await self.client.async_set_single_output(output, input_)
        return await self.client.async_query_rt()

    async def async_set_route_map(self, outputs: list[int | str]) -> Asp882aState:
        if self.using_http:
            effective_outputs = outputs
            if any(str(value).strip().upper() == "X" for value in outputs):
                current = await self.http_client.async_get_route_map()
                effective_outputs = [
                    current[idx] if str(value).strip().upper() == "X" else value
                    for idx, value in enumerate(outputs)
                ]
            await self.http_client.async_set_route_map(effective_outputs)
            return await self._async_refresh_http_state(force_labels=False, force_system=False)
        await self.client.async_set_route_map(outputs)
        return await self.client.async_query_rt()

    async def async_preset_recall(self, preset: int) -> Asp882aState:
        if self.using_http:
            await self.http_client.async_preset_recall(preset)
            return await self._async_refresh_http_state(force_labels=False, force_system=False)
        await self.client.async_preset_recall(preset)
        return await self.client.async_query_rt()

    async def async_preset_store(self, preset: int) -> Asp882aState:
        if self.using_http:
            await self.http_client.async_preset_store(preset)
            return await self._async_refresh_http_state(force_labels=False, force_system=False)
        await self.client.async_preset_store(preset)
        return self.client.state

    async def async_refresh_now(self) -> Asp882aState:
        await self.async_request_refresh()
        return self.data

    async def async_set_keypad_lock(self, enabled: bool) -> Asp882aState:
        await self.client.async_keypad_lock(enabled)
        return self.client.state

    async def async_set_edid_auto(self, enabled: bool) -> Asp882aState:
        await self.client.async_set_edid_auto(enabled)
        return self.client.state

    async def async_set_hdcp_in(self, mask: list[bool]) -> Asp882aState:
        await self.client.async_set_hdcp_in(mask)
        return self.client.state

    async def async_set_input_label(self, input_: int, label: str) -> Asp882aState:
        if self.using_http:
            labels = self.data.input_labels.copy()
            labels[input_ - 1] = label
            await self.http_client.async_set_input_labels(labels)
            return await self._async_refresh_http_state(force_labels=True)
        await self.client.async_set_input_label(input_, label)
        return self.client.state

    async def async_set_output_label(self, output: int, label: str) -> Asp882aState:
        if self.using_http:
            labels = self.data.output_labels.copy()
            labels[output - 1] = label
            await self.http_client.async_set_output_labels(labels)
            return await self._async_refresh_http_state(force_labels=True)
        await self.client.async_set_output_label(output, label)
        return self.client.state

    async def async_set_preset_label(self, preset: int, label: str) -> Asp882aState:
        if self.using_http:
            labels = self.data.preset_labels.copy()
            labels[preset - 1] = label
            await self.http_client.async_set_preset_labels(labels)
            return await self._async_refresh_http_state(force_labels=True)
        await self.client.async_set_preset_label(preset, label)
        return self.client.state

    async def async_refresh_labels(self) -> Asp882aState:
        if self.using_http:
            return await self._async_refresh_http_state(force_labels=True)

        await self._maybe_refresh_telnet_labels(force=True)
        state = self.client.state
        self.async_set_updated_data(state)
        return state

    async def async_shutdown(self) -> None:
        await self.client.async_close()
        await self._aux_telnet_client.async_close()
