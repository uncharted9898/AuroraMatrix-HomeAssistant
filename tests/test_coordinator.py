from __future__ import annotations

import asyncio
import importlib.util
import sys
import types
from datetime import datetime, timezone
from pathlib import Path

PKG_NAME = "asp882a_testpkg_coordinator"
PKG_PATH = Path(__file__).resolve().parents[1] / "custom_components" / "asp882a"

pkg = types.ModuleType(PKG_NAME)
pkg.__path__ = [str(PKG_PATH)]
sys.modules[PKG_NAME] = pkg

# Minimal Home Assistant stubs needed by coordinator.py imports.
ha_mod = types.ModuleType("homeassistant")
sys.modules["homeassistant"] = ha_mod

ha_config_entries = types.ModuleType("homeassistant.config_entries")
ha_config_entries.ConfigEntry = object
sys.modules["homeassistant.config_entries"] = ha_config_entries

ha_core = types.ModuleType("homeassistant.core")
ha_core.HomeAssistant = object
sys.modules["homeassistant.core"] = ha_core

ha_helpers = types.ModuleType("homeassistant.helpers")
sys.modules["homeassistant.helpers"] = ha_helpers

ha_update_coordinator = types.ModuleType("homeassistant.helpers.update_coordinator")


class UpdateFailed(Exception):
    pass


class DataUpdateCoordinator:
    def __class_getitem__(cls, _item):
        return cls

    def __init__(self, *args, **kwargs) -> None:
        return None


ha_update_coordinator.UpdateFailed = UpdateFailed
ha_update_coordinator.DataUpdateCoordinator = DataUpdateCoordinator
sys.modules["homeassistant.helpers.update_coordinator"] = ha_update_coordinator

const_spec = importlib.util.spec_from_file_location(f"{PKG_NAME}.const", PKG_PATH / "const.py")
const_module = importlib.util.module_from_spec(const_spec)
sys.modules[f"{PKG_NAME}.const"] = const_module
assert const_spec and const_spec.loader
const_spec.loader.exec_module(const_module)

client_spec = importlib.util.spec_from_file_location(f"{PKG_NAME}.client", PKG_PATH / "client.py")
client_module = importlib.util.module_from_spec(client_spec)
sys.modules[f"{PKG_NAME}.client"] = client_module
assert client_spec and client_spec.loader
client_spec.loader.exec_module(client_module)

probe_spec = importlib.util.spec_from_file_location(f"{PKG_NAME}.probe", PKG_PATH / "probe.py")
probe_module = importlib.util.module_from_spec(probe_spec)
sys.modules[f"{PKG_NAME}.probe"] = probe_module
assert probe_spec and probe_spec.loader
probe_spec.loader.exec_module(probe_module)

http_cgi_module = types.ModuleType(f"{PKG_NAME}.http_cgi_client")


class Asp882aHttpCgiClient:
    pass


http_cgi_module.Asp882aHttpCgiClient = Asp882aHttpCgiClient
sys.modules[f"{PKG_NAME}.http_cgi_client"] = http_cgi_module

transport_spec = importlib.util.spec_from_file_location(f"{PKG_NAME}.transport", PKG_PATH / "transport.py")
transport_module = importlib.util.module_from_spec(transport_spec)
sys.modules[f"{PKG_NAME}.transport"] = transport_module
assert transport_spec and transport_spec.loader
transport_spec.loader.exec_module(transport_module)

coordinator_spec = importlib.util.spec_from_file_location(f"{PKG_NAME}.coordinator", PKG_PATH / "coordinator.py")
coordinator_module = importlib.util.module_from_spec(coordinator_spec)
sys.modules[f"{PKG_NAME}.coordinator"] = coordinator_module
assert coordinator_spec and coordinator_spec.loader
coordinator_spec.loader.exec_module(coordinator_module)

Asp882aCoordinator = coordinator_module.Asp882aCoordinator
Asp882aClient = client_module.Asp882aClient
BackoffProbe = probe_module.BackoffProbe
PROFILE_882A = client_module.PROFILE_882A
TRANSPORT_HTTP_CGI = const_module.TRANSPORT_HTTP_CGI


