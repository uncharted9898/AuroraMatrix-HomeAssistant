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

Asp882aClient = client_module.Asp882aClient
normalize_route_map_tokens = client_module.normalize_route_map_tokens
PRESET_MIN = const_module.PRESET_MIN


def test_parser_handles_multiple_lines_and_flags() -> None:
    async def run() -> None:
        client = Asp882aClient("127.0.0.1", 23, timeout=1)
        await client._handle_line("~RT12345678")
        await client._handle_line("~HPIN 1 0 0 1 0 0 0 1")
        await client._handle_line("~HPOUT10101010")

        state = client.state
        assert state.route == [1, 2, 3, 4, 5, 6, 7, 8]
        assert state.hpin == [True, False, False, True, False, False, False, True]
        assert state.hpout == [True, False, True, False, True, False, True, False]

    asyncio.run(run())


def test_profile_detection_from_4_digit_rt() -> None:
    async def run() -> None:
        client = Asp882aClient("127.0.0.1", 23, timeout=1)
        await client._handle_line("~RT1234")
        await client._handle_line("~HPIN1010")
        await client._handle_line("~HPOUT 1 1 0 0")

        state = client.state
        assert client.profile.output_count == 4
        assert client.profile.input_max == 4
        assert client.profile.preset_max == 8
        assert state.route == [1, 2, 3, 4]
        assert state.hpin == [True, False, True, False]
        assert state.hpout == [True, True, False, False]

    asyncio.run(run())


def test_profile_detection_from_8_digit_rt() -> None:
    async def run() -> None:
        client = Asp882aClient("127.0.0.1", 23, timeout=1)
        await client._handle_line("~RT87654321")

        state = client.state
        assert client.profile.output_count == 8
        assert client.profile.input_max == 8
        assert client.profile.preset_max == 16
        assert state.route == [8, 7, 6, 5, 4, 3, 2, 1]

    asyncio.run(run())


def test_profile_detection_from_hpin_when_unknown() -> None:
    async def run() -> None:
        client = Asp882aClient("127.0.0.1", 23, timeout=1)

        await client._handle_line("~HPIN 1 0 0 1")

        state = client.state
        assert client.profile.model_name == "ASP-442A"
        assert client.profile.output_count == 4
        assert client.profile.input_max == 4
        assert len(state.route) == 4
        assert len(state.hpin) == 4
        assert len(state.hpout) == 4
        assert len(state.input_labels) == 4
        assert len(state.output_labels) == 4
        assert len(state.preset_labels) == 8
        assert state.hpin == [True, False, False, True]

    asyncio.run(run())


def test_profile_detection_from_hpout_when_unknown() -> None:
    async def run() -> None:
        client = Asp882aClient("127.0.0.1", 23, timeout=1)

        await client._handle_line("~HPOUT 1 0 0 1 1 0 1 0")

        state = client.state
        assert client.profile.model_name == "ASP-882A"
        assert client.profile.output_count == 8
        assert client.profile.input_max == 8
        assert len(state.route) == 8
        assert len(state.hpin) == 8
        assert len(state.hpout) == 8
        assert len(state.input_labels) == 8
        assert len(state.output_labels) == 8
        assert len(state.preset_labels) == 16
        assert state.hpout == [True, False, False, True, True, False, True, False]

    asyncio.run(run())


def test_strip_telnet_iac() -> None:
    payload = b"\xff\xfd\x01~RT11111111\r\xff\xfa\x18abc\xff\xf0~HPIN11111111\r"
    cleaned = Asp882aClient._strip_telnet_iac(payload)
    assert cleaned == b"~RT11111111\r~HPIN11111111\r"


