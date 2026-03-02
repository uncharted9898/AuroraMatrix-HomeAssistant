"""Aurora Matrix (ASP-882A/ASP-442A) integration."""

from __future__ import annotations

import logging
import re

import voluptuous as vol

from homeassistant.config_entries import ConfigEntry
from homeassistant.exceptions import ConfigEntryNotReady
from homeassistant.const import CONF_HOST, CONF_PORT
from homeassistant.core import HomeAssistant, ServiceCall
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.typing import ConfigType

from .client import normalize_route_map_tokens
from .const import (
    ATTR_BYTES,
    ATTR_CONFIRM,
    ATTR_ENABLED,
    ATTR_HEX_STRING,
    ATTR_INPUT,
    ATTR_INPUTS,
    ATTR_IP,
    ATTR_LABEL,
    ATTR_MAP,
    ATTR_OUTPUT,
    ATTR_OUTPUTS,
    ATTR_PRESET,
    DOMAIN,
    INPUT_MAX,
    INPUT_MIN,
    PLATFORMS,
    PRESET_MIN,
    SERVICE_EDID_AUTO,
    SERVICE_EDID_LEARN,
    SERVICE_EDID_READ,
    SERVICE_EDID_WRITE,
    SERVICE_FACTORY_DEFAULT,
    SERVICE_KEYPAD_LOCK,
    SERVICE_PRESET_RECALL,
    SERVICE_PRESET_STORE,
    SERVICE_REFRESH,
    SERVICE_REFRESH_LABELS,
    SERVICE_SET_HDCP_IN,
    SERVICE_SET_INPUT_LABEL,
    SERVICE_SET_IP_ADDRESS,
    SERVICE_SET_OUTPUT_LABEL,
    SERVICE_SET_OUTPUT,
    SERVICE_SET_PRESET_LABEL,
    SERVICE_SET_ROUTE_MAP,
    SERVICE_VCCOUT_TOGGLE,
)
from .coordinator import Asp882aCoordinator
from .endpoint import format_entry_endpoint

COORDINATOR = "coordinator"
UNSUB_OPTIONS_UPDATE_LISTENER = "unsub_options_update_listener"
_LOGGER = logging.getLogger(__name__)

