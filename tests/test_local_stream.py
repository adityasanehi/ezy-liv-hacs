"""Check the media handoff without contacting a camera."""

import asyncio
import json
import shutil
import sys

import pytest
from aiohttp import ClientSession
from ezy_liv.local_stream import LocalStream


async def test_http_stream_preserves_hevc(tmp_path):
    ffmpeg = shutil.which("ffmpeg")
    ffprobe = shutil.which("ffprobe")
    if ffmpeg is None or ffprobe is None:
        pytest.skip("FFmpeg and ffprobe are required for the media test")
    raw = tmp_path / "input.hevc"
    encoder = await asyncio.create_subprocess_exec(
        ffmpeg,
        "-v",
        "error",
        "-f",
        "lavfi",
        "-i",
        "testsrc2=size=160x96:rate=25",
        "-t",
        "1",
        "-c:v",
        "libx265",
        "-x265-params",
        "pools=1:log-level=error",
        "-f",
        "hevc",
        str(raw),
        stderr=asyncio.subprocess.PIPE,
    )
    _, errors = await encoder.communicate()
    if b"Unknown encoder" in errors:
        pytest.skip("FFmpeg has no libx265 encoder")
    assert encoder.returncode == 0, errors.decode()

    source = LocalStream(
        [
            sys.executable,
            "-c",
            "import sys; sys.stdout.buffer.write(open(sys.argv[1], 'rb').read())",
            str(raw),
        ]
    )
    await source.async_start()
    assert source.url is not None
    try:
        async with (
            asyncio.timeout(5),
            ClientSession() as client,
            client.get(source.url) as response,
        ):
            assert response.status == 200
            assert response.content_type == "video/mp2t"
            payload = await response.read()
    finally:
        await source.async_stop()
    assert source.url is None

    probe = await asyncio.create_subprocess_exec(
        ffprobe,
        "-v",
        "error",
        "-f",
        "mpegts",
        "-count_frames",
        "-show_entries",
        "stream=codec_name,width,height,nb_read_frames",
        "-of",
        "json",
        "pipe:0",
        stdin=asyncio.subprocess.PIPE,
        stdout=asyncio.subprocess.PIPE,
    )
    output, _ = await probe.communicate(payload)
    assert probe.returncode == 0
    assert json.loads(output)["streams"] == [
        {"codec_name": "hevc", "width": 160, "height": 96, "nb_read_frames": "25"}
    ]
