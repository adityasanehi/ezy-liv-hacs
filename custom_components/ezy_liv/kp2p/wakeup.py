"""Wake a sleeping battery camera through ``pm.dvr163.com`` over TLS.

Rebuilt from the vendor SDK: TLS connect, ARQ opcode ``0`` hello, then opcode
``400`` ``WAKEUP_LOGIN`` with a 156 byte payload carrying the EseeID and the SDK
version, answered by ``0x191``.

The wake path is best effort - a camera that is already awake simply ignores it
and the stream connects normally.
"""

from __future__ import annotations

import socket
import ssl
import time

from . import proto

WAKEUP_HOST = "pm.dvr163.com"
WAKEUP_PORT = 443
SDK_VERSION = "1.5.1.44"

OP_CONNECT = 0
OP_WAKEUP_LOGIN = 400
OP_WAKEUP_LOGIN_RES = 0x191


def build_payload(eseeid: str, version: str = SDK_VERSION) -> bytes:
    """Build the 156 byte ``WAKEUP_LOGIN`` payload."""
    buffer = bytearray(0x9C)
    identifier = eseeid.encode("ascii")[:31]
    buffer[32 : 32 + len(identifier)] = identifier
    sdk = version.encode("ascii")[:59]
    buffer[96 : 96 + len(sdk)] = sdk
    return bytes(buffer)


def _recv_arq(sock: socket.socket, timeout: float = 6.0) -> dict | None:
    """Read one ARQ frame from the TLS socket."""
    sock.settimeout(timeout)
    buffer = bytearray()
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            chunk = sock.recv(65536)
        except (TimeoutError, OSError):
            break
        if not chunk:
            break
        buffer += chunk
        index = buffer.find(proto.ARQ_MAGIC)
        if index >= 0 and len(buffer) - index >= 32:
            frame = proto.arq_decode(bytes(buffer[index:]))
            if frame and len(buffer) - index >= 32 + frame["ilen"]:
                return frame
    return None


def wake(eseeid: str, host: str = WAKEUP_HOST, port: int = WAKEUP_PORT) -> bool:
    """Return True when the wake-up login was acknowledged."""
    context = ssl.create_default_context()
    try:
        with (
            socket.create_connection((host, port), timeout=8) as raw,
            context.wrap_socket(raw, server_hostname=host) as sock,
        ):
                sid = 0
                sock.sendall(proto.arq_encode(OP_CONNECT, 0, sid, b"", f5=0xFFFFFFFF))
                ack = _recv_arq(sock)
                if ack and ack["sid"]:
                    sid = int(ack["sid"])
                sock.sendall(
                    proto.arq_encode(
                        OP_WAKEUP_LOGIN, 1, sid, build_payload(eseeid), f5=0xFFFFFFFF
                    )
                )
                result = _recv_arq(sock, timeout=8.0)
                return bool(result and result["type"] == OP_WAKEUP_LOGIN_RES)
    except (OSError, ssl.SSLError):
        return False