class FakeHttpClientRouteFail:
    async def async_get_route_map(self) -> list[int]:
        raise RuntimeError("route failed")


class FakeHttpClientLabelSystemFail:
    async def async_get_route_map(self) -> list[int]:
        return [1] * 8

    async def async_get_labels(self):
        raise RuntimeError("labels failed")

    async def async_get_system_info(self) -> dict[str, str]:
        raise RuntimeError("system failed")


def _build_coordinator(http_client: object) -> Asp882aCoordinator:
    coordinator = Asp882aCoordinator.__new__(Asp882aCoordinator)
    coordinator.http_client = http_client
    coordinator.client = Asp882aClient("127.0.0.1", 23, timeout=1)
    coordinator._active_transport = TRANSPORT_HTTP_CGI
    coordinator._http_profile = PROFILE_882A
    coordinator._http_labels_probe = BackoffProbe(max_attempts=9999, min_interval_s=0)
    coordinator._http_system_probe = BackoffProbe(max_attempts=9999, min_interval_s=0)
    coordinator._last_http_error = None
    coordinator._last_http_ok = None
    coordinator._last_labels_ok = None
    return coordinator


def test_http_refresh_route_failure_returns_stale_state_and_marks_disconnected() -> None:
    async def run() -> None:
        coordinator = _build_coordinator(FakeHttpClientRouteFail())
        coordinator.client._state.route = [7] * 8
        coordinator.client._state.connected = True

        state = await coordinator._async_refresh_http_state()

        assert state.route == [7] * 8
        assert state.connected is False
        assert coordinator._last_http_error == "route failed"

    asyncio.run(run())


def test_http_refresh_tolerates_label_and_system_failures() -> None:
    async def run() -> None:
        coordinator = _build_coordinator(FakeHttpClientLabelSystemFail())
        coordinator.client._state.input_labels[0] = "Input 1"
        coordinator.client._state.output_labels[0] = "Output 1"
        coordinator.client._state.preset_labels[0] = "Preset 1"
        coordinator.client._state.firmware = "1.2.3"
        coordinator.client._state.ip_address = "10.0.0.5"

        state = await coordinator._async_refresh_http_state(force_labels=True, force_system=True)

        assert state.route == [1] * 8
        assert state.connected is True
        assert state.input_labels[0] == "Input 1"
        assert state.output_labels[0] == "Output 1"
        assert state.preset_labels[0] == "Preset 1"
        assert state.firmware == "1.2.3"
        assert state.ip_address == "10.0.0.5"
        assert coordinator._last_http_ok is not None
        assert isinstance(coordinator._last_http_ok, datetime)
        assert coordinator._last_http_ok.tzinfo == timezone.utc
        assert coordinator._last_http_error == "system failed"

    asyncio.run(run())



def test_auto_promote_failure_with_cancelled_close_is_non_fatal() -> None:
    async def run() -> None:
        coordinator = Asp882aCoordinator.__new__(Asp882aCoordinator)
        coordinator._auto_promote_telnet_probe = BackoffProbe(max_attempts=9999, min_interval_s=0)
        coordinator._last_telnet_ok = None
        coordinator._last_telnet_error = None

        class _FakeClient:
            async def async_connect(self) -> None:
                return None

            async def async_query_rt(self) -> None:
                raise RuntimeError("promotion failed")

            async def async_close(self) -> None:
                raise asyncio.CancelledError

        coordinator.client = _FakeClient()

        promoted = await coordinator._async_try_promote_http_to_telnet()

        assert promoted is False
        assert coordinator._last_telnet_error == "promotion failed"

    asyncio.run(run())


def test_activate_http_resets_auto_promote_probe_state() -> None:
    async def run() -> None:
        coordinator = Asp882aCoordinator.__new__(Asp882aCoordinator)
        coordinator.http_client = object()
        coordinator._auto_promote_telnet_probe = BackoffProbe(max_attempts=9999, min_interval_s=60)
        coordinator._auto_promote_telnet_probe.succeeded = True
        coordinator._auto_promote_telnet_probe.exhausted = True

        await coordinator._activate_http()

        assert coordinator._auto_promote_telnet_probe.succeeded is False
        assert coordinator._auto_promote_telnet_probe.exhausted is False

    asyncio.run(run())
