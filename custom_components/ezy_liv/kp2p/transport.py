"""Sync transport for the kp2p relay (used from an executor thread or a script).

The handshake is the one the vendor client performs:

1. NGW rendezvous -> control relay address plus ``apconv``/``amconv``/``sid``.
2. Open a WebSocket to the control relay with ``apconv`` and send an ARQ
   ``0x2d`` register frame carrying the EseeID.
3. Read the ``0x10`` reply, which embeds the *media* relay IP.
4. Open a second WebSocket to that IP on port 19999 with ``amconv`` and send
   ARQ ``0x24`` until the ``0x25`` open-ACK arrives.
5. Send ARQ ``0x14`` setup, then the P2PK ``0x8c`` admin login, then ``0x1e``
   to start the stream.
"""

from __future__ import annotations

import base64
import os
import socket
import struct
import time
from collections.abc import Iterator

from . import ngw, proto

MEDIA_PORT = 19999
WS_TIMEOUT = 8.0


class Kp2pError(RuntimeError):
    """Raised when the relay or the camera refuses the session."""


def ws_connect(ip: str, port: int, conv: int, timeout: float = WS_TIMEOUT) -> socket.socket:
    """Open the vendor's plaintext WebSocket upgrade against a relay."""
    key = base64.b64encode(os.urandom(16)).decode()
    host = f"{ip.replace('.', '-')}.kp2p.dvr163.com"
    request = (
        f"GET /index.html?key={conv}&version=2&timeout=60&TEST=true HTTP/1.1\r\n"
        f"Connection: Upgrade\r\n"
        f"Host: {host}\r\n"
        f"Origin: http://{ip}\r\n"
        f"Sec-WebSocket-Extensions: x-webkit-deflate-frame\r\n"
        f"Sec-WebSocket-Key: {key}\r\n"
        f"Sec-WebSocket-Version: 13\r\n"
        f"Upgrade: websocket\r\n"
        f"clientid: {conv}\r\n\r\n"
    ).encode()
    sock = socket.create_connection((ip, port), timeout=timeout)
    sock.settimeout(4)
    sock.sendall(request)
    response = sock.recv(4096)
    if b"101" not in response.split(b"\r\n", 1)[0]:
        sock.close()
        raise Kp2pError(f"WebSocket upgrade refused: {response[:80].decode('latin-1')}")
    return sock


MEDIA_PORT_HINT = b"\x1f\x4e"  # 19999 as a little-endian u16


def _media_candidates(payload: bytes) -> list[str]:
    """Return plausible media relay addresses from the register ACK.

    The relay embeds the address as four little-endian octets. The reference
    client looks for ``0xAC`` (172.x) followed by a 23x octet, which covers the
    172.236.x relays seen for most cameras. A few devices put the address right
    before the media port instead, so both layouts are collected and the caller
    probes them over TCP before picking one.
    """
    candidates: list[str] = []

    def add(octets: bytes) -> None:
        address = f"{octets[3]}.{octets[2]}.{octets[1]}.{octets[0]}"
        if address not in candidates and not address.startswith(("0.", "127.", "255.")):
            candidates.append(address)

    for index in range(3, len(payload)):
        if payload[index] == 0xAC and 200 <= payload[index - 1] <= 250:
            add(payload[index - 3 : index + 1])

    hint = payload.find(MEDIA_PORT_HINT)
    while hint >= 4:
        add(payload[hint - 4 : hint])
        hint = payload.find(MEDIA_PORT_HINT, hint + 1)

    return candidates


def _probe(address: str, port: int = MEDIA_PORT, timeout: float = 2.5) -> bool:
    """Return True when ``address:port`` accepts a TCP connection."""
    try:
        with socket.create_connection((address, port), timeout=timeout):
            return True
    except OSError:
        return False


