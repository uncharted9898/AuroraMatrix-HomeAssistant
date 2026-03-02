"""Diagnostics support for Aurora Matrix (ASP-882A/ASP-442A)."""

from __future__ import annotations

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_HOST, CONF_PORT
from homeassistant.core import HomeAssistant
from homeassistant.helpers.redact import async_redact_data

from . import COORDINATOR
from .const import CONF_PASSWORD, DOMAIN

TO_REDACT = {CONF_HOST, CONF_PORT, CONF_PASSWORD}


async def async_get_config_entry_diagnostics(
    hass: HomeAssistant, config_entry: ConfigEntry
) -> dict:
    """Return diagnostics for a config entry."""
    coordinator = hass.data[DOMAIN][config_entry.entry_id][COORDINATOR]
    state = coordinator.data

    return {
        "entry": async_redact_data(dict(config_entry.data), TO_REDACT),
        "options": async_redact_data(dict(config_entry.options), TO_REDACT),
        "state": {
            "route": state.route,
            "hpin": state.hpin,
            "hpout": state.hpout,
            "firmware": state.firmware,
            "connected": state.connected,
            "last_rx": state.last_rx.isoformat() if state.last_rx else None,
        },
    }
