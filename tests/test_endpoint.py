from __future__ import annotations

import importlib.util
import sys
import types
from pathlib import Path

PKG_NAME = "asp882a_testpkg_endpoint"
PKG_PATH = Path(__file__).resolve().parents[1] / "custom_components" / "asp882a"

pkg = types.ModuleType(PKG_NAME)
pkg.__path__ = [str(PKG_PATH)]
sys.modules[PKG_NAME] = pkg

const_stub = types.ModuleType("homeassistant.const")
const_stub.CONF_HOST = "host"
const_stub.CONF_PORT = "port"
sys.modules["homeassistant.const"] = const_stub

spec = importlib.util.spec_from_file_location(f"{PKG_NAME}.endpoint", PKG_PATH / "endpoint.py")
module = importlib.util.module_from_spec(spec)
sys.modules[f"{PKG_NAME}.endpoint"] = module
assert spec and spec.loader
spec.loader.exec_module(module)

format_entry_endpoint = module.format_entry_endpoint


def test_format_entry_endpoint_prefers_data_values() -> None:
    assert format_entry_endpoint({"host": "10.0.0.5", "port": 23}, {"host": "ignored"}) == "10.0.0.5:23"


def test_format_entry_endpoint_falls_back_to_options() -> None:
    assert format_entry_endpoint({}, {"host": "10.0.0.7", "port": 24}) == "10.0.0.7:24"


def test_format_entry_endpoint_handles_missing_values() -> None:
    assert format_entry_endpoint({}, {}) == "unknown-host"
    assert format_entry_endpoint({"host": "  "}, {"port": 23}) == "unknown-host:23"
    assert format_entry_endpoint({"host": "matrix.local", "port": ""}, {}) == "matrix.local"
