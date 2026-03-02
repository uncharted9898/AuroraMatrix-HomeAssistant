"""Async TCP client for Aurora Matrix (ASP-882A/ASP-442A)."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import datetime, timezone
import logging
import re
import socket

from .const import INPUT_MIN, OUTPUT_COUNT, PRESET_MIN

_LOGGER = logging.getLogger(__name__)

PushCallback = Callable[["Asp882aState"], Awaitable[None] | None]
PendingMatcher = Callable[[str], bool]


class Asp882aAuthError(ConnectionError):
    """Raised when telnet authentication fails."""


@dataclass(frozen=True, slots=True)
class Asp882aProfile:
    """Device capability profile."""

    output_count: int
    input_max: int
    preset_max: int
    model_name: str


PROFILE_442A = Asp882aProfile(output_count=4, input_max=4, preset_max=8, model_name="ASP-442A")
PROFILE_882A = Asp882aProfile(output_count=8, input_max=8, preset_max=16, model_name="ASP-882A")
PROFILES_BY_OUTPUTS = {
    PROFILE_442A.output_count: PROFILE_442A,
    PROFILE_882A.output_count: PROFILE_882A,
}

INPUT_ID_MIN = 1


def normalize_route_map_tokens(outputs: list[int | str], input_max: int) -> list[str]:
    """Normalize route-map outputs to protocol tokens."""
    tokens: list[str] = []
    for value in outputs:
        if isinstance(value, int):
            if not (INPUT_MIN <= value <= input_max or value == 9):
                raise ValueError(f"all output values must be in {INPUT_MIN}..{input_max} or 9")
            tokens.append(str(value))
            continue

        token = str(value).strip().upper()
        if token == "X":
            tokens.append(token)
            continue
        if len(token) == 1 and token.isdigit() and (INPUT_MIN <= int(token) <= input_max or int(token) == 9):
            tokens.append(token)
            continue

        raise ValueError(f"output values must be {INPUT_MIN}..{input_max}, 9, or X")

    return tokens


@dataclass(slots=True)
class Asp882aState:
    """In-memory snapshot of matrix state."""

    route: list[int]
    hpin: list[bool]
    hpout: list[bool]
    firmware: str | None
    ip_address: str | None
    keypad_lock: bool | None
    edid_auto: bool | None
    hdcp_in: list[bool] | None
    input_labels: list[str | None]
    output_labels: list[str | None]
    preset_labels: list[str | None]
    last_vccout: int | None
    last_edid_read: dict[str, int | str | list[str]] | None
    connected: bool
    last_rx: datetime | None

    @classmethod
    def initial(cls) -> "Asp882aState":
        return cls(
            route=[0] * OUTPUT_COUNT,
            hpin=[False] * OUTPUT_COUNT,
            hpout=[False] * OUTPUT_COUNT,
            firmware=None,
            ip_address=None,
            keypad_lock=None,
            edid_auto=None,
            hdcp_in=None,
            input_labels=[None] * OUTPUT_COUNT,
            output_labels=[None] * OUTPUT_COUNT,
            preset_labels=[None] * PROFILE_882A.preset_max,
            last_vccout=None,
            last_edid_read=None,
            connected=False,
            last_rx=None,
        )

    def copy(self) -> "Asp882aState":
        return Asp882aState(
            route=self.route.copy(),
            hpin=self.hpin.copy(),
            hpout=self.hpout.copy(),
            firmware=self.firmware,
            ip_address=self.ip_address,
            keypad_lock=self.keypad_lock,
            edid_auto=self.edid_auto,
            hdcp_in=self.hdcp_in.copy() if self.hdcp_in is not None else None,
            input_labels=self.input_labels.copy(),
            output_labels=self.output_labels.copy(),
            preset_labels=self.preset_labels.copy(),
            last_vccout=self.last_vccout,
            last_edid_read=self.last_edid_read.copy() if self.last_edid_read is not None else None,
            connected=self.connected,
            last_rx=self.last_rx,
        )


class Asp882aClient:
    """TCP/Telnet client with parser and request/response futures."""

    def __init__(
        self,
        host: str,
        port: int,
        timeout: float,
        keepalive: bool = False,
        username: str | None = None,
        password: str | None = None,
        on_push_update: PushCallback | None = None,
    ) -> None:
        self._host = host
        self._port = port
        self._timeout = timeout
        self._keepalive = keepalive
        self._username = username
        self._password = password
        self._on_push_update = on_push_update

        self._state = Asp882aState.initial()
        self._profile: Asp882aProfile | None = None
        self._reader: asyncio.StreamReader | None = None
        self._writer: asyncio.StreamWriter | None = None
        self._reader_task: asyncio.Task[None] | None = None

        self._read_buffer = bytearray()
        self._pending: dict[int, tuple[asyncio.Future[str], PendingMatcher]] = {}
        self._pending_seq = 0
        self._write_lock = asyncio.Lock()
        self._raw_query_lock = asyncio.Lock()
        self._auth_lock = asyncio.Lock()
        self._auth_checked = False
        self._auth_required: bool | None = None
        self._recent_text = ""
        self._incoming_text_event = asyncio.Event()

    _ANSI_CSI_RE = re.compile(r"\x1b\[[0-9;]*[A-Za-z]")
    _ANSI_OSC_RE = re.compile(r"\x1b\][^\x07]*\x07")

    @property
    def state(self) -> Asp882aState:
        """Return a copy of the current state."""
        return self._state.copy()

    @property
    def profile(self) -> Asp882aProfile:
        """Return detected profile or the default 8x8 profile."""
        return self._profile or PROFILE_882A

    async def async_connect(self) -> None:
        """Connect and start reader loop."""
        if self._writer and not self._writer.is_closing():
            return

        self._reader, self._writer = await asyncio.wait_for(
            asyncio.open_connection(self._host, self._port), self._timeout
        )
        self._recent_text = ""
        self._incoming_text_event.clear()
        self._read_buffer.clear()
        self._apply_socket_keepalive()
        self._state.connected = True
        self._auth_checked = False
        self._auth_required = None
        self._recent_text = ""
        self._reader_task = asyncio.create_task(self._reader_loop())

    async def async_close(self) -> None:
        """Close connection and stop tasks."""
        if self._reader_task:
            self._reader_task.cancel()
            try:
                await self._reader_task
            except asyncio.CancelledError:
                pass
            self._reader_task = None

        if self._writer:
            self._writer.close()
            try:
                await self._writer.wait_closed()
            except (asyncio.CancelledError, BrokenPipeError, ConnectionError, OSError):
                pass
            self._writer = None

        self._reader = None
        self._state.connected = False

        self._fail_pending(ConnectionError("Client closed"))

    async def async_send(self, line: str, *, skip_auth: bool = False) -> None:
        """Send one CR-terminated command."""
        if not skip_auth:
            await self.async_login_if_prompted()
        await self._async_send_raw(line)

    async def _async_send_raw(self, line: str) -> None:
        """Send one CRLF-terminated command without auth gating."""
        payload = f"{line}\r\n".encode()
        await self._async_send_bytes(payload)

    async def _async_send_bytes(self, payload: bytes) -> None:
        """Send raw bytes without auth gating."""
        async with self._write_lock:
            for attempt in range(2):
                if not self._writer or self._writer.is_closing():
                    await self.async_connect()

                assert self._writer is not None
                try:
                    self._writer.write(payload)
                    await self._writer.drain()
                    return
                except (BrokenPipeError, ConnectionError, OSError) as err:
                    await self._handle_disconnect(err)
                    if attempt == 1:
                        raise

    async def async_login_if_prompted(self) -> None:
        """Perform telnet login handshake when the device requests authentication."""
        async with self._auth_lock:
            if self._auth_checked and self._auth_required is False:
                return

            if not self._writer or self._writer.is_closing():
                await self.async_connect()

            if self._auth_required is None:
                deadline = asyncio.get_running_loop().time() + min(self._timeout, 1.0)
                while self._auth_required is None and asyncio.get_running_loop().time() < deadline:
                    recent_text = self._recent_text.upper()
                    if "LOGIN:" in recent_text or "PASSWORD:" in recent_text:
                        self._auth_required = True
                        self._auth_checked = False
                        break
                    if "~RT" in recent_text or "~VR" in recent_text:
                        self._auth_required = False
                        self._auth_checked = True
                        return
                    await self._wait_for_incoming_text(0.1)

                if self._auth_required is None:
                    await self._async_send_raw("")
                    await self._wait_for_incoming_text(0.2)
                    recent_text = self._recent_text.upper()
                    if "LOGIN:" in recent_text or "PASSWORD:" in recent_text:
                        self._auth_required = True
                        self._auth_checked = False
                    elif "~RT" in recent_text or "~VR" in recent_text:
                        self._auth_required = False
                        self._auth_checked = True
                        return

            if self._auth_required is not True:
                return

            username = self._username
            password = self._password
            if isinstance(password, str) and not password:
                password = None

            if username == "admin" and password is None:
                password = "123"

            if not username or password is None:
                raise Asp882aAuthError("Device requires telnet authentication credentials")

            self._recent_text = ""
            await self._async_send_bytes(f"{username}\r\n".encode())
            if not await self._wait_for_recent_text_contains("PASSWORD:", timeout=self._timeout):
                raise Asp882aAuthError("Device did not prompt for password")

            before_password = self._recent_text.upper()
            self._recent_text = ""
            await self._async_send_bytes(f"{password}\r\n".encode())
            await self._wait_for_incoming_text(0.2)
            auth_text = self._recent_text.upper()
            if "INCORRECT" in auth_text and "INCORRECT" not in before_password:
                raise Asp882aAuthError("Telnet authentication failed")

            try:
                await self._query_for_match(
                    "AUTH_RT",
                    "?RT",
                    lambda line: line.upper().startswith("~RT"),
                    timeout=self._timeout,
                    skip_auth=True,
                )
            except (TimeoutError, asyncio.TimeoutError) as err:
                raise Asp882aAuthError("Authenticated session did not return route data") from err

            self._auth_required = False
            self._auth_checked = True

    async def async_query_rt(self) -> Asp882aState:
        await self._query_for_with_retry(
            "RT", "?RT", lambda line: line.upper().startswith("~RT")
        )
        return self.state

    async def async_query_hpin(self) -> Asp882aState:
        await self._query_for_with_retry(
            "HPIN", "?HPIN", lambda line: line.upper().startswith("~HPIN")
        )
        return self.state

    async def async_query_hpout(self) -> Asp882aState:
        await self._query_for_with_retry(
            "HPOUT", "?HPOUT", lambda line: line.upper().startswith("~HPOUT")
        )
        return self.state

    async def async_query_vr(self) -> Asp882aState:
        await self._query_for_with_retry(
            "VR", "?VR", lambda line: line.upper().startswith("~VR")
        )
        return self.state

    async def async_query_keypad_lock(self, timeout: float | None = None) -> Asp882aState:
        await self._query_for_with_retry(
            "KL",
            "?KL",
            lambda line: line.upper().startswith("~KL"),
            timeout=timeout,
        )
        return self.state

    async def async_query_edid_auto(self, timeout: float | None = None) -> Asp882aState:
        await self._query_for_with_retry(
            "AEDID",
            "?AEDID",
            lambda line: line.upper().startswith("~AEDID"),
            timeout=timeout,
        )
        return self.state

    async def async_query_hdcp_in(self, timeout: float | None = None) -> Asp882aState:
        await self._query_for_with_retry(
            "HDCPIN",
            "?HDCPIN",
            lambda line: line.upper().startswith("~HDCPIN"),
            timeout=timeout,
        )
        return self.state

    async def async_refresh(self) -> Asp882aState:
        """Refresh route and signal state."""
        await self.async_query_rt()
        await self.async_query_hpin()
        await self.async_query_hpout()
        return self.state

    async def async_factory_default(self) -> Asp882aState:
        await self._query_for("FD", "!FD")
        return self.state

    async def async_set_ip(self, ip: str) -> Asp882aState:
        await self._query_for_match("IPA", f"!IPA-{ip}", lambda line: line.upper() == f"~IPA-{ip}".upper())
        return self.state

    async def async_vccout_toggle(self, output: int) -> Asp882aState:
        if not 1 <= output <= self.profile.output_count:
            raise ValueError(f"output must be 1..{self.profile.output_count}")
        await self._query_for_match(
            "VCCOUT",
            f"!VCCOUT{output}",
            lambda line: line.upper() == f"~VCCOUT{output}".upper(),
        )
        return self.state

    async def async_keypad_lock(self, enabled: bool) -> Asp882aState:
        expected = "1" if enabled else "0"
        await self._query_for_match(
            "KL",
            f"!KL{expected}",
            lambda line: line.upper() in {"~KL", f"~KL{expected}"},
        )
        self._state.keypad_lock = enabled
        await self._emit_update()
        return self.state

    async def async_set_hdcp_in(self, mask: list[bool]) -> Asp882aState:
        if len(mask) != self.profile.input_max:
            raise ValueError(f"mask must contain exactly {self.profile.input_max} values")

        body = " ".join("1" if item else "0" for item in mask)
        try:
            await self._query_for_match(
                "HDCPIN",
                f"!HDCPIN{body}",
                lambda line: line.upper().startswith("~HDCPIN"),
            )
        except (TimeoutError, asyncio.TimeoutError):
            _LOGGER.debug("No ~HDCPIN response received for !HDCPIN command")

        self._state.hdcp_in = mask.copy()
        await self._emit_update()
        try:
            await self.async_query_hdcp_in(timeout=2.0)
        except (TimeoutError, asyncio.TimeoutError):
            _LOGGER.debug("No ~HDCPIN readback received after !HDCPIN command")
        return self.state

    async def async_set_edid_auto(self, enabled: bool) -> Asp882aState:
        expected = "1" if enabled else "0"
        await self._query_for_match(
            "AEDID",
            f"!AEDID{expected}",
            lambda line: line.upper() in {f"~AEDID{expected}", "~AEDID"},
        )
        return self.state

    async def async_set_input_label(self, input_: int, name: str) -> Asp882aState:
        if not INPUT_ID_MIN <= input_ <= self.profile.input_max:
            raise ValueError(f"input must be {INPUT_ID_MIN}..{self.profile.input_max}")
        sanitized = self._sanitize_label_for_device(name)
        await self._query_for_match(
            f"LIN{input_}",
            f"!LIN{input_}-{sanitized}",
            lambda line: line.upper().startswith(f"~LIN{input_}-".upper()),
        )
        self._state.input_labels[input_ - 1] = self._normalize_optional_label(sanitized)
        await self._emit_update()
        return self.state

    async def async_query_input_label(self, input_: int) -> str:
        if not INPUT_ID_MIN <= input_ <= self.profile.input_max:
            raise ValueError(f"input must be {INPUT_ID_MIN}..{self.profile.input_max}")
        async with self._raw_query_lock:
            line = await self._query_for_match(
                f"Q_LIN{input_}",
                f"?LIN{input_}",
                lambda line: (
                    (
                        not line.startswith("~")
                        and not line.startswith("?")
                        and not line.startswith("!")
                    )
                    or line.upper().startswith(f"~LIN{input_}-")
                ),
            )
            return self._extract_label_query_response(line, f"~LIN{input_}-")

    async def async_set_output_label(self, output: int, name: str) -> Asp882aState:
        if not 1 <= output <= self.profile.output_count:
            raise ValueError(f"output must be 1..{self.profile.output_count}")
        sanitized = self._sanitize_label_for_device(name)
        await self._query_for_match(
            f"LOUT{output}",
            f"!LOUT{output}-{sanitized}",
            lambda line: line.upper().startswith(f"~LOUT{output}-".upper()),
        )
        self._state.output_labels[output - 1] = self._normalize_optional_label(sanitized)
        await self._emit_update()
        return self.state

    async def async_query_output_label(self, output: int) -> str:
        if not 1 <= output <= self.profile.output_count:
            raise ValueError(f"output must be 1..{self.profile.output_count}")
        async with self._raw_query_lock:
            line = await self._query_for_match(
                f"Q_LOUT{output}",
                f"?LOUT{output}",
                lambda line: (
                    (
                        not line.startswith("~")
                        and not line.startswith("?")
                        and not line.startswith("!")
                    )
                    or line.upper().startswith(f"~LOUT{output}-")
                ),
            )
            return self._extract_label_query_response(line, f"~LOUT{output}-")

    async def async_set_preset_label(self, preset: int, name: str) -> Asp882aState:
        if not PRESET_MIN <= preset <= self.profile.preset_max:
            raise ValueError(f"preset must be {PRESET_MIN}..{self.profile.preset_max}")
        sanitized = self._sanitize_label_for_device(name)
        await self._query_for_match(
            f"LPR{preset}",
            f"!LPR{preset}-{sanitized}",
            lambda line: line.upper().startswith(f"~LPR{preset}-".upper()),
        )
        self._state.preset_labels[preset - 1] = self._normalize_optional_label(sanitized)
        await self._emit_update()
        return self.state

    async def async_query_preset_label(self, preset: int) -> str:
        if not PRESET_MIN <= preset <= self.profile.preset_max:
            raise ValueError(f"preset must be {PRESET_MIN}..{self.profile.preset_max}")
        async with self._raw_query_lock:
            line = await self._query_for_match(
                f"Q_LPR{preset}",
                f"?LPR{preset}",
                lambda line: (
                    (
                        not line.startswith("~")
                        and not line.startswith("?")
                        and not line.startswith("!")
                    )
                    or line.upper().startswith(f"~LPR{preset}-")
                ),
            )
            return self._extract_label_query_response(line, f"~LPR{preset}-")

    def cache_labels(
        self,
        input_labels: list[str | None],
        output_labels: list[str | None],
        preset_labels: list[str | None],
    ) -> None:
        """Persist label lists into client state using the active profile sizes."""

        self._state.input_labels = self._resize_optional_str_list(
            [self._normalize_optional_label(label) for label in input_labels],
            self.profile.input_max,
        )
        self._state.output_labels = self._resize_optional_str_list(
            [self._normalize_optional_label(label) for label in output_labels],
            self.profile.output_count,
        )
        self._state.preset_labels = self._resize_optional_str_list(
            [self._normalize_optional_label(label) for label in preset_labels],
            self.profile.preset_max,
        )

    async def async_edid_read(self, input_: int) -> dict[str, int | str | list[str]]:
        if not INPUT_ID_MIN <= input_ <= self.profile.input_max:
            raise ValueError(f"input must be {INPUT_ID_MIN}..{self.profile.input_max}")
        await self._query_for_match(
            f"EDID{input_}",
            f"?EDR{input_}",
            lambda line: line.upper().startswith(f"~EDID{input_}-"),
        )
        return self.state.last_edid_read or {"input": input_, "bytes": [], "raw": ""}

    async def async_edid_write(self, input_: int, bytes256: list[str]) -> Asp882aState:
        if not INPUT_ID_MIN <= input_ <= self.profile.input_max:
            raise ValueError(f"input must be {INPUT_ID_MIN}..{self.profile.input_max}")
        if len(bytes256) != 256:
            raise ValueError("bytes256 must contain exactly 256 hex byte strings")
        await self.async_send(f"!EDW{input_}-{' '.join(bytes256)}")
        return self.state

    async def async_edid_learn(self, mapping: str) -> Asp882aState:
        if len(mapping) != self.profile.input_max:
            raise ValueError(f"mapping must have exactly {self.profile.input_max} characters")
        allowed = {"0", "X", "F", *{str(idx) for idx in range(1, self.profile.output_count + 1)}}
        if any(char.upper() not in allowed for char in mapping):
            raise ValueError("mapping may only contain 0, X, F, or output digits")
        await self._query_for("EDL", f"!EDL{mapping}")
        return self.state

    async def async_set_single_output(self, output: int, input_: int) -> Asp882aState:
        """Set one output while leaving all others unchanged with X."""
        if not 1 <= output <= self.profile.output_count:
            raise ValueError(f"output must be 1..{self.profile.output_count}")
        if input_ != 9 and not INPUT_MIN <= input_ <= self.profile.input_max:
            raise ValueError(f"input must be {INPUT_MIN}..{self.profile.input_max} or 9")

        mapping = ["X"] * self.profile.output_count
        mapping[output - 1] = str(input_)
        await self.async_send(f"!RT{''.join(mapping)}")
        return self.state

    async def async_set_route_map(self, outputs: list[int | str]) -> Asp882aState:
        """Set all outputs at once."""
        if len(outputs) != self.profile.output_count:
            raise ValueError(f"outputs must contain exactly {self.profile.output_count} values")
        tokens = normalize_route_map_tokens(outputs, self.profile.input_max)

        await self.async_send("!RT" + "".join(tokens))
        return self.state

    async def async_preset_recall(self, preset: int) -> Asp882aState:
        """Recall preset memory slot."""
        if not PRESET_MIN <= preset <= self.profile.preset_max:
            raise ValueError(f"preset must be {PRESET_MIN}..{self.profile.preset_max}")

        await self.async_send(f"!PR{preset}")
        return self.state

    async def async_preset_store(self, preset: int) -> Asp882aState:
        """Store active routing map to a preset memory slot."""
        if not PRESET_MIN <= preset <= self.profile.preset_max:
            raise ValueError(f"preset must be {PRESET_MIN}..{self.profile.preset_max}")

        await self.async_send(f"!PS{preset}")
        return self.state

    async def _query_for(self, key: str, query: str) -> None:
        await self._query_for_match(key, query, lambda line: line.upper().startswith(f"~{key}"))

    async def _query_for_with_retry(
        self,
        key: str,
        query: str,
        matcher: PendingMatcher,
        timeout: float | None = None,
        retries: int = 1,
    ) -> str:
        for attempt in range(retries + 1):
            try:
                return await self._query_for_match(key, query, matcher, timeout=timeout)
            except (TimeoutError, asyncio.TimeoutError):
                if attempt >= retries:
                    raise
                _LOGGER.debug(
                    "Timeout waiting for %s response to %s (attempt %s/%s); retrying",
                    key,
                    query,
                    attempt + 1,
                    retries + 1,
                )

        raise TimeoutError(f"No response for {query}")

    async def _query_for_match(
        self,
        key: str,
        query: str,
        matcher: PendingMatcher,
        timeout: float | None = None,
        skip_auth: bool = False,
    ) -> str:
        loop = asyncio.get_running_loop()
        future: asyncio.Future[str] = loop.create_future()
        self._pending_seq += 1
        pending_id = self._pending_seq
        self._pending[pending_id] = (future, matcher)
        try:
            try:
                await self.async_send(query, skip_auth=skip_auth)
            except TypeError:
                await self.async_send(query)
            return await asyncio.wait_for(future, timeout=timeout or self._timeout)
        finally:
            self._pending.pop(pending_id, None)

    async def _reader_loop(self) -> None:
        """Read stream and parse CR-delimited responses."""
        assert self._reader is not None

        try:
            while True:
                chunk = await self._reader.read(1024)
                if not chunk:
                    await self._handle_disconnect(ConnectionError("Connection closed by remote"))
                    break

                cleaned = self._strip_telnet_iac(chunk)
                if not cleaned:
                    continue

                self._capture_recent_text(cleaned)

                self._read_buffer.extend(cleaned)
                await self._drain_lines()
        except asyncio.CancelledError:
            raise
        except Exception as err:  # noqa: BLE001
            _LOGGER.exception("Reader loop failed")
            await self._handle_disconnect(err)
        finally:
            self._state.connected = False
            await self._emit_update()


    def _apply_socket_keepalive(self) -> None:
        """Apply keepalive to the active socket when enabled."""
        if not self._keepalive or self._writer is None:
            return

        sock = self._writer.get_extra_info("socket")
        if sock is None:
            return

        try:
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_KEEPALIVE, 1)
        except OSError:
            _LOGGER.debug("Unable to configure TCP keepalive", exc_info=True)

    async def _handle_disconnect(self, err: Exception) -> None:
        """Handle disconnect and fail all pending queries immediately."""
        self._state.connected = False
        self._fail_pending(ConnectionError(f"Disconnected: {err}"))

        if self._writer and not self._writer.is_closing():
            self._writer.close()
            try:
                await self._writer.wait_closed()
            except (asyncio.CancelledError, BrokenPipeError, ConnectionError, OSError):
                pass

        self._reader = None
        self._writer = None

    def _fail_pending(self, err: Exception) -> None:
        """Fail and clear all pending query futures."""
        for future, _matcher in self._pending.values():
            if not future.done():
                future.set_exception(err)
        self._pending.clear()

    async def _drain_lines(self) -> None:
        while True:
            try:
                idx = self._read_buffer.index(0x0D)
            except ValueError:
                return

            raw = bytes(self._read_buffer[:idx])
            del self._read_buffer[: idx + 1]

            line = self._strip_ansi(raw.decode(errors="ignore")).strip()
            if line:
                await self._handle_line(line)

    async def _handle_line(self, line: str) -> None:
        self._state.last_rx = datetime.now(tz=timezone.utc)

        self._resolve_pending(line)

        upper = line.upper()
        if not upper.startswith("~"):
            return

        if upper.startswith("~RT"):
            body = upper[3:].strip()
            values = self._parse_route(body)
            if values is None:
                return
            self._set_profile_from_route_len(len(values))
            self._state.route = values
            await self._emit_update()
            return

        if upper.startswith("~HPIN"):
            body = upper[5:].strip()
            values = self._parse_bool_flags(
                body, expected_len=self._profile.input_max if self._profile else None
            )
            if values is None:
                return
            if self._profile is None:
                self._set_profile_from_route_len(len(values))
            self._state.hpin = values
            await self._emit_update()
            return

        if upper.startswith("~HPOUT"):
            body = upper[6:].strip()
            values = self._parse_bool_flags(
                body, expected_len=self._profile.output_count if self._profile else None
            )
            if values is None:
                return
            if self._profile is None:
                self._set_profile_from_route_len(len(values))
            self._state.hpout = values
            await self._emit_update()
            return

        if upper.startswith("~VR"):
            self._state.firmware = line[3:].strip()
            await self._emit_update()
            return

        if upper == "~FD":
            await self._emit_update()
            return

        if upper.startswith("~IPA-"):
            self._state.ip_address = line[5:].strip()
            await self._emit_update()
            return

        if upper.startswith("~VCCOUT"):
            output = upper[7:].strip()
            if output.isdigit():
                self._state.last_vccout = int(output)
                await self._emit_update()
            return

        if upper.startswith("~KL"):
            value = upper[3:].strip()
            if value in {"0", "1"}:
                self._state.keypad_lock = value == "1"
            await self._emit_update()
            return

        if upper.startswith("~AEDID"):
            value = upper[6:].strip()
            if value in {"0", "1"}:
                self._state.edid_auto = value == "1"
            await self._emit_update()
            return

        if upper.startswith("~HDCPIN"):
            body = upper[7:].strip()
            values = self._parse_bool_flags(
                body, expected_len=self._profile.input_max if self._profile else None
            )
            if values is None:
                return
            self._set_profile_from_route_len(len(values))
            self._state.hdcp_in = values
            await self._emit_update()
            return

        if upper.startswith("~LIN"):
            parsed = self._parse_labeled_line(line, "LIN")
            if parsed is None:
                return
            idx, name = parsed
            if 0 <= idx - 1 < len(self._state.input_labels):
                self._state.input_labels[idx - 1] = name
                await self._emit_update()
            return

        if upper.startswith("~LOUT"):
            parsed = self._parse_labeled_line(line, "LOUT")
            if parsed is None:
                return
            idx, name = parsed
            if 0 <= idx - 1 < len(self._state.output_labels):
                self._state.output_labels[idx - 1] = name
                await self._emit_update()
            return

        if upper.startswith("~LPR"):
            parsed = self._parse_labeled_line(line, "LPR")
            if parsed is None:
                return
            idx, name = parsed
            if 0 <= idx - 1 < len(self._state.preset_labels):
                self._state.preset_labels[idx - 1] = name
                await self._emit_update()
            return

        if upper.startswith("~EDID"):
            parsed = self._parse_edid_line(line)
            if parsed is None:
                return
            self._state.last_edid_read = parsed
            await self._emit_update()
            return

        if upper.startswith("~EDL"):
            await self._emit_update()

    async def _emit_update(self) -> None:
        if self._on_push_update is None:
            return
        maybe = self._on_push_update(self.state)
        if asyncio.iscoroutine(maybe):
            await maybe

    @staticmethod
    def _strip_telnet_iac(data: bytes) -> bytes:
        """Strip basic telnet IAC negotiation sequences."""
        out = bytearray()
        i = 0
        while i < len(data):
            byte = data[i]
            if byte != 0xFF:
                out.append(byte)
                i += 1
                continue

            i += 1
            if i >= len(data):
                break

            cmd = data[i]
            i += 1

            if cmd in (0xFB, 0xFC, 0xFD, 0xFE):  # WILL/WONT/DO/DONT + option
                i += 1
                continue

            if cmd == 0xFA:  # SB ... IAC SE
                while i < len(data) - 1:
                    if data[i] == 0xFF and data[i + 1] == 0xF0:
                        i += 2
                        break
                    i += 1
                continue

            if cmd == 0xFF:  # escaped IAC
                out.append(0xFF)
                continue

        return bytes(out)

    @classmethod
    def _strip_ansi(cls, text: str) -> str:
        text = cls._ANSI_CSI_RE.sub("", text)
        return cls._ANSI_OSC_RE.sub("", text)

    def _capture_recent_text(self, chunk: bytes) -> None:
        text = self._strip_ansi(chunk.decode(errors="ignore"))
        if not text:
            return
        self._recent_text = (self._recent_text + text)[-4096:]
        chunk_upper = text.upper()
        if "LOGIN:" in chunk_upper or "PASSWORD:" in chunk_upper:
            self._auth_required = True
            self._auth_checked = False
        self._incoming_text_event.set()

    async def _wait_for_incoming_text(self, timeout: float) -> None:
        self._incoming_text_event.clear()
        try:
            await asyncio.wait_for(self._incoming_text_event.wait(), timeout)
        except (TimeoutError, asyncio.TimeoutError):
            return

    async def _wait_for_recent_text_contains(self, needle: str, timeout: float) -> bool:
        deadline = asyncio.get_running_loop().time() + timeout
        needle_upper = needle.upper()
        while asyncio.get_running_loop().time() < deadline:
            if needle_upper in self._recent_text.upper():
                return True
            await self._wait_for_incoming_text(0.1)
        return needle_upper in self._recent_text.upper()

    def _resolve_pending(self, line: str) -> None:
        is_raw_line = not line.startswith("~")
        for future, matcher in self._pending.values():
            if future.done():
                continue
            if matcher(line):
                future.set_result(line)
                if is_raw_line:
                    break

    def _parse_route(self, body: str) -> list[int] | None:
        body = body.replace(" ", "")
        if self._profile is None:
            if len(body) not in PROFILES_BY_OUTPUTS:
                return None
            expected_len = len(body)
        else:
            expected_len = self._profile.output_count

        if len(body) != expected_len:
            return None

        values: list[int] = []
        for char in body[:expected_len]:
            if not char.isdigit():
                return None
            values.append(int(char))
        return values

    def _parse_bool_flags(self, body: str, expected_len: int | None = None) -> list[bool] | None:
        body = re.sub(r"[^01\s]", "", body)
        expected = expected_len
        tokens = body.split()
        if expected and len(tokens) == expected:
            raw = tokens
        elif expected is None and len(tokens) in PROFILES_BY_OUTPUTS:
            raw = tokens
        else:
            compact = body.replace(" ", "")
            if expected:
                if len(compact) < expected:
                    compact = compact.ljust(expected, "0")
                elif len(compact) > expected:
                    compact = compact[:expected]
                if not compact:
                    return None
            if expected is None and len(compact) not in PROFILES_BY_OUTPUTS:
                return None
            raw = list(compact)

        values: list[bool] = []
        for token in raw:
            if token not in {"0", "1"}:
                return None
            values.append(token == "1")
        return values

    def _set_profile_from_route_len(self, output_count: int) -> None:
        profile = self._profile or PROFILES_BY_OUTPUTS.get(output_count)
        if profile is None:
            return

        self._profile = profile
        self._state.route = self._resize_int_list(self._state.route, profile.output_count, 0)
        self._state.hpin = self._resize_bool_list(self._state.hpin, profile.input_max)
        self._state.hpout = self._resize_bool_list(self._state.hpout, profile.output_count)
        self._state.hdcp_in = (
            self._resize_bool_list(self._state.hdcp_in, profile.input_max)
            if self._state.hdcp_in is not None
            else None
        )
        self._state.input_labels = self._resize_optional_str_list(
            self._state.input_labels, profile.input_max
        )
        self._state.output_labels = self._resize_optional_str_list(
            self._state.output_labels, profile.output_count
        )
        self._state.preset_labels = self._resize_optional_str_list(
            self._state.preset_labels, profile.preset_max
        )

    @staticmethod
    def _resize_bool_list(values: list[bool], size: int) -> list[bool]:
        return (values + ([False] * size))[:size]

    @staticmethod
    def _resize_int_list(values: list[int], size: int, default: int) -> list[int]:
        return (values + ([default] * size))[:size]

    @staticmethod
    def _resize_optional_str_list(values: list[str | None], size: int) -> list[str | None]:
        return (values + ([None] * size))[:size]

    @staticmethod
    def _normalize_optional_label(label: str | None) -> str | None:
        if label is None:
            return None
        normalized = label.strip()
        return normalized or None

    @staticmethod
    def _sanitize_label_for_device(name: str) -> str:
        cleaned = re.sub(r"[\r\n]", " ", name)
        cleaned = " ".join(cleaned.split())
        return cleaned[:16]

    @staticmethod
    def _parse_labeled_line(line: str, prefix: str) -> tuple[int, str | None] | None:
        body = line[len(prefix) + 1 :]
        idx_raw, sep, name = body.partition("-")
        if sep != "-" or not idx_raw.isdigit():
            return None
        return int(idx_raw), name or None

    @staticmethod
    def _extract_label_query_response(line: str, prefixed_header: str) -> str:
        if line.upper().startswith(prefixed_header.upper()):
            return line.split("-", 1)[1]
        return line

    @staticmethod
    def _parse_edid_line(line: str) -> dict[str, int | str | list[str]] | None:
        body = line[5:]
        idx_raw, sep, payload = body.partition("-")
        if sep != "-" or not idx_raw.isdigit():
            return None

        tokens = [token.upper() for token in payload.split() if token]
        valid_tokens = [token for token in tokens if len(token) == 2 and all(ch in "0123456789ABCDEF" for ch in token)]
        return {"input": int(idx_raw), "bytes": valid_tokens, "raw": payload}
