"""Helpers for endpoint formatting."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from homeassistant.const import CONF_HOST, CONF_PORT


def format_entry_endpoint(data: Mapping[str, Any], options: Mapping[str, Any]) -> str:
    """Build a readable host/port endpoint from entry data/options.

    Falls back to ``unknown-host`` when host is absent, and omits ``:port``
    when the port is unavailable.
    """
    host = str(data.get(CONF_HOST) or options.get(CONF_HOST) or "").strip() or "unknown-host"
    port = data.get(CONF_PORT, options.get(CONF_PORT))
    if port in (None, ""):
        return host
    return f"{host}:{port}"