class Kp2pConnection:
    """An open kp2p session (control relay + media relay)."""

    def __init__(self, eseeid: str, login_hash: str, channel_count: int = 4) -> None:
        """Initialise the connection description."""
        self.eseeid = eseeid
        self.login_hash = login_hash
        self.channel_count = channel_count
        self.sid = 0
        self.counter = 0x10000
        self._control: socket.socket | None = None
        self._media: socket.socket | None = None
        self._ws_buffer = bytearray()
        self._kp2p_buffer = bytearray()
        self._acks: list[int] = []
        self.relay_ip = ""

    # ------------------------------------------------------------- lifecycle

    def connect(self, open_timeout: float = 16.0) -> None:
        """Run the full handshake up to an authenticated media channel."""
        rendezvous = ngw.get_rendezvous(self.eseeid, ch_count=self.channel_count)
        control_ip = rendezvous["ipv4"]
        control_port = int(rendezvous.get("tcpport") or 19999)
        apconv = rendezvous["apconv"]
        amconv = rendezvous["amconv"]
        self.sid = int(rendezvous["sid"])

        self._control = ws_connect(control_ip, control_port, apconv)
        register = (
            b"\x00\x00\x00\x00"
            + os.urandom(4)
            + self.eseeid.encode()
            + b"\x00" * 22
            + b"\x01\x00\x00\x00\x01\x00\x00\x00"
        )
        self._control.sendall(
            proto.ws_encode(proto.arq_encode(proto.ARQ_REGISTER, self.counter, self.sid, register))
        )
        self.counter += 1

        candidates: list[str] = []
        deadline = time.monotonic() + 8
        while time.monotonic() < deadline and not candidates:
            try:
                chunk = self._control.recv(4096)
            except TimeoutError:
                continue
            except OSError as err:
                raise Kp2pError(f"control relay dropped the connection: {err}") from err
            if not chunk:
                break
            frames, _ = proto.ws_decode(chunk)
            for _opcode, payload in frames:
                decoded = proto.arq_decode(payload)
                if decoded and decoded["type"] == proto.ARQ_RELAY_ACK:
                    candidates = _media_candidates(decoded["inner"])
                    break

        media_ip = next((ip for ip in candidates if _probe(ip)), "")
        if not media_ip:
            self.close()
            raise Kp2pError(
                "no reachable media relay (camera offline, or the relay pool "
                "member was not advertised)"
            )
        self.relay_ip = media_ip

        self._media = ws_connect(media_ip, MEDIA_PORT, amconv)
        self._media.settimeout(3)
        deadline = time.monotonic() + open_timeout
        opened = False
        while time.monotonic() < deadline and not opened:
            self._media.sendall(
                proto.ws_encode(
                    proto.arq_encode(
                        proto.ARQ_OPEN, self.counter, self.sid, b"", f5=0xFFFFFFFF
                    )
                )
            )
            self.counter += 1
            window_end = time.monotonic() + 2
            while time.monotonic() < window_end and not opened:
                try:
                    chunk = self._media.recv(65536)
                except TimeoutError:
                    break
                if not chunk:
                    self.close()
                    raise Kp2pError("media relay closed during open")
                self._drain(chunk)
                if proto.ARQ_OPEN_ACK in self._acks:
                    opened = True
        if not opened:
            self.close()
            raise Kp2pError("no open ACK (camera asleep or relay not bridged)")

        self._media.sendall(
            proto.ws_encode(
                proto.arq_encode(
                    proto.ARQ_SETUP,
                    0,
                    self.sid,
                    struct.pack("<I", self.sid) + b"\x10\x00\x00\x00",
                )
            )
        )
        self._send_p2pk(self._login_message())
        time.sleep(0.6)

    def _login_message(self) -> bytes:
        """Build the 2048-byte admin login P2PK payload."""
        body = bytearray(2048)
        body[0:5] = b"admin"
        body[1024 : 1024 + 32] = self.login_hash.encode()[:32]
        return proto.p2pk_encode(proto.OP_LOGIN, bytes(body))

    def _drain(self, chunk: bytes) -> list[tuple[int, bytes]]:
        """Feed raw socket bytes through the WebSocket+ARQ layers."""
        self._ws_buffer += chunk
        frames, remainder = proto.ws_decode(bytes(self._ws_buffer))
        self._ws_buffer[:] = remainder
        events = []
        for _opcode, payload in frames:
            decoded = proto.arq_decode(payload)
            if not decoded:
                continue
            if decoded["type"] in (proto.ARQ_S2C_DATA, proto.ARQ_C2S_DATA):
                self._kp2p_buffer += decoded["inner"]
            else:
                self._acks.append(int(decoded["type"]))
        parsed, consumed = proto.kp2p_iter(bytes(self._kp2p_buffer))
        del self._kp2p_buffer[:consumed]
        for kind, opcode, _tick, body in parsed:
            if kind == "P2PK":
                events.append((opcode, body))
            else:
                events.append((0, body))  # media frame, distinguished by caller
        return events

    # ------------------------------------------------------------------- send

    def _send_p2pk(self, message: bytes) -> None:
        """Send a P2PK message on the media channel."""
        if not self._media:
            raise Kp2pError("media channel not open")
        self._media.sendall(
            proto.ws_encode(
                proto.arq_encode(proto.ARQ_C2S_DATA, self.counter, self.sid, message)
            )
        )
        self.counter += 1

    def send_json(self, payload: dict) -> None:
        """Send a ``{"IPCam": ...}`` JSON command."""
        import json

        text = json.dumps(payload).encode()
        self._send_p2pk(proto.p2pk_encode(proto.OP_JSON, struct.pack("<I", len(text)) + text))

    def open_stream(self, channel: int = 0, stream: int = 1) -> None:
        """Ask the camera to start pushing a channel/quality."""
        self._send_p2pk(
            proto.p2pk_encode(
                proto.OP_STREAMINFO,
                struct.pack("<III", channel, stream, 2),
                tick=int(time.time()) & 0x7FFFFFFF,
            )
        )

    def ptz(self, action: int, channel: int = 0, speed: int = 4, stop: int = 0) -> None:
        """Send a PTZ control command."""
        self._send_p2pk(
            proto.p2pk_encode(
                proto.OP_STREAM_CONTROL,
                struct.pack("<IIII", channel, action, speed, stop),
                tick=int(time.time()) & 0x7FFFFFFF,
            )
        )

    # -------------------------------------------------------------------- recv

    def events(self, idle_timeout: float = 20.0) -> Iterator[tuple[int, bytes]]:
        """Yield ``(opcode, body)`` events; ``opcode == 0`` marks a media frame."""
        if not self._media:
            raise Kp2pError("media channel not open")
        last = time.monotonic()
        self._media.settimeout(5)
        while True:
            try:
                chunk = self._media.recv(262144)
            except TimeoutError:
                if time.monotonic() - last > idle_timeout:
                    return
                continue
            except OSError:
                return
            if not chunk:
                return
            last = time.monotonic()
            for opcode, body in self._drain(chunk):
                yield opcode, body
                last = time.monotonic()

    def frames(self, idle_timeout: float = 20.0) -> Iterator[tuple[str, bytes]]:
        """Yield ``(codec, annex_b)`` video payloads until the channel stalls."""
        for opcode, body in self.events(idle_timeout=idle_timeout):
            if opcode != 0:
                continue
            extracted = proto.marf_extract(body)
            if extracted and extracted[1]:
                yield extracted

    def close(self) -> None:
        """Close both sockets."""
        for sock in (self._control, self._media):
            try:
                if sock:
                    sock.close()
            except OSError:
                pass
        self._control = self._media = None

    def __enter__(self) -> Kp2pConnection:
        """Connect on context entry."""
        self.connect()
        return self

    def __exit__(self, *_exc: object) -> None:
        """Close on context exit."""
        self.close()
