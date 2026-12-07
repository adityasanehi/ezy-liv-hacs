# CP Plus EzyLiv for Home Assistant

Cloud integration for CP Plus **EzyLiv** cameras (the `com.cpplusworld.ezyliv`
app, which is a rebrand of EseeCloud / JUAN / dvr163). It signs in to the same
backend the phone app uses, lists your cameras, and pulls the live stream over
the vendor's **kp2p** relay — so it works when the camera is behind CGNAT,
on a different network, or simply has no ONVIF/RTSP exposed at all.

> Independent interoperability project for hardware you own. Not affiliated
> with CP Plus, EseeCloud or JUAN.

## Status

| Piece | State |
| --- | --- |
| Cloud login (CP Plus tenant) | ✅ `omgUpmkRd6kNdP4Qd3wQe3gU` bundle, `6RarLtXO6QEOXCCloDjJKy0Q` signing salt |
| Device discovery + admin credential | ✅ 5 cameras, `devKey` → derived 32 hex hash |
| NGW rendezvous | ✅ relay + `apconv`/`amconv`/`sid` |
| Control relay (`0x2d` → `0x10`) | ✅ embeds the media relay address |
| Media relay + `0x24`/`0x25` + login `0x8c` (`0x8d` ACK) | ✅ |
| Live video | ✅ H.265 800x448 @ 25 fps, ~30-60 KB/s, verified with ffprobe |
| go2rtc bridge (Annex-B → ffmpeg → RTSP) | ✅ validated end to end |
| Device picker, entities, options | ✅ |

### Protocol details worth keeping

* The register ACK carries the **media** relay as four little-endian octets
  ending in `0xAC`, plus the media port `19999`. The control relay only
  listens on `19000`/`19001`; the media relay is a *different* host from a
  per-session pool.
* The login payload is 2048 bytes: `admin` at offset 0, the 32 hex hash at
  offset 1024.
* `device_password` from `list_v3` is only six hex characters on this tenant -
  the `devKey`, not the password. The admin hash is
  `MD5(zfill(eseeid, 10) + devKey + "JAE&.^F12")`.
* One camera on the test account ("Storage Room") never advertises a media
  relay in its ACK even though the cloud reports it online, so it cannot be
  attached yet; the transport reports this as
  "no reachable media relay" instead of hanging.
* Online state comes from the signed `DeviceApi/getDeviceState` call, not from
  the `status` field of `list_v3` - that field said `1` for a camera that
  `getDeviceState` reported as `0`, so it is stale and must not drive
  availability.

## How it works

```
 ┌─────────┐  HTTPS   ┌────────────────┐
 │  HA     │─────────▶│ openapi.dvr163 │  login, device list, online state
 │         │          └────────────────┘
 │         │  HTTP    ┌────────────────┐
 │         │─────────▶│ ngw-cli-N      │  rendezvous: relay + session tokens
 │         │          └────────────────┘
 │         │  WS      ┌────────────────┐
 │         │─────────▶│ kp2p relay     │  open channel, admin login, H.264/5
 └────┬────┘          └────────────────┘
      │ spawns
      ▼
 bridge.py ──Annex-B──▶ ffmpeg ──RTSP──▶ go2rtc ──▶ HA camera entity
```

1. `api.py` logs in to the cloud, fetches the device list and — crucially — the
   camera's own admin password, which the cloud returns in cleartext.
2. `kp2p/` speaks the vendor P2P protocol: NGW rendezvous → control relay →
   media relay → `0x24`/`0x25` open → `0x8c` admin login → `0x1e` start stream.
3. The camera pushes Annex-B video; `bridge.py` forwards it into ffmpeg, which
   publishes RTSP to the go2rtc instance bundled with Home Assistant.
4. The camera entity points at that RTSP URL, so normal HA streaming (HLS,
   WebRTC via go2rtc) works unchanged.

## Features

| Entity | Notes |
| --- | --- |
| Camera | Live view per channel, main or sub stream (pending transport, see Status) |
| Snapshot | Rendered by go2rtc on demand |
| Online | Cloud reported device state |
| Battery / Signal / Last seen | Whatever the cloud reports for the model |
| Spotlight | `R/LightManCtrl` over the control channel |
| Wake up | TLS wake-up for battery cameras that sleep |

**Availability.** When the cloud reports a camera offline, the live camera,
spotlight, PTZ and wake entities go `unavailable` - there is nothing to talk
to. The Online binary sensor stays available and reports `off`, and the
battery / signal / last-seen sensors keep their last known values instead of
disappearing. An offline camera therefore shows as unavailable rather than as
a frozen last frame.
| PTZ up/down/left/right | Safe timed pulse with automatic stop |

## Installation

### HACS

Add `https://github.com/adityasanehi/ezy-liv-hacs` as a custom repository of
type **Integration**, install **CP Plus EzyLiv**, restart Home Assistant.

### Manual

Copy `custom_components/ezy_liv` into your Home Assistant `config/custom_components/`
directory and restart.

Then **Settings → Devices & services → Add integration → CP Plus EzyLiv**,
sign in with the account you use in the EzyLiv app, and pick which of the
discovered cameras to add. The same picker lives in the integration's
**Configure** dialog, so cameras can be added or removed later without signing
in again — signing in never adds every camera on its own.

## Requirements

* Home Assistant with the built-in **go2rtc** (standard on HA OS / Supervised,
  and present in Container installs) and `ffmpeg` on the host.
* `python3` inside the Home Assistant Core container — the bridge script runs
  there because that is where go2rtc executes `exec:` sources.

Options let you point at a different go2rtc instance and choose main (0) or sub
(1) stream per entry.

## Notes and limitations

* **Cloud-only.** Everything authenticates against dvr163/EseeCloud. Cameras
  that are bound to a different vendor backend are not supported.
* **HEVC.** Many EzyLiv cameras push H.265. HA's WebRTC frontend only plays
  H.264 in most browsers, so use the sub stream (usually H.264) or a WebRTC card
  that supports H.265.
* **Battery cameras sleep.** Wake them first (button) and expect a delay; the
  bridge retries forever so the stream appears once the camera is up.
* **PTZ/spotlight payloads** are reconstructed from the vendor SDK and marked
  best-effort in code; they are harmless when a model ignores them.

## Protocol notes

Build on `com.cpplusworld.ezyliv` 1.0.6 (bundle `eseecloud`):

* Login: `MD5(UPPER(nonce) + UPPER(user) + UPPER(request_id) + "Japass^2>.j")`
  against `POST /user/user?method=login_v2`.
* Device list: `GET /device/device?method=list_v3` with `access_token`.
* DeviceApi signing: `MD5(concat(sorted key+value) + "8oi2j^d#98LIU23")`.
* Device password: `MD5(zfill(eseeid,10) + devKey + "JAE&.^F12")`.
* NGW signature: `MD5(MD5(UPPER(query))[off:off+len] + "9an-ngw$app&*" + ts)`.

## Credits

The kp2p framing and handshake were documented by the MIT-licensed
[Smeagolworms4/ha-eseecloud](https://github.com/Smeagolworms4/ha-eseecloud)
project, which this integration's `kp2p` package is derived from and extends
with an async-friendly transport shared by the bridge and the control channel.

## License

MIT
