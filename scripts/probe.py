#!/usr/bin/env python3
"""Development probe for the EseeCloud / EzyLiv stack.

Standalone (no Home Assistant needed):

    python3 scripts/probe.py login USER PASS
    python3 scripts/probe.py ngw ESEeID
    python3 scripts/probe.py stream ESEeID DEVKEY [SECONDS] [--stream 1]

``login`` validates the account and dumps a scrubbed device list, ``ngw`` checks
the rendezvous signature, ``stream`` runs the kp2p handshake and reports the
first video frames it receives.
"""

from __future__ import annotations

import hashlib
import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

COMPONENT = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    "custom_components",
    "ezy_liv",
)
sys.path.insert(0, COMPONENT)

from kp2p import ngw  # noqa: E402
from kp2p.transport import Kp2pConnection  # noqa: E402

BASE = "https://openapi.dvr163.com"
APP_BUNDLE = "omgUpmkRd6kNdP4Qd3wQe3gU"
REAL_BUNDLE = "omgUpmkRd6kNdP4Qd3wQe3gU"
LOGIN_KEY = "6RarLtXO6QEOXCCloDjJKy0Q"
DEVICE_KEY = "8oi2j^d#98LIU23"


def md5(value: str) -> str:
    """Return a hex MD5."""
    return hashlib.md5(value.encode()).hexdigest()


def _call(method: str, path: str, params: dict | None = None, data: dict | None = None) -> dict:
    """Perform one HTTP call and return JSON."""
    url = BASE + path + ("?" + urllib.parse.urlencode(params) if params else "")
    body = urllib.parse.urlencode(data).encode() if data else None
    request = urllib.request.Request(
        url, data=body, method=method, headers={"User-Agent": "okhttp/4.10.0"}
    )
    try:
        with urllib.request.urlopen(request, timeout=20) as response:
            return json.loads(response.read().decode())
    except urllib.error.HTTPError as err:
        return json.loads(err.read().decode())


def login(user: str, password: str) -> dict:
    """Log in and return the raw response."""
    nonce = _call("GET", "/message/nonce", {"method": "get"})
    verify = md5(nonce["nonce"].upper() + user.upper() + nonce["request_id"].upper() + LOGIN_KEY)
    return _call(
        "POST",
        "/user/user",
        {"app_bundle": APP_BUNDLE, "request_id": nonce["request_id"], "verify": verify},
        {
            "method": "login_v2",
            "user": user,
            "password": md5(password),
            "real_bundle": REAL_BUNDLE,
            "phone_imei": "HA-probe",
            "phone_type": "HomeAssistant",
        },
    )


def cmd_login(user: str, password: str) -> None:
    """Log in and print a scrubbed device list."""
    response = login(user, password)
    token = response.get("access_token")
    if not token:
        print("login FAILED:", json.dumps(response)[:300])
        return
    print(f"login OK, token {token[:6]}…{token[-4:]}")
    listing = _call("GET", "/device/device", {"access_token": token, "method": "list_v3"})
    rows = listing.get("list") or []
    print(f"devices: {len(rows)}")
    for row in rows:
        eseeid = str(row.get("eseeid", ""))
        dev_key = str(row.get("deviceKey") or row.get("devKey") or "")
        password = str(row.get("device_password") or row.get("devicePassword") or "")
        print(
            json.dumps(
                {
                    "eseeid": eseeid,
                    "nickname": row.get("nickname"),
                    "devType": row.get("devType") or row.get("devicetype"),
                    "channel_count": row.get("channel_count") or row.get("maxChannel"),
                    "device_user": row.get("device_user"),
                    "password_present": bool(password),
                    "dev_key_present": bool(dev_key),
                    "verify_present": bool(row.get("verify")),
                    "status": row.get("status"),
                    "tutk": bool(row.get("tutkid")),
                    "keys": sorted(row),
                },
                ensure_ascii=False,
            )
        )


def cmd_ngw(eseeid: str) -> None:
    """Print the NGW rendezvous payload."""
    payload = ngw.get_rendezvous(eseeid)
    print(json.dumps({key: value for key, value in payload.items() if key != "sid"}, indent=1))


def cmd_stream(eseeid: str, dev_key: str, seconds: int, stream: int) -> None:
    """Open a kp2p session and report the frames that arrive.

    ``dev_key`` is the six character value the cloud returns as
    ``device_password``; the 32 hex admin hash is derived from it.
    """
    login_hash = md5(f"{eseeid.zfill(10)}{dev_key}JAE&.^F12")
    connection = Kp2pConnection(eseeid, login_hash)
    started = time.monotonic()
    frames = 0
    size = 0
    try:
        connection.connect()
        print(f"connected, relay={connection.relay_ip}, sid={connection.sid}")
        connection.open_stream(stream=stream)
        for codec, payload in connection.frames(idle_timeout=seconds):
            frames += 1
            size += len(payload)
            if frames == 1:
                head = payload[:8].hex()
                print(f"first frame: codec={codec or '?'} bytes={len(payload)} head={head}")
            if time.monotonic() - started > seconds:
                break
        print(f"frames={frames} bytes={size}")
    except Exception as err:
        print(f"session error: {type(err).__name__}: {err}")
    finally:
        connection.close()


def main() -> None:
    """Dispatch the requested probe."""
    if len(sys.argv) < 2:
        print(__doc__)
        return
    command = sys.argv[1]
    args = [arg for arg in sys.argv[2:] if not arg.startswith("-")]
    if command == "login":
        cmd_login(args[0], args[1])
    elif command == "ngw":
        cmd_ngw(args[0])
    elif command == "stream":
        seconds = int(args[2]) if len(args) > 2 else 15
        quality = 1
        if "--stream" in sys.argv:
            quality = int(sys.argv[sys.argv.index("--stream") + 1])
        cmd_stream(args[0], args[1], seconds, quality)
    else:
        print(__doc__)


if __name__ == "__main__":
    main()
