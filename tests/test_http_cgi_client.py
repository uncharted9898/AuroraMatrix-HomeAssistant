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

aiohttp_mod = types.ModuleType("aiohttp")
class _ClientSession:  # pragma: no cover - stub
    pass
aiohttp_mod.ClientSession = _ClientSession
aiohttp_mod.ClientError = Exception
sys.modules["aiohttp"] = aiohttp_mod

ha_pkg = types.ModuleType("homeassistant")
helpers_pkg = types.ModuleType("homeassistant.helpers")
aiohttp_pkg = types.ModuleType("homeassistant.helpers.aiohttp_client")

def _unused_session(_hass):
    raise RuntimeError("session not expected in tests")

aiohttp_pkg.async_get_clientsession = _unused_session
sys.modules["homeassistant"] = ha_pkg
sys.modules["homeassistant.helpers"] = helpers_pkg
sys.modules["homeassistant.helpers.aiohttp_client"] = aiohttp_pkg

const_spec = importlib.util.spec_from_file_location(f"{PKG_NAME}.const", PKG_PATH / "const.py")
const_module = importlib.util.module_from_spec(const_spec)
sys.modules[f"{PKG_NAME}.const"] = const_module
assert const_spec and const_spec.loader
const_spec.loader.exec_module(const_module)

transport_spec = importlib.util.spec_from_file_location(f"{PKG_NAME}.transport", PKG_PATH / "transport.py")
transport_module = importlib.util.module_from_spec(transport_spec)
sys.modules[f"{PKG_NAME}.transport"] = transport_module
assert transport_spec and transport_spec.loader
transport_spec.loader.exec_module(transport_module)

http_spec = importlib.util.spec_from_file_location(f"{PKG_NAME}.http_cgi_client", PKG_PATH / "http_cgi_client.py")
http_module = importlib.util.module_from_spec(http_spec)
sys.modules[f"{PKG_NAME}.http_cgi_client"] = http_module
assert http_spec and http_spec.loader
http_spec.loader.exec_module(http_module)

Asp882aHttpCgiClient = http_module.Asp882aHttpCgiClient


class _FakeResponse:
    def __init__(self, payload=None, text=""):
        self._payload = payload
        self._text = text

    async def __aenter__(self):
        return self

    async def __aexit__(self, exc_type, exc, tb):
        return False

    def raise_for_status(self):
        return None

    async def json(self, content_type=None):
        return self._payload

    async def text(self):
        return self._text


class _FakeSession:
    def __init__(self, responses):
        self._responses = list(responses)
        self.posts = []
        self.gets = []

    def post(self, url, data, timeout):
        self.posts.append((url, dict(data), timeout))
        return _FakeResponse(payload=self._responses.pop(0))

    def get(self, url, timeout):
        self.gets.append((url, timeout))
        return _FakeResponse(text="edid-data")


def test_http_cgi_parse_and_setters() -> None:
    async def run() -> None:
        session = _FakeSession(
            [
                [{"i": "1"}, {"i": 9}, {"i": "2"}, {"i": "3"}],
                {
                    "in": [{"n": "In1"}, {"n": ""}, {"n": "In3"}, {"n": None}],
                    "out": [{"n": "Out1"}, {"n": "Out2"}, {"n": "Out3"}, {"n": "Out4"}],
                    "preset": [{"n": "P1"}, {"n": "P2"}],
                },
                {"fwvr": "1.2.3", "ip": "192.168.1.10", "autoedid": 1},
                {"status": 1},
            ]
        )
        client = Asp882aHttpCgiClient("127.0.0.1", session=session)
        route = await client.async_get_route_map()
        labels = await client.async_get_labels()
        system = await client.async_get_system_info()
        await client.async_set_route_map([1, 9, 2, 3])

        assert route == [1, 9, 2, 3]
        assert labels.input_labels == ["In1", None, "In3", None]
        assert labels.output_labels[1] == "Out2"
        assert labels.preset_labels[0] == "P1"
        assert system["fwvr"] == "1.2.3"
        assert session.posts[-1][1]["param2"] == "1923"

    asyncio.run(run())


def test_http_cgi_single_output_read_modify_write_and_validation() -> None:
    async def run() -> None:
        session = _FakeSession(
            [
                [{"i": 1}, {"i": 2}, {"i": 3}, {"i": 4}],
                {"status": 1},
                [{"i": 1}, {"i": 2}, {"i": 3}, {"i": 4}],
                {"status": 1},
            ]
        )
        client = Asp882aHttpCgiClient("127.0.0.1", session=session)

        await client.async_set_single_output(3, 9)
        assert session.posts[1][1]["param2"] == "1294"

        try:
            await client.async_set_single_output(1, 0)
        except ValueError as err:
            assert "Unroute not supported" in str(err)
        else:
            raise AssertionError("Expected ValueError for 0 token")

    asyncio.run(run())


def test_http_cgi_edid_view_and_x_emulation_example() -> None:
    async def run() -> None:
        session = _FakeSession([{"status": 1}])
        client = Asp882aHttpCgiClient("127.0.0.1", session=session)
        edid = await client.async_edid_view()
        assert edid == "edid-data"

        current = [1, 2, 3, 4]
        requested = ["X", 9, "X", 1]
        emulated = [current[idx] if str(value).upper() == "X" else value for idx, value in enumerate(requested)]
        assert emulated == [1, 9, 3, 1]

    asyncio.run(run())
