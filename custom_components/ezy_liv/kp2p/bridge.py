#!/usr/bin/env python3
"""go2rtc ``exec:`` source that writes the camera's live video to an RTSP URL.

Usage::

    python3 bridge.py --eseeid 1234567890 --hash <32 hex> \
        --channel 0 --stream 1 --output rtsp://127.0.0.1:18554/ezy_1234567890

Without ``--output`` the raw Annex-B elementary stream is written to stdout so
it can be piped into ffmpeg by hand.

Both the stream id and the login hash come from the cloud API, so this script
needs nothing but an EseeID and the device password.
"""

from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from kp2p.transport import Kp2pConnection

RECONNECT_DELAY = 3.0
MAX_RECONNECT_DELAY = 60.0


def log(*args: object) -> None:
    """Write a diagnostic line to stderr (go2rtc keeps stdout for media)."""
    print("[ezy_liv]", *args, file=sys.stderr, flush=True)


def _iter_frames(eseeid: str, login_hash: str, channel: int, stream: int, channel_count: int):
    """Yield video frames, reconnecting forever with a backoff."""
    failures = 0
    while True:
        connection = Kp2pConnection(eseeid, login_hash, channel_count=channel_count)
        try:
            connection.connect()
            failures = 0
            log(f"connected via relay {connection.relay_ip}, opening ch{channel} stream{stream}")
            connection.open_stream(channel=channel, stream=stream)
            yield from connection.frames()
            log("stream ended, reconnecting")
        except Exception as err:
            failures += 1
            log(f"session failed ({failures} in a row): {err}")
        finally:
            connection.close()
        delay = min(RECONNECT_DELAY * (2 ** min(failures, 5)), MAX_RECONNECT_DELAY)
        time.sleep(delay)


def _spawn_ffmpeg(output: str, fps: int = 25) -> subprocess.Popen:
    """Start ffmpeg reading Annex-B from stdin and publishing RTSP."""
    binary = shutil.which("ffmpeg")
    if not binary:
        raise SystemExit("ffmpeg not found on PATH")
    return subprocess.Popen(
        [
            binary,
            "-hide_banner",
            "-loglevel",
            "warning",
            "-fflags",
            "nobuffer",
            "-flags",
            "low_delay",
            "-framerate",
            str(fps),
            "-f",
            "hevc",
            "-i",
            "pipe:0",
            "-c:v",
            "copy",
            "-rtsp_transport",
            "tcp",
            "-f",
            "rtsp",
            output,
        ],
        stdin=subprocess.PIPE,
    )


def main() -> None:
    """Run the bridge."""
    parser = argparse.ArgumentParser()
    parser.add_argument("--eseeid", required=True)
    parser.add_argument("--hash", required=True, help="device password / admin login hash")
    parser.add_argument("--channel", type=int, default=0)
    parser.add_argument("--stream", type=int, default=1, help="0=main, 1=sub")
    parser.add_argument("--channels", type=int, default=4, help="channel count for rendezvous")
    parser.add_argument("--output", default="", help="RTSP URL to publish (go2rtc {output})")
    parser.add_argument("--fps", type=int, default=25, help="input frame rate for ffmpeg")
    args = parser.parse_args()

    if not args.output:
        for _codec, payload in _iter_frames(
            args.eseeid, args.hash, args.channel, args.stream, args.channels
        ):
            sys.stdout.buffer.write(payload)
            sys.stdout.buffer.flush()
        return

    process: subprocess.Popen | None = None
    pipe = None
    restart_at = 0.0
    while True:
        for _codec, payload in _iter_frames(
            args.eseeid, args.hash, args.channel, args.stream, args.channels
        ):
            now = time.monotonic()
            if process is None or process.poll() is not None or now > restart_at:
                if process and process.stdin:
                    process.stdin.close()
                    process.wait(timeout=5)
                process = _spawn_ffmpeg(args.output, args.fps)
                pipe = process.stdin
                restart_at = now + 300.0
                log(f"ffmpeg publishing to {args.output}")
            try:
                pipe.write(payload)  # type: ignore[union-attr]
                pipe.flush()  # type: ignore[union-attr]
            except (BrokenPipeError, ValueError):
                log("ffmpeg pipe closed, restarting")
                process = None


if __name__ == "__main__":
    main()
