# Aurora Matrix Home Assistant Integration (ASP-882A / ASP-442A)

Custom Home Assistant integration for controlling and monitoring **Aurora ASP-series HDMI matrix switchers**, including:

- **ASP-882A** (8x8)
- **ASP-442A** (4x4)

The integration auto-detects the matrix profile from device responses and adjusts entity counts/service validation accordingly.

## Installation (HACS)

1. Open **HACS** in Home Assistant.
2. Go to **Integrations** → overflow menu (⋮) → **Custom repositories**.
3. Add this repository URL and select **Integration** as the category.
4. Install **Aurora Matrix (ASP-882A/442A)**.
5. Restart Home Assistant.

### Troubleshooting installation

- If Home Assistant reports `is not a valid add-on repository`, the repo was added in the wrong place.
- This project is a **HACS custom integration repository**, not a **Supervisor Add-on repository**.
- Add it in **HACS → Integrations → Custom repositories** with category **Integration** (not in **Settings → Add-ons → Add-on Store → Repositories**).

## Configuration

1. Go to **Settings** → **Devices & Services** → **Add Integration**.
2. Search for **Aurora Matrix (ASP-882A/442A)**.
3. Fill in the config flow fields:
   - `host` (required): IP/hostname of the matrix.
   - `port` (default: `23`): the device uses Telnet on port 23.
   - `timeout` (default: `3.0` seconds).
   - `poll_interval` (default: `10` seconds).
   - `keepalive` (default: `false`).

### Notes

- **Port 23 note:** The protocol is Telnet-based, so port `23` is expected.
- **Poll interval = `0`:** disables periodic polling (push-only mode).
- **Model-aware validation:** The integration enforces 4x4 limits for ASP-442A and 8x8 limits for ASP-882A at runtime.

### Options

- `show_route_labels` (default: `false`)
  - Shows Output routing select options as `N: Label` using matrix input labels when known (for example, `3: AppleTV`).
  - Routing behavior is unchanged: selections still route by numeric input ID, and the UI string always starts with the numeric ID.
  - If labels are unavailable, options fall back to numeric-only entries.
  - Configure in **Settings → Devices & Services → Aurora Matrix → Options**.
  - Optional: run `asp882a.refresh_labels` to populate/refresh the label cache.

## Entities

Entity counts scale by detected model:

- **Route Select entities:** one per output (`Output 1` ... `Output N`).
- **Input signal Binary sensors:** one per input (`Input 1 Signal` ... `Input N Signal`).
- **Output device Binary sensors:** one per output (`Output 1 Device` ... `Output N Device`).
- **Preset Buttons:** recall + store per preset slot (up to 8 for ASP-442A, up to 16 for ASP-882A).
- **Diagnostic sensors/text entities:** firmware, labels, and related metadata.

## Services

All services are in the `asp882a` domain. If multiple integration entries exist, provide `entry_id`.

### Routing / refresh

- `asp882a.set_output`
- `asp882a.set_route_map`
- `asp882a.refresh`

`asp882a.set_route_map` accepts per-output route tokens using matrix protocol semantics:

- Numeric inputs (`1..N`) route that input to the output.
- `0` un-routes that output position.
- `"X"` ignores that output position (leaves the current route unchanged).

### Presets

- `asp882a.preset_recall`
- `asp882a.preset_store`
- `asp882a.set_preset_label`
- `asp882a.refresh_labels`

### Labels

- `asp882a.set_input_label`
- `asp882a.set_output_label`

### Device/system

- `asp882a.vccout_toggle`
- `asp882a.keypad_lock`
- `asp882a.set_ip_address` (requires `confirm: true`)
  - ⚠️ After changing the matrix IP, Home Assistant still points to the old host/IP. Update the integration host (edit entry or remove/re-add).
- `asp882a.factory_default` (requires `confirm: true`)

### HDCP / EDID

- `asp882a.set_hdcp_in`
- `asp882a.edid_read`
- `asp882a.edid_write`
- `asp882a.edid_learn`
- `asp882a.edid_auto`

### Example: set one output route

```yaml
service: asp882a.set_output
data:
  output: 1
  input: 3
```

### Example: set full route map

> ASP-882A expects 8 entries; ASP-442A expects 4 entries.

```yaml
service: asp882a.set_route_map
data:
  outputs: [1, 1, "X", 2, 3, 3, 0, "X"]
```

### Example: preset recall

```yaml
service: asp882a.preset_recall
data:
  preset: 1
```
