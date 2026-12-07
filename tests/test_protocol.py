"""Tests for the signing and framing code (no network, no Home Assistant)."""

from __future__ import annotations

import hashlib
import struct

from ezy_liv.api import derive_device_password, md5_hex
from ezy_liv.kp2p import proto


def test_derive_device_password_matches_formula() -> None:
    """The derived password is MD5(zfill(eseeid) + devKey + salt)."""
    expected = hashlib.md5(b"6476918719" + b"8098d9" + b"JAE&.^F12").hexdigest()
    assert derive_device_password("6476918719", "8098d9") == expected
    assert len(derive_device_password("6476918719", "8098d9")) == 32


def test_md5_hex_is_lowercase() -> None:
    """MD5 helper returns lowercase hex."""
    assert md5_hex("abc") == "900150983cd24fb0d6963f7d28e17f72"


def test_ws_roundtrip_small_and_large() -> None:
    """WebSocket framing round-trips payloads across every length encoding."""
    for size in (5, 200, 70_000):
        payload = bytes(range(256)) * (size // 256 + 1)
        payload = payload[:size]
        frame = proto.ws_encode(payload)
        frames, rest = proto.ws_decode(frame)
        assert frames == [(0x2, payload)]
        assert rest == b""


def test_arq_roundtrip() -> None:
    """ARQ framing keeps type, counters and inner bytes."""
    inner = b"payload"
    frame = proto.arq_encode(proto.ARQ_OPEN, 0x10001, 42, inner)
    decoded = proto.arq_decode(frame)
    assert decoded is not None
    assert decoded["type"] == proto.ARQ_OPEN
    assert decoded["counter"] == 0x10001
    assert decoded["sid"] == 42
    assert decoded["inner"] == inner


def test_kp2p_iter_and_marf_extract() -> None:
    """A NARF frame yields its Annex-B payload and codec tag."""
    nal = b"\x00\x00\x00\x01\x40\x01\x0c\x01"
    narf = b"NARF" + b"\x00" * 8 + b"MARF" + b"H265".ljust(60, b"\x00") + nal
    # A NARF frame is delimited by the next magic in the stream, so a following
    # P2PK message simulates the live stream continuing.
    stream = narf + proto.p2pk_encode(0x1F, b"sentinel")
    events, consumed = proto.kp2p_iter(stream)
    assert consumed == len(stream)
    assert [event[0] for event in events] == ["NARF", "P2PK"]
    codec, payload = proto.marf_extract(events[0][3])
    assert codec == "h265"
    assert payload == nal


def test_p2pk_encode_header() -> None:
    """P2PK messages carry magic, version 1 and the payload length."""
    body = b"hello"
    message = proto.p2pk_encode(0x50, body)
    magic, version, _tick, opcode, reserved, length = struct.unpack("<IIIIII", message[:24])
    assert magic == proto.P2PK_MAGIC
    assert version == 1
    assert opcode == 0x50
    assert reserved == 0
    assert length == len(body)
    assert message[24:] == body
