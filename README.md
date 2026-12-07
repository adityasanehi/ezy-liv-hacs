# CP Plus EzyLiv for Home Assistant

Cloud livestreams for **CP Plus EzyLiv** cameras through the **EzyLiv kp2p
service** — the same backend the phone app uses.

[![Open your Home Assistant instance and open a repository inside the Home Assistant Community Store.](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=adityasanehi&repository=ezy-liv-hacs&category=integration)
[![hacs_badge](https://img.shields.io/badge/HACS-Custom-41BDF5.svg)](https://github.com/hacs/integration)
![license](https://img.shields.io/badge/license-MIT-green)

> Independent interoperability project for cameras you own. Not affiliated
> with, endorsed by, or supported by CP Plus, EseeCloud or JUAN.

---

## Why this exists

CP Plus EzyLiv cameras are rebranded EseeCloud / JUAN / dvr163 hardware. The
app delivers video through the vendor's **kp2p** peer-to-peer service.

This integration signs in to the same backend the app uses, picks up the camera
list and its admin credential, speaks kp2p, and republishes the stream to
Home Assistant as a normal camera. Home Assistant's go2rtc provider can deliver
the video to the dashboard over WebRTC.

```
Home Assistant ──HTTPS──▶ openapi.dvr163.com      accounts, cameras, online state
               ──HTTP───▶ ngw-cli-N.dvr163.com    rendezvous: relay + session tokens
               ──WS─────▶ kp2p relay (19000)      register, learn media relay
               ──WS─────▶ kp2p media (19999)      0x24/0x25 → login → stream
                              │  H.265 Annex-B
                              ▼
                    bridge.py → ffmpeg → local HTTP → Home Assistant → WebRTC or HLS
```

## Supported cameras

Any camera bound to the **CP Plus EzyLiv** app (EseeCloud backend, kp2p
transport). Model codes shipped by the EzyLiv 1.0.6 app:

| Series | Models |
| --- | --- |
| CP Plus branded | `CP-EZ51`, `CP-Z43A` |
| EZ-P | `EZ-P21`, `EZ-P23`, `EZ-P31`, `EZ-P33`, `EZ-P43`, `EZ-P51` |
| EZ-S | `EZ-S26G-L`, `EZ-S26R-L`, `EZ-S31`, `EZ-S31G`, `EZ-S32G-D`, `EZ-S33R-D`, `EZ-S41`, `EZ-S42G-D` |
| EZ-M | `EZ-M31G`, `EZ-M32G` |
| EZ-R | `EZ-R31G`, `EZ-R33G` |

If your camera is added in the EzyLiv app and shows a live view there, it uses
this platform and is very likely to work — the protocol does not vary per
model, only the stream resolution and available extras (PTZ, spotlight,
battery) do. Models from other vendors on the wider EseeCloud network use a
different tenant and are **not** covered.

### Tested on

| Camera | Result |
| --- | --- |
| CP Plus EzyLiv, serial prefix `JAS5E…`, 5 cameras on one account | Live view works on three units: main stream 2304×1296 H.265 @ 25 fps, sub stream 800×448 H.265 @ 25 fps |
| Same account, camera offline | Entities correctly report `unavailable` (cloud status is authoritative via `getDeviceState`) |
| Same account, one unit | Does not advertise a media relay while reporting online; fails fast with "no reachable media relay" |

The cloud does not expose the marketing model name (`devType` is `0` for all
five test units), so if you test a specific model please open a
[model report](../../issues/new?template=model_report.yml) — it helps the next
person searching for their exact camera.

## Features

| Entity | Notes |
| --- | --- |
| Camera | Live view per channel, main (0) or sub (1) stream, registered to the device page |
| Snapshot | Generated from the camera stream on demand |
| Online | Cloud reported state, stays available while offline and shows `off` |
| Battery / Signal / Last seen | Only created when the cloud reports the value |
| Spotlight | `R/LightManCtrl` over the control channel |
| Wake up | TLS wake-up for battery cameras that sleep |
| PTZ up/down/left/right | Timed pulse with automatic stop |

**Availability.** When the cloud says a camera is offline, the live camera,
spotlight, PTZ and wake entities go `unavailable` — there is nothing to talk
to. The Online sensor stays available and reports `off`, and battery / signal /
last-seen keep their last known values instead of vanishing.

## Installation

### HACS (recommended)

1. HACS → ⋮ → **Custom repositories**
2. Add `https://github.com/adityasanehi/ezy-liv-hacs`, category **Integration**
3. Install **CP Plus EzyLiv** and restart Home Assistant

[![Open your Home Assistant instance and open a repository inside the Home Assistant Community Store.](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=adityasanehi&repository=ezy-liv-hacs&category=integration)

### Manual

Copy `custom_components/ezy_liv` into your Home Assistant
`config/custom_components/` directory and restart.

## Configuration

**Settings → Devices & services → Add integration → CP Plus EzyLiv**

1. Sign in with the account you use in the EzyLiv app (email or phone).
2. Pick which of the discovered cameras to add — signing in never adds them all.
3. Repeat any time from **Configure** to add or remove cameras without signing
   in again.

The EzyLiv cloud reports `devicetype: 0` for every camera, so the options form
also offers a **model label per camera** — set it to the model printed on the
unit (for example `EZ-P31`) and it becomes the model on the device page. Leave
it empty to keep the generic label.

**Wake up** is only created for cameras that look battery powered (the cloud
almost never says so), with an option to show it on every camera.

| Option | Default | Meaning |
| --- | --- | --- |
| go2rtc API | `http://127.0.0.1:11984` | Legacy external go2rtc setting |
| go2rtc RTSP | `rtsp://127.0.0.1:18554` | Legacy external go2rtc setting |
| Stream quality | `1` (sub) | `0` = main, `1` = sub |

With both go2rtc options at their defaults, EzyLiv serves media on a private
loopback HTTP URL. Home Assistant handles WebRTC through its go2rtc provider
when available, and can also serve HLS through its Stream integration.

## Requirements

* `ffmpeg` available to Home Assistant Core.
* For WebRTC playback, Home Assistant's **go2rtc** integration must be active.

## Notes and limitations

* **HEVC.** These cameras push H.265 on both streams. The integration preserves
  H.265, so the dashboard client must support it in the selected playback mode.
* **Cloud dependency.** Everything authenticates against the CP Plus EseeCloud
  tenant; there is no local fallback in this integration.
* **PTZ / spotlight payloads** are reconstructed from the vendor SDK and are
  best effort — they are harmless when a model ignores them.
* **Battery cameras** need the Wake button first; the bridge retries with
  exponential backoff (3 s → 60 s) until the camera is up.
* Breaking changes in the vendor cloud can break login; the README's protocol
  notes exist so it can be fixed quickly.

## Protocol notes

Reverse engineered from `com.cpplusworld.ezyliv` 1.0.6 (`eseecloud`):

* **Tenant**: CP Plus ships its own bundle `omgUpmkRd6kNdP4Qd3wQe3gU`
  (`General.json → APPInfo`). The generic eseecloud bundle answers
  `3210 User not exists`.
* **Login**: `MD5(UPPER(nonce) + UPPER(user) + UPPER(request_id) + salt)` with
  salt `6RarLtXO6QEOXCCloDjJKy0Q` (`AppBundleConfusing`), posted to
  `POST /user/user?method=login_v2`.
* **Device list**: `GET /device/device?method=list_v3&access_token=…`.
* **Device credential**: `device_password` is the six character `devKey`; the
  admin hash is `MD5(zfill(eseeid, 10) + devKey + "JAE&.^F12")`.
* **Online state**: `POST /NewAppApi/DeviceApi/getDeviceState`, signed with
  `MD5(sorted(key+value) + "8oi2j^d#98LIU23")`. `list_v3`'s `status` is stale
  and must not drive availability.
* **kp2p**: NGW signature is
  `MD5(MD5(UPPER(query))[off:off+len] + "9an-ngw$app&*" + ts)`; the register ACK
  carries the media relay as four little-endian octets ending in `0xAC` plus
  port `19999`; the admin login is 2048 bytes with the hash at offset 1024.

## Development

```bash
python3 -m venv .venv && .venv/bin/pip install ruff pytest pytest-asyncio aiohttp
.venv/bin/ruff check . && .venv/bin/python -m pytest -q

# probe the cloud / a camera without Home Assistant
python3 scripts/probe.py login <user> <password>
python3 scripts/probe.py stream <eseeid> <devkey> 10
```

## Credits

kp2p framing and handshake were first documented publicly by the MIT licensed
[Smeagolworms4/ha-eseecloud](https://github.com/Smeagolworms4/ha-eseecloud)
project. This integration's `kp2p` package derives from it, extends it with an
async-friendly transport shared by the bridge and control channel, and adds the
CP Plus tenant, credential derivation and picker flow.

## License

MIT
