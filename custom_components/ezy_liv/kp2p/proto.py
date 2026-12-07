"""Low level codecs for the EseeCloud / JUAN ``kp2p`` protocol.

Three clear-text layers, as observed on the wire:

1. **WebSocket** - binary frames, *not* masked, exactly like the vendor client.
2. **ARQ** - magic ``ab bc cd de`` followed by seven little-endian ``u32``
   fields ``[type, flag, counter, sid, f4, f5, inner_len]`` and the inner bytes.
3. **kp2p stream** - a byte stream that interleaves ``P2PK`` messages
   (24-byte header) with media frames (``NARF`` wrapper containing a ``MARF``
   header and Annex-B video payload).

Protocol credit: the framing constants were independently reverse engineered
here from the EzyLiv 1.0.6 binary and cross-checked against the MIT licensed
``Smeagolworms4/ha-eseecloud`` client, which is the reference implementation
this module was written from.
"""

from __future__ import annotations

import struct

ARQ_MAGIC = b"\xab\xbc\xcd\xde"
P2PK_MAGIC = 0x4B503250  # "P2PK" as little-endian u32
NARF_MAGIC = b"NARF"
MARF_MAGIC = b"MARF"

# ARQ frame types
ARQ_RELAY_ACK = 0x10
ARQ_S2C_DATA = 0x13
ARQ_SETUP = 0x14
ARQ_OPEN = 0x24
ARQ_OPEN_ACK = 0x25
ARQ_C2S_DATA = 0x2B
ARQ_REGISTER = 0x2D

# P2PK opcodes
OP_STREAM_CONTROL = 0x14
OP_STREAMINFO = 0x1E
OP_JSON = 0x50
OP_JSON_ACK = 0x51
OP_LOGIN = 0x8C
OP_LOGIN_ACK = 0x8D

ANNEX_B_START = b"\x00\x00\x00\x01"


# --------------------------------------------------------------------- WebSocket


def ws_encode(payload: bytes, opcode: int = 0x2) -> bytes:
    """Encode an unmasked binary WebSocket frame."""
    header = bytes([0x80 | opcode])
    length = len(payload)
    if length < 126:
        header += bytes([length])
    elif length < 65536:
        header += bytes([126]) + struct.pack(">H", length)
    else:
        header += bytes([127]) + struct.pack(">Q", length)
    return header + payload


def ws_decode(buf: bytes) -> tuple[list[tuple[int, bytes]], bytes]:
    """Decode every complete WebSocket frame in ``buf``.

    Returns ``(frames, remainder)`` where frames are ``(opcode, payload)``.
    """
    frames: list[tuple[int, bytes]] = []
    index = 0
    total = len(buf)
    while index + 2 <= total:
        first, second = buf[index], buf[index + 1]
        opcode = first & 0x0F
        masked = second & 0x80
        length = second & 0x7F
        cursor = index + 2
        if length == 126:
            if cursor + 2 > total:
                break
            length = struct.unpack(">H", buf[cursor : cursor + 2])[0]
            cursor += 2
        elif length == 127:
            if cursor + 8 > total:
                break
            length = struct.unpack(">Q", buf[cursor : cursor + 8])[0]
            cursor += 8
        mask = b""
        if masked:
            if cursor + 4 > total:
                break
            mask = buf[cursor : cursor + 4]
            cursor += 4
        if cursor + length > total:
            break
        payload = bytearray(buf[cursor : cursor + length])
        if masked:
            for offset in range(length):
                payload[offset] ^= mask[offset & 3]
        frames.append((opcode, bytes(payload)))
        index = cursor + length
    return frames, buf[index:]


# --------------------------------------------------------------------------- ARQ


def arq_encode(
    frame_type: int,
    counter: int,
    sid: int,
    inner: bytes = b"",
    flag: int = 0x01000000,
    f4: int = 0,
    f5: int = 0,
) -> bytes:
    """Encode an ARQ frame."""
    return (
        ARQ_MAGIC
        + struct.pack("<7I", frame_type, flag, counter, sid, f4, f5, len(inner))
        + inner
    )


def arq_decode(payload: bytes) -> dict[str, int | bytes] | None:
    """Decode an ARQ frame, or return ``None`` when the magic is absent."""
    if payload[:4] != ARQ_MAGIC or len(payload) < 32:
        return None
    frame_type, flag, counter, sid, f4, f5, inner_len = struct.unpack(
        "<7I", payload[4:32]
    )
    return {
        "type": frame_type,
        "flag": flag,
        "counter": counter,
        "sid": sid,
        "f4": f4,
        "f5": f5,
        "ilen": inner_len,
        "inner": payload[32:],
    }


# -------------------------------------------------------------------------- kp2p


def p2pk_encode(opcode: int, payload: bytes, tick: int = 0) -> bytes:
    """Encode a ``P2PK`` message."""
    return (
        struct.pack("<IIIIII", P2PK_MAGIC, 1, tick & 0xFFFFFFFF, opcode, 0, len(payload))
        + payload
    )


def _next_magic(stream: bytes, start: int) -> int:
    """Return the offset of the next ``P2PK``/``NARF`` magic, or ``len(stream)``."""
    candidates = [
        offset
        for offset in (stream.find(b"P2PK", start), stream.find(NARF_MAGIC, start))
        if offset >= 0
    ]
    return min(candidates) if candidates else len(stream)


def kp2p_iter(stream: bytes) -> tuple[list[tuple[str, int, int, bytes]], int]:
    """Split a kp2p byte stream into complete events.

    Returns ``(events, consumed)`` where each event is
    ``("P2PK", opcode, tick, body)`` or ``("NARF", 0, 0, frame_bytes)``.
    """
    events: list[tuple[str, int, int, bytes]] = []
    index = 0
    total = len(stream)
    while index + 8 <= total:
        if stream[index : index + 4] == b"P2PK":
            if index + 24 > total:
                break
            _ver, tick, opcode, _res, length = struct.unpack(
                "<IIIII", stream[index + 4 : index + 24]
            )
            end = index + 24 + length
            if end > total:
                break
            events.append(("P2PK", opcode, tick, stream[index + 24 : end]))
            index = end
        elif stream[index : index + 4] == NARF_MAGIC:
            end = _next_magic(stream, index + 4)
            if end >= total:
                # Incomplete frame: wait for more data.
                break
            events.append(("NARF", 0, 0, stream[index:end]))
            index = end
        else:
            index = _next_magic(stream, index + 1)
    return events, index


def marf_extract(narf_frame: bytes) -> tuple[str, bytes] | None:
    """Extract ``(codec, annex_b_payload)`` from a ``NARF`` frame."""
    marf = narf_frame.find(MARF_MAGIC)
    if marf < 0:
        return None
    header = narf_frame[marf : marf + 64]
    if b"H265" in header or b"HEVC" in header:
        codec = "h265"
    elif b"H264" in header or b"AVC" in header:
        codec = "h264"
    else:
        codec = ""
    payload = narf_frame[marf + 64 :]
    start = payload.find(ANNEX_B_START)
    if start > 0:
        payload = payload[start:]
    if payload[:4] != ANNEX_B_START:
        return None
    return codec, payload
