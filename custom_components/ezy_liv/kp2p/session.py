"""Blocking control channel: PTZ, spotlight and status over kp2p.

Every call opens a short lived session, performs one command and closes it.
Home Assistant runs these in an executor so the event loop is never blocked.
"""

from __future__ import annotations

import json
import struct
import time
from typing import Any

from . import proto
from .transport import Kp2pConnection

PTZ_ACTIONS = {
    "up": 0,
    "down": 1,
    "left": 2,
    "right": 3,
    "stop": 4,
}


class ControlSession:
    """Short lived authenticated kp2p session."""

    def __init__(self, eseeid: str, login_hash: str, channel_count: int = 4) -> None:
        """Initialise the session."""
        self._connection = Kp2pConnection(eseeid, login_hash, channel_count=channel_count)

    def __enter__(self) -> ControlSession:
        """Open the session."""
        self._connection.connect()
        return self

    def __exit__(self, *_exc: object) -> None:
        """Close the session."""
        self._connection.close()

    def request(self, payload: dict[str, Any], wait: float = 2.5) -> dict[str, Any] | None:
        """Send a JSON command and return the first JSON reply, if any."""
        self._connection.send_json(payload)
        deadline = time.monotonic() + wait
        for opcode, body in self._connection.events(idle_timeout=wait):
            if time.monotonic() > deadline:
                break
            if opcode != proto.OP_JSON_ACK:
                continue
            text = body[4:].split(b"\x00", 1)[0]
            try:
                return json.loads(text.decode("utf-8", "replace"))
            except ValueError:
                return {"raw": body[4:120].hex()}
        return None

    def _auth(self) -> dict[str, str]:
        return {
            "Verify": "",
            "username": "admin",
            "password": self._connection.login_hash,
        }

    def channel_status(self) -> dict[str, Any] | None:
        """Return battery/signal/online state for every channel."""
        return self.request(
            {
                "IPCam": {"ChannelStatus": [], "DeviceInfo": {}},
                "Version": "2.0.0",
                "Method": "get",
                "Authorization": self._auth(),
            }
        )

    def set_light(self, on: bool, duration: int = 30) -> dict[str, Any] | None:
        """Turn the spotlight/floodlight on or off."""
        return self.request(
            {
                "IPCam": {
                    "R/LightManCtrl": {"Operate": 1 if on else 0, "DurSec": int(duration)}
                },
                "Version": "2.0.0",
                "Method": "set",
                "Authorization": self._auth(),
            }
        )

    def ptz(self, direction: str, speed: int = 4) -> None:
        """Send a PTZ pulse in ``direction``."""
        action = PTZ_ACTIONS[direction]
        stop = 1 if direction == "stop" else 0
        self._connection._send_p2pk(
            proto.p2pk_encode(
                proto.OP_STREAM_CONTROL,
                struct.pack("<IIII", 0, action, int(speed), stop),
                tick=int(time.time()) & 0x7FFFFFFF,
            )
        )
        time.sleep(0.2)


def ptz_pulse(
    eseeid: str, login_hash: str, direction: str, speed: int = 4, duration: float = 0.4
) -> None:
    """Move for ``duration`` seconds then stop (safety wrapper)."""
    with ControlSession(eseeid, login_hash) as session:
        session.ptz(direction, speed=speed)
        time.sleep(duration)
        session.ptz("stop", speed=speed)
