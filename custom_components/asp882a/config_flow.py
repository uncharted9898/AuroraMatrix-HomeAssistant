"""Config flow for Aurora Matrix (ASP-882A/ASP-442A) integration."""

from __future__ import annotations

import asyncio
from typing import Any

import voluptuous as vol

from homeassistant import config_entries
from homeassistant.const import CONF_HOST, CONF_PORT, CONF_TIMEOUT
from homeassistant.core import callback

from .client import Asp882aAuthError, Asp882aClient
from .const import (
    CONF_KEEPALIVE,
    CONF_PASSWORD,
    CONF_POLL_INTERVAL,
    CONF_SHOW_ROUTE_LABELS,
    CONF_TRANSPORT,
    CONF_USERNAME,
    DEFAULT_KEEPALIVE,
    DEFAULT_HTTP_PORT,
    DEFAULT_POLL_INTERVAL,
    DEFAULT_PORT,
    DEFAULT_SHOW_ROUTE_LABELS,
    DEFAULT_TIMEOUT,
    DEFAULT_TRANSPORT,
    DOMAIN,
    TRANSPORT_AUTO,
    TRANSPORT_HTTP_CGI,
    TRANSPORT_OPTIONS,
    TRANSPORT_TELNET,
)
from .http_cgi_client import Asp882aHttpCgiClient

DEFAULT_USERNAME = "admin"


class Asp882aConfigFlow(config_entries.ConfigFlow, domain=DOMAIN):
    """Handle an ASP-882A config flow."""

    VERSION = 1

    async def _validate_telnet(self, host: str, port: int, timeout: float, username: str, password: Any) -> Asp882aClient:
        client = Asp882aClient(
            host=host,
            port=port,
            timeout=timeout,
            username=username,
            password=password,
        )
        await client.async_connect()

        # Firmware query is best-effort and should not gate model detection.
        try:
            await client.async_query_vr()
        except (TimeoutError, asyncio.TimeoutError):
            pass

        # Always probe route map to identify 4x4 vs 8x8 profile.
        try:
            await client.async_query_rt()
        except (TimeoutError, asyncio.TimeoutError):
            # Fallback probes for older/non-standard responses.
            try:
                await client.async_query_hpin()
            except (TimeoutError, asyncio.TimeoutError):
                try:
                    await client.async_query_hpout()
                except (TimeoutError, asyncio.TimeoutError):
                    # Keep default profile if all model probes time out.
                    pass

        return client

    async def _validate_http(self, host: str, timeout: float) -> bool:
        http_client = Asp882aHttpCgiClient(host=host, port=DEFAULT_HTTP_PORT, timeout=timeout, hass=self.hass)
        payload = await http_client._post("2")
        return isinstance(payload, dict)

    async def async_step_user(self, user_input: dict[str, Any] | None = None):
        errors: dict[str, str] = {}

        if user_input is not None:
            host = user_input[CONF_HOST]
            port = user_input[CONF_PORT]
            timeout = float(user_input[CONF_TIMEOUT])
            username = str(user_input.get(CONF_USERNAME, DEFAULT_USERNAME)).strip() or DEFAULT_USERNAME
            password = user_input.get(CONF_PASSWORD)
            transport = user_input.get(CONF_TRANSPORT, DEFAULT_TRANSPORT)

            unique_id = f"{host}:{port}"
            await self.async_set_unique_id(unique_id)
            self._abort_if_unique_id_configured()

            client: Asp882aClient | None = None
            try:
                http_valid = False
                if transport in {TRANSPORT_HTTP_CGI, TRANSPORT_AUTO}:
                    try:
                        http_valid = await self._validate_http(host, timeout)
                    except Exception:  # noqa: BLE001
                        if transport == TRANSPORT_HTTP_CGI:
                            raise

                    if transport == TRANSPORT_HTTP_CGI:
                        if not http_valid:
                            raise ConnectionError("HTTP CGI probe returned invalid payload")
                        return self.async_create_entry(
                            title=f"ASP-882A {host}",
                            data={
                                CONF_HOST: host,
                                CONF_PORT: port,
                                CONF_TIMEOUT: timeout,
                                CONF_POLL_INTERVAL: user_input[CONF_POLL_INTERVAL],
                                CONF_KEEPALIVE: user_input[CONF_KEEPALIVE],
                                CONF_USERNAME: username,
                                CONF_PASSWORD: password,
                                CONF_TRANSPORT: transport,
                            },
                        )

                if transport in {TRANSPORT_TELNET, TRANSPORT_AUTO}:
                    try:
                        client = await self._validate_telnet(host, port, timeout, username, password)
                    except Asp882aAuthError:
                        raise
                    except Exception:
                        if transport == TRANSPORT_AUTO and http_valid:
                            return self.async_create_entry(
                                title=f"ASP-882A {host}",
                                data={
                                    CONF_HOST: host,
                                    CONF_PORT: port,
                                    CONF_TIMEOUT: timeout,
                                    CONF_POLL_INTERVAL: user_input[CONF_POLL_INTERVAL],
                                    CONF_KEEPALIVE: user_input[CONF_KEEPALIVE],
                                    CONF_USERNAME: username,
                                    CONF_PASSWORD: password,
                                    CONF_TRANSPORT: TRANSPORT_HTTP_CGI,
                                },
                            )
                        raise
            except Asp882aAuthError:
                errors["base"] = "invalid_auth"
            except Exception:  # noqa: BLE001
                errors["base"] = "cannot_connect"
            else:
                title = f"{client.profile.model_name if client else 'ASP-882A'} {host}"
                entry_data = {
                    CONF_HOST: host,
                    CONF_PORT: port,
                    CONF_TIMEOUT: timeout,
                    CONF_POLL_INTERVAL: user_input[CONF_POLL_INTERVAL],
                    CONF_KEEPALIVE: user_input[CONF_KEEPALIVE],
                    CONF_USERNAME: username,
                    CONF_PASSWORD: password,
                    CONF_TRANSPORT: transport,
                }
                return self.async_create_entry(title=title, data=entry_data)
            finally:
                if client is not None:
                    await client.async_close()

        return self.async_show_form(
            step_id="user",
            data_schema=vol.Schema(
                {
                    vol.Required(CONF_HOST): str,
                    vol.Optional(CONF_PORT, default=DEFAULT_PORT): int,
                    vol.Optional(CONF_TIMEOUT, default=DEFAULT_TIMEOUT): vol.Coerce(float),
                    vol.Optional(CONF_POLL_INTERVAL, default=DEFAULT_POLL_INTERVAL): vol.Coerce(int),
                    vol.Optional(CONF_KEEPALIVE, default=DEFAULT_KEEPALIVE): bool,
                    vol.Optional(CONF_TRANSPORT, default=DEFAULT_TRANSPORT): vol.In(TRANSPORT_OPTIONS),
                    vol.Optional(CONF_USERNAME, default=DEFAULT_USERNAME): str,
                    vol.Optional(CONF_PASSWORD): str,
                }
            ),
            errors=errors,
        )

    @staticmethod
    @callback
    def async_get_options_flow(config_entry):
        return Asp882aOptionsFlow()


