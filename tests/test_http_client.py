from __future__ import annotations

import importlib.util
import sys
import types
from pathlib import Path

PKG_NAME = "asp882a_testpkg_compat"
PKG_PATH = Path(__file__).resolve().parents[1] / "custom_components" / "asp882a"

pkg = types.ModuleType(PKG_NAME)
pkg.__path__ = [str(PKG_PATH)]
sys.modules[PKG_NAME] = pkg

aiohttp_mod = types.ModuleType("aiohttp")
class _ClientSession:  # pragma: no cover - stub
    pass
aiohttp_mod.ClientSession = _ClientSession
aiohttp_mod.ClientError = Exception
sys.modules["aiohttp"] = aiohttp_mod

ha_pkg = types.ModuleType("homeassistant")
helpers_pkg = types.ModuleType("homeassistant.helpers")
aiohttp_pkg = types.ModuleType("homeassistant.helpers.aiohttp_client")
aiohttp_pkg.async_get_clientsession = lambda hass: None
sys.modules["homeassistant"] = ha_pkg
sys.modules["homeassistant.helpers"] = helpers_pkg
sys.modules["homeassistant.helpers.aiohttp_client"] = aiohttp_pkg

spec = importlib.util.spec_from_file_location(f"{PKG_NAME}.http_client", PKG_PATH / "http_client.py")
module = importlib.util.module_from_spec(spec)
sys.modules[f"{PKG_NAME}.http_client"] = module
assert spec and spec.loader
spec.loader.exec_module(module)


def test_http_client_compat_alias() -> None:
    assert module.Asp882aHttpClient.__name__ == "Asp882aHttpCgiClient"
