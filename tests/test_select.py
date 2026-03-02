from __future__ import annotations

import asyncio
import importlib.util
import sys
import types
from pathlib import Path

PKG_NAME = "asp882a_testpkg"
PKG_PATH = Path(__file__).resolve().parents[1] / "custom_components" / "asp882a"

pkg = types.ModuleType(PKG_NAME)
pkg.__path__ = [str(PKG_PATH)]
sys.modules[PKG_NAME] = pkg

ha_pkg = types.ModuleType("homeassistant")
components_pkg = types.ModuleType("homeassistant.components")
select_pkg = types.ModuleType("homeassistant.components.select")
config_entries_pkg = types.ModuleType("homeassistant.config_entries")
core_pkg = types.ModuleType("homeassistant.core")
helpers_pkg = types.ModuleType("homeassistant.helpers")
entity_platform_pkg = types.ModuleType("homeassistant.helpers.entity_platform")
update_coordinator_pkg = types.ModuleType("homeassistant.helpers.update_coordinator")


class _SelectEntity:
    pass


class _ConfigEntry:
    pass


class _HomeAssistant:
    pass


class _AddEntitiesCallback:
    pass


class _CoordinatorEntity:
    @classmethod
    def __class_getitem__(cls, _item):
        return cls

    def __init__(self, coordinator) -> None:
        self.coordinator = coordinator


select_pkg.SelectEntity = _SelectEntity
config_entries_pkg.ConfigEntry = _ConfigEntry
core_pkg.HomeAssistant = _HomeAssistant
entity_platform_pkg.AddEntitiesCallback = _AddEntitiesCallback
update_coordinator_pkg.CoordinatorEntity = _CoordinatorEntity

sys.modules["homeassistant"] = ha_pkg
sys.modules["homeassistant.components"] = components_pkg
sys.modules["homeassistant.components.select"] = select_pkg
sys.modules["homeassistant.config_entries"] = config_entries_pkg
sys.modules["homeassistant.core"] = core_pkg
sys.modules["homeassistant.helpers"] = helpers_pkg
sys.modules["homeassistant.helpers.entity_platform"] = entity_platform_pkg
sys.modules["homeassistant.helpers.update_coordinator"] = update_coordinator_pkg

coordinator_stub = types.ModuleType(f"{PKG_NAME}.coordinator")
coordinator_stub.Asp882aCoordinator = object
sys.modules[f"{PKG_NAME}.coordinator"] = coordinator_stub

pkg.COORDINATOR = "coordinator"

const_spec = importlib.util.spec_from_file_location(f"{PKG_NAME}.const", PKG_PATH / "const.py")
const_module = importlib.util.module_from_spec(const_spec)
sys.modules[f"{PKG_NAME}.const"] = const_module
assert const_spec and const_spec.loader
const_spec.loader.exec_module(const_module)

select_spec = importlib.util.spec_from_file_location(f"{PKG_NAME}.select", PKG_PATH / "select.py")
select_module = importlib.util.module_from_spec(select_spec)
sys.modules[f"{PKG_NAME}.select"] = select_module
assert select_spec and select_spec.loader
select_spec.loader.exec_module(select_module)

Asp882aOutputSelect = select_module.Asp882aOutputSelect


class _FakeConfigEntry:
    entry_id = "entry-123"


class _FakeState:
    def __init__(self, *, route: list[int], input_labels: list[str | None], output_labels: list[str | None]) -> None:
        self.route = route
        self.input_labels = input_labels
        self.output_labels = output_labels


class _FakeTransportCapabilities:
    def __init__(self, *, supports_mute_token: bool, supports_unroute_token: bool) -> None:
        self.supports_mute_token = supports_mute_token
        self.supports_unroute_token = supports_unroute_token


class _FakeCoordinator:
    def __init__(
        self,
        *,
        input_max: int,
        supports_mute_token: bool,
        supports_unroute_token: bool,
        show_route_labels: bool,
        route: list[int],
        input_labels: list[str | None],
        output_labels: list[str | None],
    ) -> None:
        self.config_entry = _FakeConfigEntry()
        self.device_info = {}
        self.input_max = input_max
        self.show_route_labels = show_route_labels
        self.supports_mute_token = supports_mute_token
        self.transport_capabilities = _FakeTransportCapabilities(
            supports_mute_token=supports_mute_token,
            supports_unroute_token=supports_unroute_token,
        )
        self.data = _FakeState(route=route, input_labels=input_labels, output_labels=output_labels)
        self.calls: list[tuple[int, int]] = []

    async def async_set_single_output(self, output: int, value: int) -> None:
        self.calls.append((output, value))


def test_output_select_options_use_labels_and_fallbacks() -> None:
    coordinator = _FakeCoordinator(
        input_max=4,
        supports_mute_token=True,
        supports_unroute_token=True,
        show_route_labels=True,
        route=[3],
        input_labels=["Apple TV", "   ", None, "PC"],
        output_labels=["Living Room"],
    )
    entity = Asp882aOutputSelect(coordinator, 0)

    assert entity.options == [
        "0: Unrouted",
        "1: Apple TV",
        "2: Input 2",
        "3: Input 3",
        "4: PC",
        "9: Mute",
    ]
    assert entity.current_option == "3: Input 3"
    assert entity.name == "Output 1 — Living Room"


def test_output_select_options_are_stable_tokens_when_route_labels_disabled() -> None:
    coordinator = _FakeCoordinator(
        input_max=4,
        supports_mute_token=True,
        supports_unroute_token=True,
        show_route_labels=False,
        route=[3],
        input_labels=["Apple TV", "Input 2", "Input 3", "Input 4"],
        output_labels=["Living Room"],
    )
    entity = Asp882aOutputSelect(coordinator, 0)

    assert entity.options == ["0", "1", "2", "3", "4", "9"]
    assert entity.current_option == "3"


def test_output_select_omits_unsupported_unroute_and_mute_tokens() -> None:
    coordinator = _FakeCoordinator(
        input_max=3,
        supports_mute_token=False,
        supports_unroute_token=False,
        show_route_labels=False,
        route=[2],
        input_labels=[None, None, None],
        output_labels=[None],
    )
    entity = Asp882aOutputSelect(coordinator, 0)

    assert entity.options == ["1", "2", "3"]


def test_output_select_mute_and_numbered_options_route_correct_tokens() -> None:
    async def run() -> None:
        coordinator = _FakeCoordinator(
            input_max=4,
            supports_mute_token=True,
            supports_unroute_token=True,
            show_route_labels=True,
            route=[1],
            input_labels=["Console", None, None, None],
            output_labels=[None],
        )
        entity = Asp882aOutputSelect(coordinator, 0)

        await entity.async_select_option("3")
        await entity.async_select_option("3: Something")
        await entity.async_select_option("9: Mute")

        assert coordinator.calls == [(1, 3), (1, 3), (1, 9)]

    asyncio.run(run())


def test_output_select_rejects_unsupported_tokens() -> None:
    async def run() -> None:
        coordinator = _FakeCoordinator(
            input_max=4,
            supports_mute_token=False,
            supports_unroute_token=False,
            show_route_labels=False,
            route=[1],
            input_labels=[None, None, None, None],
            output_labels=[None],
        )
        entity = Asp882aOutputSelect(coordinator, 0)

        for option in ("0", "9", "bad"):
            try:
                await entity.async_select_option(option)
            except ValueError:
                pass
            else:
                raise AssertionError(f"Expected ValueError for {option}")

    asyncio.run(run())