class Asp882aOptionsFlow(config_entries.OptionsFlow):
    """Handle options for ASP-882A."""

    async def async_step_init(self, user_input: dict[str, Any] | None = None):
        if user_input is not None:
            return self.async_create_entry(title="", data=user_input)

        existing_password = self.config_entry.options.get(
            CONF_PASSWORD,
            self.config_entry.data.get(CONF_PASSWORD),
        )
        password_default = existing_password if existing_password is not None else ""

        return self.async_show_form(
            step_id="init",
            data_schema=vol.Schema(
                {
                    vol.Optional(
                        CONF_TIMEOUT,
                        default=self.config_entry.options.get(
                            CONF_TIMEOUT,
                            self.config_entry.data.get(CONF_TIMEOUT, DEFAULT_TIMEOUT),
                        ),
                    ): vol.Coerce(float),
                    vol.Optional(
                        CONF_POLL_INTERVAL,
                        default=self.config_entry.options.get(
                            CONF_POLL_INTERVAL,
                            self.config_entry.data.get(CONF_POLL_INTERVAL, DEFAULT_POLL_INTERVAL),
                        ),
                    ): vol.Coerce(int),
                    vol.Optional(
                        CONF_KEEPALIVE,
                        default=self.config_entry.options.get(
                            CONF_KEEPALIVE,
                            self.config_entry.data.get(CONF_KEEPALIVE, DEFAULT_KEEPALIVE),
                        ),
                    ): bool,
                    vol.Optional(
                        CONF_SHOW_ROUTE_LABELS,
                        default=self.config_entry.options.get(
                            CONF_SHOW_ROUTE_LABELS,
                            DEFAULT_SHOW_ROUTE_LABELS,
                        ),
                    ): bool,
                    vol.Optional(
                        CONF_TRANSPORT,
                        default=self.config_entry.options.get(
                            CONF_TRANSPORT,
                            self.config_entry.data.get(CONF_TRANSPORT, DEFAULT_TRANSPORT),
                        ),
                    ): vol.In(TRANSPORT_OPTIONS),
                    vol.Optional(
                        CONF_USERNAME,
                        default=self.config_entry.options.get(
                            CONF_USERNAME,
                            self.config_entry.data.get(CONF_USERNAME, DEFAULT_USERNAME),
                        ),
                    ): str,
                    vol.Optional(
                        CONF_PASSWORD,
                        default=password_default,
                    ): str,
                }
            ),
        )