def test_mock_server_refresh_and_set() -> None:
    async def run() -> None:
        route = [1] * 8

        async def handler(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
            try:
                while data := await reader.readuntil(b"\r"):
                    line = data.decode().strip()
                    if line == "?RT":
                        writer.write(("~RT" + "".join(str(v) for v in route) + "\r").encode())
                    elif line == "?HPIN":
                        writer.write(b"~HPIN 1 0 0 1 0 0 0 1\r")
                    elif line == "?HPOUT":
                        writer.write(b"~HPOUT11110000\r")
                    elif line.startswith("!RT"):
                        body = line[3:11]
                        for idx, char in enumerate(body):
                            if char != "X":
                                route[idx] = int(char)
                        writer.write(("~RT" + "".join(str(v) for v in route) + "\r").encode())
                    elif line == "?VR":
                        writer.write(b"~VR1.0.0\r")
                    await writer.drain()
            except asyncio.IncompleteReadError:
                pass
            finally:
                writer.close()
                await writer.wait_closed()

        server = await asyncio.start_server(handler, "127.0.0.1", 0)
        port = server.sockets[0].getsockname()[1]

        client = Asp882aClient("127.0.0.1", port, timeout=2)
        await client.async_connect()

        state = await client.async_refresh()
        assert state.route == [1] * 8
        assert state.hpin == [True, False, False, True, False, False, False, True]

        await client.async_set_single_output(3, 5)
        updated = await client.async_query_rt()
        assert updated.route == [1, 1, 5, 1, 1, 1, 1, 1]

        await client.async_close()
        server.close()
        await server.wait_closed()

    asyncio.run(run())


def test_pending_query_fails_immediately_on_disconnect() -> None:
    async def run() -> None:
        client = Asp882aClient("127.0.0.1", 23, timeout=1)

        future = asyncio.get_running_loop().create_future()
        client._pending[1] = (future, lambda line: line.startswith("~RT"))

        await client._handle_disconnect(ConnectionError("remote closed"))

        assert future.done()
        assert isinstance(future.exception(), ConnectionError)

    asyncio.run(run())


def test_query_matcher_supports_raw_line_response() -> None:
    async def run() -> None:
        client = Asp882aClient("127.0.0.1", 23, timeout=1)

        async def fake_send(_line: str) -> None:
            return None

        client.async_send = fake_send

        query_task = asyncio.create_task(
            client._query_for_match("LIN1", "?LIN1", lambda line: line == "Office")
        )
        await asyncio.sleep(0)
        await client._handle_line("Office")

        result = await query_task
        assert result == "Office"

    asyncio.run(run())


def test_query_for_with_retry_succeeds_on_second_attempt() -> None:
    async def run() -> None:
        client = Asp882aClient("127.0.0.1", 23, timeout=1)
        attempts = 0

        async def fake_query_for_match(
            _key: str,
            _query: str,
            _matcher,
            timeout: float | None = None,
        ) -> str:
            nonlocal attempts
            attempts += 1
            if attempts == 1:
                raise asyncio.TimeoutError
            assert timeout == 0.5
            return "~RT12345678"

        client._query_for_match = fake_query_for_match

        line = await client._query_for_with_retry(
            "RT",
            "?RT",
            lambda value: value.startswith("~RT"),
            timeout=0.5,
        )

        assert line == "~RT12345678"
        assert attempts == 2

    asyncio.run(run())


def test_query_for_with_retry_raises_after_exhausting_attempts() -> None:
    async def run() -> None:
        client = Asp882aClient("127.0.0.1", 23, timeout=1)
        attempts = 0

        async def always_timeout(
            _key: str,
            _query: str,
            _matcher,
            timeout: float | None = None,
        ) -> str:
            nonlocal attempts
            attempts += 1
            raise TimeoutError

        client._query_for_match = always_timeout

        try:
            await client._query_for_with_retry(
                "RT",
                "?RT",
                lambda value: value.startswith("~RT"),
            )
        except (TimeoutError, asyncio.TimeoutError):
            pass
        else:
            raise AssertionError("Expected timeout after retry attempts")

        assert attempts == 2

    asyncio.run(run())


def test_query_for_match_timeout_clears_pending() -> None:
    async def run() -> None:
        client = Asp882aClient("127.0.0.1", 23, timeout=1)

        async def fake_send(_line: str) -> None:
            return None

        client.async_send = fake_send

        try:
            await client._query_for_match("KL", "?KL", lambda line: line.startswith("~KL"), timeout=0.01)
        except (TimeoutError, asyncio.TimeoutError):
            pass
        else:
            raise AssertionError("Expected TimeoutError for missing response")

        assert not client._pending

    asyncio.run(run())


def test_parser_handles_ip_vccout_label_and_edid() -> None:
    async def run() -> None:
        client = Asp882aClient("127.0.0.1", 23, timeout=1)
        await client._handle_line("~RT12345678")
        await client._handle_line("~IPA-192.168.1.13")
        await client._handle_line("~VCCOUT3")
        await client._handle_line("~LIN2-Conference Room")
        await client._handle_line("~EDID1-00 FF A5")

        state = client.state
        assert state.ip_address == "192.168.1.13"
        assert state.last_vccout == 3
        assert state.input_labels[1] == "Conference Room"
        assert state.last_edid_read == {
            "input": 1,
            "bytes": ["00", "FF", "A5"],
            "raw": "00 FF A5",
        }

    asyncio.run(run())


def test_parser_handles_capability_probe_responses() -> None:
    async def run() -> None:
        client = Asp882aClient("127.0.0.1", 23, timeout=1)
        await client._handle_line("~KL1")
        await client._handle_line("~AEDID0")
        await client._handle_line("~HDCPIN 1 0 1 0 1 0 1 0")

        state = client.state
        assert state.keypad_lock is True
        assert state.edid_auto is False
        assert state.hdcp_in == [True, False, True, False, True, False, True, False]

    asyncio.run(run())


def test_query_input_label_uses_raw_line_while_push_lines_still_parse() -> None:
    async def run() -> None:
        client = Asp882aClient("127.0.0.1", 23, timeout=1)

        async def fake_send(_line: str) -> None:
            return None

        client.async_send = fake_send

        query_task = asyncio.create_task(client.async_query_input_label(2))
        await asyncio.sleep(0)
        await client._handle_line("~RT87654321")
        await client._handle_line("Conference Room")

        result = await query_task
        state = client.state

        assert result == "Conference Room"
        assert state.route == [8, 7, 6, 5, 4, 3, 2, 1]

    asyncio.run(run())


def test_query_input_label_accepts_prefixed_response_and_returns_label_only() -> None:
    async def run() -> None:
        client = Asp882aClient("127.0.0.1", 23, timeout=1)

        async def fake_send(_line: str) -> None:
            return None

        client.async_send = fake_send

        query_task = asyncio.create_task(client.async_query_input_label(2))
        await asyncio.sleep(0)
        await client._handle_line("~LIN2-Conference Room")

        result = await query_task
        assert result == "Conference Room"

    asyncio.run(run())


def test_query_output_label_accepts_prefixed_response_and_returns_label_only() -> None:
    async def run() -> None:
        client = Asp882aClient("127.0.0.1", 23, timeout=1)

        async def fake_send(_line: str) -> None:
            return None

        client.async_send = fake_send

        query_task = asyncio.create_task(client.async_query_output_label(3))
        await asyncio.sleep(0)
        await client._handle_line("~LOUT3-Lecture Hall")

        result = await query_task
        assert result == "Lecture Hall"

    asyncio.run(run())


def test_query_preset_label_accepts_prefixed_response_and_returns_label_only() -> None:
    async def run() -> None:
        client = Asp882aClient("127.0.0.1", 23, timeout=1)

        async def fake_send(_line: str) -> None:
            return None

        client.async_send = fake_send

        query_task = asyncio.create_task(client.async_query_preset_label(4))
        await asyncio.sleep(0)
        await client._handle_line("~LPR4-Boardroom")

        result = await query_task
        assert result == "Boardroom"

    asyncio.run(run())


def test_query_input_label_ignores_echoed_command() -> None:
    async def run() -> None:
        client = Asp882aClient("127.0.0.1", 23, timeout=1)

        async def fake_send(_line: str) -> None:
            return None

        client.async_send = fake_send

        query_task = asyncio.create_task(client.async_query_input_label(2))
        await asyncio.sleep(0)
        await client._handle_line("?LIN2")
        assert not query_task.done()

        await client._handle_line("Conference Room")
        result = await query_task
        assert result == "Conference Room"

    asyncio.run(run())


def test_resolve_pending_raw_line_satisfies_only_one_waiter() -> None:
    async def run() -> None:
        client = Asp882aClient("127.0.0.1", 23, timeout=1)
        loop = asyncio.get_running_loop()

        future1 = loop.create_future()
        future2 = loop.create_future()
        matcher = lambda line: not line.startswith("~")
        client._pending[1] = (future1, matcher)
        client._pending[2] = (future2, matcher)

        client._resolve_pending("Label A")

        assert future1.done()
        assert future1.result() == "Label A"
        assert not future2.done()

    asyncio.run(run())


def test_resolve_pending_push_line_satisfies_all_waiters() -> None:
    async def run() -> None:
        client = Asp882aClient("127.0.0.1", 23, timeout=1)
        loop = asyncio.get_running_loop()

        future1 = loop.create_future()
        future2 = loop.create_future()
        matcher = lambda line: line.startswith("~RT")
        client._pending[1] = (future1, matcher)
        client._pending[2] = (future2, matcher)

        client._resolve_pending("~RT12345678")

        assert future1.done()
        assert future2.done()

    asyncio.run(run())


def test_preset_command_validation_depends_on_profile() -> None:
    async def run() -> None:
        client = Asp882aClient("127.0.0.1", 23, timeout=1)
        sent: list[str] = []

        async def fake_send(line: str) -> None:
            sent.append(line)

        client.async_send = fake_send

        await client.async_preset_store(16)
        await client._handle_line("~RT1234")

        await client.async_preset_recall(8)
        assert sent == ["!PS16", "!PR8"]

        for value in (PRESET_MIN - 1, 9):
            try:
                await client.async_preset_recall(value)
            except ValueError:
                pass
            else:
                raise AssertionError("Expected ValueError for invalid recall preset")

    asyncio.run(run())


def test_rt_command_length_matches_detected_profile() -> None:
    async def run() -> None:
        client = Asp882aClient("127.0.0.1", 23, timeout=1)
        sent: list[str] = []

        async def fake_send(line: str) -> None:
            sent.append(line)

        client.async_send = fake_send

        await client.async_set_route_map([1, 1, 1, 1, 1, 1, 1, 1])
        await client._handle_line("~RT1234")
        await client.async_set_single_output(2, 4)
        await client.async_set_route_map([1, 2, 3, 4])

        assert sent == ["!RT11111111", "!RTX4XX", "!RT1234"]

    asyncio.run(run())


def test_set_route_map_supports_x_tokens_and_normalized_strings() -> None:
    async def run() -> None:
        client = Asp882aClient("127.0.0.1", 23, timeout=1)
        sent: list[str] = []

        async def fake_send(line: str) -> None:
            sent.append(line)

        client.async_send = fake_send

        await client.async_set_route_map([1, "X", 2, " 0 ", 3, "4", 5, 6])

        assert sent == ["!RT1X203456"]

    asyncio.run(run())


def test_route_map_token_validation_depends_on_profile() -> None:
    async def run() -> None:
        client = Asp882aClient("127.0.0.1", 23, timeout=1)

        async def fake_send(_line: str) -> None:
            return None

        client.async_send = fake_send

        await client.async_set_route_map([1, 2, 3, 4, 5, 6, 7, "9"])

        await client._handle_line("~RT1234")

        try:
            await client.async_set_route_map([1, 2, 3, "6"])
        except ValueError:
            pass
        else:
            raise AssertionError("Expected ValueError for 442A route token outside input range")

        await client.async_set_route_map([1, 2, 3, "9"])

    asyncio.run(run())


def test_route_map_token_normalization_rejects_multicharacters() -> None:
    tokens = normalize_route_map_tokens([1, " X ", 2], input_max=8)
    assert tokens == ["1", "X", "2"]

    for invalid in ("XX", "11"):
        try:
            normalize_route_map_tokens([invalid], input_max=8)
        except ValueError:
            pass
        else:
            raise AssertionError("Expected ValueError for multi-character route token")


def test_label_push_does_not_set_profile_without_route() -> None:
    async def run() -> None:
        client = Asp882aClient("127.0.0.1", 23, timeout=1)

        await client._handle_line("~LIN4-Four")

        assert client._profile is None

    asyncio.run(run())


def test_input_indexed_commands_require_min_input_id_of_1() -> None:
    async def run() -> None:
        client = Asp882aClient("127.0.0.1", 23, timeout=1)

        for method, args in (
            (client.async_set_input_label, (0, "Name")),
            (client.async_query_input_label, (0,)),
            (client.async_edid_read, (0,)),
            (client.async_edid_write, (0, ["00"] * 256)),
        ):
            try:
                await method(*args)
            except ValueError:
                pass
            else:
                raise AssertionError("Expected ValueError for input index 0")

    asyncio.run(run())


def test_edid_learn_rejects_digits_outside_output_count_for_442a() -> None:
    async def run() -> None:
        client = Asp882aClient("127.0.0.1", 23, timeout=1)
        await client._handle_line("~RT1234")

        async def fake_query(_key: str, _line: str) -> None:
            return None

        client._query_for = fake_query

        try:
            await client.async_edid_learn("1235")
        except ValueError:
            pass
        else:
            raise AssertionError("Expected ValueError for EDID mapping outside output range")

    asyncio.run(run())


def test_cached_labels_survive_later_push_updates() -> None:
    async def run() -> None:
        client = Asp882aClient("127.0.0.1", 23, timeout=1)

        await client._handle_line("~RT1234")
        client.cache_labels(["  Camera 1  ", None, "", None], [None], ["  Preset A  "])

        await client._handle_line("~HPIN1010")

        state = client.state
        assert state.input_labels[0] == "Camera 1"
        assert state.input_labels[2] is None
        assert state.preset_labels[0] == "Preset A"

    asyncio.run(run())


def test_async_keypad_lock_updates_state_when_response_omits_value() -> None:
    async def run() -> None:
        client = Asp882aClient("127.0.0.1", 23, timeout=1)

        async def fake_query_for_match(
            _key: str,
            _query: str,
            _matcher,
            timeout: float | None = None,
        ) -> str:
            return "~KL"

        client._query_for_match = fake_query_for_match

        await client.async_keypad_lock(True)
        assert client.state.keypad_lock is True

        await client.async_keypad_lock(False)
        assert client.state.keypad_lock is False

    asyncio.run(run())


def test_parser_handles_comma_separated_bool_flags() -> None:
    async def run() -> None:
        client = Asp882aClient("127.0.0.1", 23, timeout=1)

        await client._handle_line("~HPIN 1,0,0,1")

        state = client.state
        assert client.profile.output_count == 4
        assert state.hpin == [True, False, False, True]

    asyncio.run(run())


def test_async_set_hdcp_in_uses_compact_command_prefix() -> None:
    async def run() -> None:
        client = Asp882aClient("127.0.0.1", 23, timeout=1)
        sent_queries: list[str] = []

        async def fake_query_for_match(
            _key: str,
            query: str,
            _matcher,
            timeout: float | None = None,
        ) -> str:
            sent_queries.append(query)
            if query == "?HDCPIN":
                return "~HDCPIN1 0 1 0 1 0 1 0"
            return "~HDCPIN"

        client._query_for_match = fake_query_for_match

        await client.async_set_hdcp_in([True, False, True, False, True, False, True, False])

        assert sent_queries[0] == "!HDCPIN1 0 1 0 1 0 1 0"
        assert sent_queries[1] == "?HDCPIN"

    asyncio.run(run())


def test_async_set_hdcp_in_updates_state_without_response() -> None:
    async def run() -> None:
        client = Asp882aClient("127.0.0.1", 23, timeout=1)

        async def always_timeout(
            _key: str,
            _query: str,
            _matcher,
            timeout: float | None = None,
        ) -> str:
            raise TimeoutError

        client._query_for_match = always_timeout

        mask = [True, False, True, False, True, False, True, False]
        await client.async_set_hdcp_in(mask)

        assert client.state.hdcp_in == mask

    asyncio.run(run())


def test_async_set_single_output_allows_mute_token_9() -> None:
    async def run() -> None:
        client = Asp882aClient("127.0.0.1", 23, timeout=1)
        sent: list[str] = []

        async def fake_send(line: str) -> None:
            sent.append(line)

        client.async_send = fake_send

        await client.async_set_single_output(1, 9)

        assert sent == ["!RT9XXXXXXX"]

    asyncio.run(run())


def test_strip_ansi_sequences() -> None:
    raw = "\x1b[31mWelcome\x1b[0m \x1b[2JLogin:\x1b]0;Title\x07"
    assert Asp882aClient._strip_ansi(raw) == "Welcome Login:"


def test_login_prompt_with_ansi_banner_authenticates_and_parses_rt() -> None:
    async def run() -> None:
        route = [1] * 8

        async def handler(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
            authed = False
            waiting_password = False
            try:
                writer.write(b"\x1b[31m\x1b[1mWelcome\x1b[0m\rLogin:\r")
                await writer.drain()
                while data := await reader.readuntil(b"\r"):
                    line = data.decode(errors="ignore").strip()
                    if not authed:
                        if not waiting_password and line == "admin":
                            waiting_password = True
                            writer.write(b"Password:\r")
                        elif waiting_password and line == "secret":
                            authed = True
                        else:
                            waiting_password = False
                            writer.write(b"Login:\r")
                        await writer.drain()
                        continue

                    if line == "?RT":
                        writer.write(("~RT" + "".join(str(v) for v in route) + "\r").encode())
                        await writer.drain()
            except asyncio.IncompleteReadError:
                pass
            finally:
                writer.close()
                await writer.wait_closed()

        server = await asyncio.start_server(handler, "127.0.0.1", 0)
        port = server.sockets[0].getsockname()[1]

        client = Asp882aClient("127.0.0.1", port, timeout=1, username="admin", password="secret")
        await client.async_connect()
        state = await client.async_query_rt()

        assert state.route == [1] * 8

        await client.async_close()
        server.close()
        await server.wait_closed()

    asyncio.run(run())




def test_login_prompt_sends_crlf_credentials() -> None:
    async def run() -> None:
        client = Asp882aClient("127.0.0.1", 23, timeout=1, username="admin", password="secret")
        sent_payloads: list[bytes] = []

        async def fake_send_bytes(payload: bytes) -> None:
            sent_payloads.append(payload)

        async def fake_wait_for_recent_text_contains(_needle: str, timeout: float | None = None) -> bool:
            return True

        async def fake_wait_for_incoming_text(_timeout: float) -> None:
            return None

        async def fake_query_for_match(*_args, **_kwargs) -> str:
            return "~RT12345678"

        class _FakeWriter:
            def is_closing(self) -> bool:
                return False

        client._writer = _FakeWriter()
        client._auth_required = True
        client._auth_checked = False
        client._recent_text = "Login:"
        client._async_send_bytes = fake_send_bytes
        client._wait_for_recent_text_contains = fake_wait_for_recent_text_contains
        client._wait_for_incoming_text = fake_wait_for_incoming_text
        client._query_for_match = fake_query_for_match

        await client.async_login_if_prompted()

        assert sent_payloads == [b"admin\r\n", b"secret\r\n"]

    asyncio.run(run())
def test_no_login_prompt_device_still_works_with_auth_gating() -> None:
    async def run() -> None:
        async def handler(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
            try:
                writer.write(b"\x1b[32mReady\x1b[0m\r")
                await writer.drain()
                while data := await reader.readuntil(b"\r"):
                    line = data.decode(errors="ignore").strip()
                    if line == "?RT":
                        writer.write(b"~RT87654321\r")
                        await writer.drain()
            except asyncio.IncompleteReadError:
                pass
            finally:
                writer.close()
                await writer.wait_closed()

        server = await asyncio.start_server(handler, "127.0.0.1", 0)
        port = server.sockets[0].getsockname()[1]

        client = Asp882aClient("127.0.0.1", port, timeout=1, username="admin", password="secret")
        await client.async_connect()
        state = await client.async_query_rt()

        assert state.route == [8, 7, 6, 5, 4, 3, 2, 1]

        await client.async_close()
        server.close()
        await server.wait_closed()

    asyncio.run(run())


def test_login_prompt_arrives_late_and_still_triggers_auth() -> None:
    async def run() -> None:
        route = [2, 2, 2, 2, 2, 2, 2, 2]

        async def handler(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
            authed = False
            waiting_password = False
            try:
                writer.write(b"Welcome\r")
                await writer.drain()
                await asyncio.sleep(0.35)
                writer.write(b"Login:\r")
                await writer.drain()

                while data := await reader.readuntil(b"\r"):
                    line = data.decode(errors="ignore").strip()
                    if not authed:
                        if not waiting_password and line == "admin":
                            waiting_password = True
                            writer.write(b"Password:\r")
                        elif waiting_password and line == "secret":
                            authed = True
                        else:
                            waiting_password = False
                            writer.write(b"Login:\r")
                        await writer.drain()
                        continue

                    if line == "?RT":
                        writer.write(("~RT" + "".join(str(v) for v in route) + "\r").encode())
                        await writer.drain()
            except asyncio.IncompleteReadError:
                pass
            finally:
                writer.close()
                await writer.wait_closed()

        server = await asyncio.start_server(handler, "127.0.0.1", 0)
        port = server.sockets[0].getsockname()[1]

        client = Asp882aClient("127.0.0.1", port, timeout=1, username="admin", password="secret")
        await client.async_connect()
        state = await client.async_query_rt()

        assert state.route == route

        await client.async_close()
        server.close()
        await server.wait_closed()

    asyncio.run(run())


def test_set_label_sanitizes_payload_and_accepts_prefix_ack() -> None:
    async def run() -> None:
        client = Asp882aClient("127.0.0.1", 23, timeout=1)
        sent_queries: list[str] = []

        async def fake_query_for_match(
            _key: str,
            query: str,
            matcher,
            timeout: float | None = None,
        ) -> str:
            sent_queries.append(query)
            assert matcher("~LIN1-Very Long Label")
            return "~LIN1-Very Long Label"

        client._query_for_match = fake_query_for_match

        await client.async_set_input_label(1, "  Very\r\n Long    Label    Name ")

        assert sent_queries == ["!LIN1-Very Long Label "]
        assert client.state.input_labels[0] == "Very Long Label"

    asyncio.run(run())


def test_parse_bool_flags_pads_or_truncates_compact_payload_with_known_length() -> None:
    client = Asp882aClient("127.0.0.1", 23, timeout=1)

    assert client._parse_bool_flags("1110000", expected_len=8) == [
        True,
        True,
        True,
        False,
        False,
        False,
        False,
        False,
    ]
    assert client._parse_bool_flags("1110000000", expected_len=8) == [
        True,
        True,
        True,
        False,
        False,
        False,
        False,
        False,
    ]


def test_login_prompt_sends_credentials_only_once_per_connection() -> None:
    async def run() -> None:
        route = [3, 3, 3, 3, 3, 3, 3, 3]
        username_count = 0
        password_count = 0

        async def handler(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
            nonlocal username_count, password_count
            authed = False
            waiting_password = False
            try:
                writer.write(b"Login:\r")
                await writer.drain()

                while data := await reader.readuntil(b"\r"):
                    line = data.decode(errors="ignore").strip()
                    if not authed:
                        if not waiting_password and line == "admin":
                            username_count += 1
                            waiting_password = True
                            writer.write(b"Password:\r")
                        elif waiting_password and line == "secret":
                            password_count += 1
                            authed = True
                        else:
                            waiting_password = False
                            writer.write(b"Login:\r")
                        await writer.drain()
                        continue

                    if line == "?RT":
                        writer.write(("~RT" + "".join(str(v) for v in route) + "\r").encode())
                        await writer.drain()
            except asyncio.IncompleteReadError:
                pass
            finally:
                writer.close()
                await writer.wait_closed()

        server = await asyncio.start_server(handler, "127.0.0.1", 0)
        port = server.sockets[0].getsockname()[1]

        client = Asp882aClient("127.0.0.1", port, timeout=1, username="admin", password="secret")
        await client.async_connect()

        first = await client.async_query_rt()
        second = await client.async_query_rt()

        assert first.route == route
        assert second.route == route
        assert username_count == 1
        assert password_count == 1

        await client.async_close()
        server.close()
        await server.wait_closed()

    asyncio.run(run())


def test_async_connect_clears_stale_prompt_and_buffer_state() -> None:
    async def run() -> None:
        async def handler(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
            writer.close()
            await writer.wait_closed()

        server = await asyncio.start_server(handler, "127.0.0.1", 0)
        port = server.sockets[0].getsockname()[1]

        client = Asp882aClient("127.0.0.1", port, timeout=1)
        client._recent_text = "Login:"
        client._incoming_text_event.set()
        client._read_buffer.extend(b"stale")

        await client.async_connect()

        assert client._recent_text == ""
        assert not client._incoming_text_event.is_set()
        assert client._read_buffer == bytearray()

        await client.async_close()
        server.close()
        await server.wait_closed()

    asyncio.run(run())


def test_async_close_suppresses_wait_closed_cancelled_error() -> None:
    async def run() -> None:
        client = Asp882aClient("127.0.0.1", 23, timeout=1)

        class _FakeWriter:
            def close(self) -> None:
                return None

            async def wait_closed(self) -> None:
                raise asyncio.CancelledError

            def is_closing(self) -> bool:
                return False

        client._writer = _FakeWriter()

        await client.async_close()

        assert client._writer is None
        assert client.state.connected is False

    asyncio.run(run())