_HEX_BYTE_RE = re.compile(r"^[0-9A-Fa-f]{2}$")


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    """Set up domain-level services."""

    async def _resolve_coordinator(call: ServiceCall) -> Asp882aCoordinator:
        if call.data.get("entry_id"):
            entry = hass.config_entries.async_get_entry(call.data["entry_id"])
            if entry and entry.domain == DOMAIN:
                return hass.data[DOMAIN][entry.entry_id][COORDINATOR]

        entries = hass.config_entries.async_entries(DOMAIN)
        if len(entries) != 1:
            raise vol.Invalid("Provide entry_id when multiple asp882a entries exist")
        return hass.data[DOMAIN][entries[0].entry_id][COORDINATOR]

    async def handle_set_output(call: ServiceCall) -> None:
        coordinator = await _resolve_coordinator(call)
        output = call.data[ATTR_OUTPUT]
        input_ = call.data[ATTR_INPUT]

        if not 1 <= output <= coordinator.output_count:
            raise vol.Invalid(f"output must be 1..{coordinator.output_count} for {coordinator.model}")
        if input_ == 9:
            if not coordinator.supports_mute_token:
                raise vol.Invalid(f"input 9 (Mute) is not supported for {coordinator.model} on this transport")
        elif not INPUT_MIN <= input_ <= coordinator.input_max:
            raise vol.Invalid(f"input must be {INPUT_MIN}..{coordinator.input_max} for {coordinator.model}")

        await coordinator.async_set_single_output(output, input_)

    async def handle_set_route_map(call: ServiceCall) -> None:
        coordinator = await _resolve_coordinator(call)
        outputs = call.data[ATTR_OUTPUTS]

        if len(outputs) != coordinator.output_count:
            raise vol.Invalid(
                f"outputs length must be {coordinator.output_count} for {coordinator.model}"
            )
        if coordinator.using_http:
            tokens: list[int | str] = []
            for value in outputs:
                token = str(value).strip().upper()
                if token == "X":
                    tokens.append("X")
                    continue
                if token == "0":
                    raise vol.Invalid("Unroute not supported by HTTP API; use 9 (Mute)")
                if token == "9":
                    tokens.append(9)
                    continue
                if token.isdigit() and 1 <= int(token) <= coordinator.input_max:
                    tokens.append(int(token))
                    continue
                raise vol.Invalid(f"output values must be 1..{coordinator.input_max}, 9, or X for {coordinator.model}")
        else:
            try:
                tokens = normalize_route_map_tokens(outputs, coordinator.input_max)
            except ValueError as err:
                raise vol.Invalid(f"{err} for {coordinator.model}") from err

        await coordinator.async_set_route_map(tokens)

    async def handle_refresh(call: ServiceCall) -> None:
        coordinator = await _resolve_coordinator(call)
        await coordinator.async_request_refresh()

    async def handle_preset_recall(call: ServiceCall) -> None:
        coordinator = await _resolve_coordinator(call)
        preset = call.data[ATTR_PRESET]
        if not PRESET_MIN <= preset <= coordinator.preset_max:
            raise vol.Invalid(f"preset must be {PRESET_MIN}..{coordinator.preset_max} for {coordinator.model}")
        await coordinator.async_preset_recall(preset)

    async def handle_preset_store(call: ServiceCall) -> None:
        coordinator = await _resolve_coordinator(call)
        preset = call.data[ATTR_PRESET]
        if not PRESET_MIN <= preset <= coordinator.preset_max:
            raise vol.Invalid(f"preset must be {PRESET_MIN}..{coordinator.preset_max} for {coordinator.model}")
        await coordinator.async_preset_store(preset)

    async def handle_vccout_toggle(call: ServiceCall) -> None:
        coordinator = await _resolve_coordinator(call)
        output = call.data[ATTR_OUTPUT]
        if not 1 <= output <= coordinator.output_count:
            raise vol.Invalid(f"output must be 1..{coordinator.output_count} for {coordinator.model}")
        await coordinator.client.async_vccout_toggle(output)

    async def handle_factory_default(call: ServiceCall) -> None:
        coordinator = await _resolve_coordinator(call)
        if not call.data[ATTR_CONFIRM]:
            raise vol.Invalid("confirm must be true")
        if coordinator.using_http:
            await coordinator.http_client.async_factory_default()
            await coordinator.async_request_refresh()
            return
        await coordinator.client.async_factory_default()

    async def handle_set_ip_address(call: ServiceCall) -> None:
        coordinator = await _resolve_coordinator(call)
        if not call.data[ATTR_CONFIRM]:
            raise vol.Invalid("confirm must be true")
        await coordinator.client.async_set_ip(call.data[ATTR_IP])
        _LOGGER.warning(
            "asp882a set_ip_address succeeded for entry '%s'; update Home Assistant config entry host if needed",
            coordinator.config_entry.title,
        )

    async def handle_keypad_lock(call: ServiceCall) -> None:
        coordinator = await _resolve_coordinator(call)
        await coordinator.client.async_keypad_lock(call.data[ATTR_ENABLED])

    async def handle_set_hdcp_in(call: ServiceCall) -> None:
        coordinator = await _resolve_coordinator(call)
        inputs = [bool(value) for value in call.data[ATTR_INPUTS]]
        if len(inputs) != coordinator.input_max:
            raise vol.Invalid(f"inputs length must be {coordinator.input_max} for {coordinator.model}")
        await coordinator.client.async_set_hdcp_in(inputs)

    async def handle_set_input_label(call: ServiceCall) -> None:
        coordinator = await _resolve_coordinator(call)
        input_ = call.data[ATTR_INPUT]
        if not 1 <= input_ <= coordinator.input_max:
            raise vol.Invalid(f"input must be 1..{coordinator.input_max} for {coordinator.model}")
        await coordinator.async_set_input_label(input_, call.data[ATTR_LABEL])

    async def handle_set_output_label(call: ServiceCall) -> None:
        coordinator = await _resolve_coordinator(call)
        output = call.data[ATTR_OUTPUT]
        if not 1 <= output <= coordinator.output_count:
            raise vol.Invalid(f"output must be 1..{coordinator.output_count} for {coordinator.model}")
        await coordinator.async_set_output_label(output, call.data[ATTR_LABEL])

    async def handle_set_preset_label(call: ServiceCall) -> None:
        coordinator = await _resolve_coordinator(call)
        preset = call.data[ATTR_PRESET]
        if not PRESET_MIN <= preset <= coordinator.preset_max:
            raise vol.Invalid(f"preset must be {PRESET_MIN}..{coordinator.preset_max} for {coordinator.model}")
        await coordinator.async_set_preset_label(preset, call.data[ATTR_LABEL])

    async def handle_refresh_labels(call: ServiceCall) -> None:
        coordinator = await _resolve_coordinator(call)
        await coordinator.async_refresh_labels()

    async def handle_edid_read(call: ServiceCall) -> None:
        coordinator = await _resolve_coordinator(call)
        input_ = call.data[ATTR_INPUT]
        if not 1 <= input_ <= coordinator.input_max:
            raise vol.Invalid(f"input must be 1..{coordinator.input_max} for {coordinator.model}")
        if coordinator.using_http:
            await coordinator.http_client.async_edid_view()
            return
        await coordinator.client.async_edid_read(input_)

    def _normalize_edid_bytes(call: ServiceCall) -> list[str]:
        bytes_arg = call.data.get(ATTR_BYTES)
        hex_string_arg = call.data.get(ATTR_HEX_STRING)
        if bytes_arg is None and hex_string_arg is None:
            raise vol.Invalid("Provide either bytes or hex_string")
        if bytes_arg is not None and hex_string_arg is not None:
            raise vol.Invalid("Provide only one of bytes or hex_string")

        if bytes_arg is not None:
            bytes256 = [str(byte).strip().upper() for byte in bytes_arg]
        else:
            compact = "".join(str(hex_string_arg).split())
            if len(compact) % 2 != 0:
                raise vol.Invalid("hex_string must contain an even number of hex digits")
            bytes256 = [compact[idx : idx + 2].upper() for idx in range(0, len(compact), 2)]

        if len(bytes256) != 256:
            raise vol.Invalid("EDID payload must contain exactly 256 bytes")
        if any(_HEX_BYTE_RE.fullmatch(byte) is None for byte in bytes256):
            raise vol.Invalid("All EDID bytes must be 2-digit hex values")
        return bytes256

    async def handle_edid_write(call: ServiceCall) -> None:
        coordinator = await _resolve_coordinator(call)
        input_ = call.data[ATTR_INPUT]
        if not 1 <= input_ <= coordinator.input_max:
            raise vol.Invalid(f"input must be 1..{coordinator.input_max} for {coordinator.model}")
        bytes256 = _normalize_edid_bytes(call)
        if coordinator.using_http:
            raise vol.Invalid("EDID write is not supported by HTTP API")
        await coordinator.client.async_edid_write(input_, bytes256)

    async def handle_edid_learn(call: ServiceCall) -> None:
        coordinator = await _resolve_coordinator(call)
        mapping_items = [str(value).upper() for value in call.data[ATTR_MAP]]
        if len(mapping_items) != coordinator.input_max:
            raise vol.Invalid(f"map length must be {coordinator.input_max} for {coordinator.model}")
        allowed = {"0", "X", "F", *{str(idx) for idx in range(1, coordinator.output_count + 1)}}
        if any(len(value) != 1 or value not in allowed for value in mapping_items):
            raise vol.Invalid("map values may only contain single entries: 0, X, F, or output digits")
        if coordinator.using_http:
            for input_index, value in enumerate(mapping_items, start=1):
                if value == "F":
                    await coordinator.http_client.async_edid_learn_default(1, input_index)
                elif value.isdigit() and int(value) >= 1:
                    await coordinator.http_client.async_edid_learn_display(int(value), input_index)
            return
        await coordinator.client.async_edid_learn("".join(mapping_items))

    async def handle_edid_auto(call: ServiceCall) -> None:
        coordinator = await _resolve_coordinator(call)
        if coordinator.using_http:
            await coordinator.http_client.async_edid_set_auto(1 if call.data[ATTR_ENABLED] else 0)
            await coordinator.async_request_refresh()
            return
        await coordinator.client.async_set_edid_auto(call.data[ATTR_ENABLED])

    hass.services.async_register(
        DOMAIN,
        SERVICE_SET_OUTPUT,
        handle_set_output,
        schema=vol.Schema(
            {
                vol.Optional("entry_id"): cv.string,
                vol.Required(ATTR_OUTPUT): vol.All(vol.Coerce(int), vol.Range(min=1, max=8)),
                vol.Required(ATTR_INPUT): vol.All(vol.Coerce(int), vol.Range(min=INPUT_MIN, max=INPUT_MAX)),
            }
        ),
    )

    hass.services.async_register(
        DOMAIN,
        SERVICE_SET_ROUTE_MAP,
        handle_set_route_map,
        schema=vol.Schema(
            {
                vol.Optional("entry_id"): cv.string,
                vol.Required(ATTR_OUTPUTS): vol.All(
                    [vol.Any(vol.All(vol.Coerce(int), vol.Range(min=INPUT_MIN, max=INPUT_MAX)), cv.string)],
                    vol.Length(min=4, max=8),
                ),
            }
        ),
    )

    hass.services.async_register(
        DOMAIN,
        SERVICE_REFRESH,
        handle_refresh,
        schema=vol.Schema({vol.Optional("entry_id"): cv.string}),
    )

    hass.services.async_register(
        DOMAIN,
        SERVICE_PRESET_RECALL,
        handle_preset_recall,
        schema=vol.Schema(
            {
                vol.Optional("entry_id"): cv.string,
                vol.Required(ATTR_PRESET): vol.All(vol.Coerce(int), vol.Range(min=PRESET_MIN, max=16)),
            }
        ),
    )

    hass.services.async_register(
        DOMAIN,
        SERVICE_PRESET_STORE,
        handle_preset_store,
        schema=vol.Schema(
            {
                vol.Optional("entry_id"): cv.string,
                vol.Required(ATTR_PRESET): vol.All(vol.Coerce(int), vol.Range(min=PRESET_MIN, max=16)),
            }
        ),
    )

    hass.services.async_register(
        DOMAIN,
        SERVICE_VCCOUT_TOGGLE,
        handle_vccout_toggle,
        schema=vol.Schema(
            {
                vol.Optional("entry_id"): cv.string,
                vol.Required(ATTR_OUTPUT): vol.All(vol.Coerce(int), vol.Range(min=1, max=8)),
            }
        ),
    )

    hass.services.async_register(
        DOMAIN,
        SERVICE_FACTORY_DEFAULT,
        handle_factory_default,
        schema=vol.Schema(
            {
                vol.Optional("entry_id"): cv.string,
                vol.Required(ATTR_CONFIRM): cv.boolean,
            }
        ),
    )

    hass.services.async_register(
        DOMAIN,
        SERVICE_SET_IP_ADDRESS,
        handle_set_ip_address,
        schema=vol.Schema(
            {
                vol.Optional("entry_id"): cv.string,
                vol.Required(ATTR_IP): cv.string,
                vol.Required(ATTR_CONFIRM): cv.boolean,
            }
        ),
    )

    hass.services.async_register(
        DOMAIN,
        SERVICE_KEYPAD_LOCK,
        handle_keypad_lock,
        schema=vol.Schema(
            {
                vol.Optional("entry_id"): cv.string,
                vol.Required(ATTR_ENABLED): cv.boolean,
            }
        ),
    )

    hass.services.async_register(
        DOMAIN,
        SERVICE_SET_HDCP_IN,
        handle_set_hdcp_in,
        schema=vol.Schema(
            {
                vol.Optional("entry_id"): cv.string,
                vol.Required(ATTR_INPUTS): vol.All([cv.boolean], vol.Length(min=4, max=8)),
            }
        ),
    )

    hass.services.async_register(
        DOMAIN,
        SERVICE_SET_INPUT_LABEL,
        handle_set_input_label,
        schema=vol.Schema(
            {
                vol.Optional("entry_id"): cv.string,
                vol.Required(ATTR_INPUT): vol.All(vol.Coerce(int), vol.Range(min=1, max=INPUT_MAX)),
                vol.Required(ATTR_LABEL): cv.string,
            }
        ),
    )

    hass.services.async_register(
        DOMAIN,
        SERVICE_SET_OUTPUT_LABEL,
        handle_set_output_label,
        schema=vol.Schema(
            {
                vol.Optional("entry_id"): cv.string,
                vol.Required(ATTR_OUTPUT): vol.All(vol.Coerce(int), vol.Range(min=1, max=8)),
                vol.Required(ATTR_LABEL): cv.string,
            }
        ),
    )

    hass.services.async_register(
        DOMAIN,
        SERVICE_SET_PRESET_LABEL,
        handle_set_preset_label,
        schema=vol.Schema(
            {
                vol.Optional("entry_id"): cv.string,
                vol.Required(ATTR_PRESET): vol.All(vol.Coerce(int), vol.Range(min=PRESET_MIN, max=16)),
                vol.Required(ATTR_LABEL): cv.string,
            }
        ),
    )

    hass.services.async_register(
        DOMAIN,
        SERVICE_REFRESH_LABELS,
        handle_refresh_labels,
        schema=vol.Schema({vol.Optional("entry_id"): cv.string}),
    )

    hass.services.async_register(
        DOMAIN,
        SERVICE_EDID_READ,
        handle_edid_read,
        schema=vol.Schema(
            {
                vol.Optional("entry_id"): cv.string,
                vol.Required(ATTR_INPUT): vol.All(vol.Coerce(int), vol.Range(min=1, max=INPUT_MAX)),
            }
        ),
    )

    hass.services.async_register(
        DOMAIN,
        SERVICE_EDID_WRITE,
        handle_edid_write,
        schema=vol.Schema(
            {
                vol.Optional("entry_id"): cv.string,
                vol.Required(ATTR_INPUT): vol.All(vol.Coerce(int), vol.Range(min=1, max=INPUT_MAX)),
                vol.Optional(ATTR_BYTES): [cv.string],
                vol.Optional(ATTR_HEX_STRING): cv.string,
            }
        ),
    )

    hass.services.async_register(
        DOMAIN,
        SERVICE_EDID_LEARN,
        handle_edid_learn,
        schema=vol.Schema(
            {
                vol.Optional("entry_id"): cv.string,
                vol.Required(ATTR_MAP): vol.All([cv.string], vol.Length(min=4, max=8)),
            }
        ),
    )

    hass.services.async_register(
        DOMAIN,
        SERVICE_EDID_AUTO,
        handle_edid_auto,
        schema=vol.Schema(
            {
                vol.Optional("entry_id"): cv.string,
                vol.Required(ATTR_ENABLED): cv.boolean,
            }
        ),
    )

    return True


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Set up ASP-882A from a config entry."""
    coordinator = Asp882aCoordinator(hass, entry)
    endpoint = format_entry_endpoint(entry.data, entry.options)
    try:
        await coordinator.async_config_entry_first_refresh()
    except Exception as err:  # noqa: BLE001
        _LOGGER.exception("Failed to initialize ASP-882A at %s", endpoint)
        raise ConfigEntryNotReady(f"Failed to initialize ASP-882A at {endpoint}: {err}") from err

    unsub_options_update_listener = entry.add_update_listener(_async_options_updated)

    hass.data.setdefault(DOMAIN, {})[entry.entry_id] = {
        COORDINATOR: coordinator,
        UNSUB_OPTIONS_UPDATE_LISTENER: unsub_options_update_listener,
    }

    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Unload ASP-882A config entry."""
    unload_ok = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if unload_ok:
        entry_data = hass.data[DOMAIN][entry.entry_id]
        coordinator: Asp882aCoordinator = entry_data[COORDINATOR]
        await coordinator.async_shutdown()
        entry_data[UNSUB_OPTIONS_UPDATE_LISTENER]()
        hass.data[DOMAIN].pop(entry.entry_id)

    if not hass.data.get(DOMAIN):
        hass.services.async_remove(DOMAIN, SERVICE_SET_OUTPUT)
        hass.services.async_remove(DOMAIN, SERVICE_SET_ROUTE_MAP)
        hass.services.async_remove(DOMAIN, SERVICE_REFRESH)
        hass.services.async_remove(DOMAIN, SERVICE_PRESET_RECALL)
        hass.services.async_remove(DOMAIN, SERVICE_PRESET_STORE)
        hass.services.async_remove(DOMAIN, SERVICE_VCCOUT_TOGGLE)
        hass.services.async_remove(DOMAIN, SERVICE_FACTORY_DEFAULT)
        hass.services.async_remove(DOMAIN, SERVICE_SET_IP_ADDRESS)
        hass.services.async_remove(DOMAIN, SERVICE_KEYPAD_LOCK)
        hass.services.async_remove(DOMAIN, SERVICE_SET_HDCP_IN)
        hass.services.async_remove(DOMAIN, SERVICE_SET_INPUT_LABEL)
        hass.services.async_remove(DOMAIN, SERVICE_SET_OUTPUT_LABEL)
        hass.services.async_remove(DOMAIN, SERVICE_SET_PRESET_LABEL)
        hass.services.async_remove(DOMAIN, SERVICE_REFRESH_LABELS)
        hass.services.async_remove(DOMAIN, SERVICE_EDID_READ)
        hass.services.async_remove(DOMAIN, SERVICE_EDID_WRITE)
        hass.services.async_remove(DOMAIN, SERVICE_EDID_LEARN)
        hass.services.async_remove(DOMAIN, SERVICE_EDID_AUTO)

    return unload_ok


async def _async_options_updated(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Handle options update by reloading config entry."""
    await hass.config_entries.async_reload(entry.entry_id)
