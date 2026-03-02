"""Constants for the Aurora Matrix (ASP-882A/ASP-442A) integration."""

from __future__ import annotations

DOMAIN = "asp882a"

CONF_POLL_INTERVAL = "poll_interval"
CONF_KEEPALIVE = "keepalive"
CONF_SHOW_ROUTE_LABELS = "show_route_labels"
CONF_USERNAME = "username"
CONF_PASSWORD = "password"
CONF_TRANSPORT = "transport"

DEFAULT_PORT = 23
DEFAULT_HTTP_PORT = 80
DEFAULT_TIMEOUT = 3.0
DEFAULT_POLL_INTERVAL = 10
DEFAULT_KEEPALIVE = False
DEFAULT_SHOW_ROUTE_LABELS = False
DEFAULT_TRANSPORT = "auto"

PLATFORMS = ["select", "binary_sensor", "sensor", "button", "switch", "text"]

TRANSPORT_TELNET = "telnet"
TRANSPORT_HTTP_CGI = "http_cgi"
TRANSPORT_AUTO = "auto"
TRANSPORT_OPTIONS = [TRANSPORT_AUTO, TRANSPORT_TELNET, TRANSPORT_HTTP_CGI]

SERVICE_SET_OUTPUT = "set_output"
SERVICE_SET_ROUTE_MAP = "set_route_map"
SERVICE_REFRESH = "refresh"
SERVICE_PRESET_RECALL = "preset_recall"
SERVICE_PRESET_STORE = "preset_store"
SERVICE_VCCOUT_TOGGLE = "vccout_toggle"
SERVICE_FACTORY_DEFAULT = "factory_default"
SERVICE_SET_IP_ADDRESS = "set_ip_address"
SERVICE_KEYPAD_LOCK = "keypad_lock"
SERVICE_SET_HDCP_IN = "set_hdcp_in"
SERVICE_SET_INPUT_LABEL = "set_input_label"
SERVICE_SET_OUTPUT_LABEL = "set_output_label"
SERVICE_SET_PRESET_LABEL = "set_preset_label"
SERVICE_REFRESH_LABELS = "refresh_labels"
SERVICE_EDID_READ = "edid_read"
SERVICE_EDID_WRITE = "edid_write"
SERVICE_EDID_LEARN = "edid_learn"
SERVICE_EDID_AUTO = "edid_auto"

ATTR_OUTPUT = "output"
ATTR_INPUT = "input"
ATTR_OUTPUTS = "outputs"
ATTR_PRESET = "preset"
ATTR_CONFIRM = "confirm"
ATTR_ENABLED = "enabled"
ATTR_IP = "ip"
ATTR_INPUTS = "inputs"
ATTR_LABEL = "label"
ATTR_BYTES = "bytes"
ATTR_HEX_STRING = "hex_string"
ATTR_MAP = "map"

OUTPUT_COUNT = 8
INPUT_MIN = 0
INPUT_MAX = 8
PRESET_MIN = 1
PRESET_MAX = 16
