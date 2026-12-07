"""Serve the cloud bridge to HA's camera players on loopback."""

from __future__ import annotations

import asyncio
import os
from contextlib import suppress
from secrets import token_urlsafe

from aiohttp import web


class LocalStream:
    """Run the bridge and remux its HEVC video when a player connects."""

    def __init__(self, command: list[str]) -> None:
        """Create the private media route."""
        self._command = command
        self._path = f"/{token_urlsafe(24)}.ts"
        app = web.Application()
        app.router.add_get(self._path, self._serve, allow_head=False)
        self._runner = web.AppRunner(
            app, access_log=None, handler_cancellation=True, shutdown_timeout=2
        )
        self.url: str | None = None

    async def async_start(self) -> None:
        """Listen on an ephemeral port accessible only on this host."""
        await self._runner.setup()
        try:
            await web.TCPSite(self._runner, "127.0.0.1", 0).start()
        except BaseException:
            await self._runner.cleanup()
            raise
        _, port = self._runner.addresses[0]
        self.url = f"http://127.0.0.1:{port}{self._path}"

    async def async_stop(self) -> None:
        """Stop accepting clients and cancel any remaining streams."""
        self.url = None
        await self._runner.cleanup()

    async def _serve(self, request: web.Request) -> web.StreamResponse:
        """Stream timestamped MPEG-TS without re-encoding the video."""
        processes: list[asyncio.subprocess.Process] = []
        try:
            read_fd, write_fd = os.pipe()
            with os.fdopen(read_fd, "rb") as source, os.fdopen(write_fd, "wb") as sink:
                processes.append(await asyncio.create_subprocess_exec(*self._command, stdout=sink))
                ffmpeg = await asyncio.create_subprocess_exec(
                    "ffmpeg",
                    "-nostdin",
                    "-hide_banner",
                    "-loglevel",
                    "error",
                    "-fflags",
                    "+genpts",
                    "-analyzeduration",
                    "1000000",
                    "-framerate",
                    "25",
                    "-f",
                    "hevc",
                    "-i",
                    "pipe:0",
                    "-c:v",
                    "copy",
                    # The raw bridge supplies frames at 25 fps without timestamps.
                    "-bsf:v",
                    "setts=ts=N/(25*TB)",
                    "-f",
                    "mpegts",
                    "-flush_packets",
                    "1",
                    "pipe:1",
                    stdin=source,
                    stdout=asyncio.subprocess.PIPE,
                )
                processes.append(ffmpeg)
            assert ffmpeg.stdout is not None
            async with asyncio.timeout(20):
                chunk = await ffmpeg.stdout.read(65536)
            if not chunk:
                raise web.HTTPBadGateway

            response = web.StreamResponse(headers={"Content-Type": "video/mp2t"})
            await response.prepare(request)
            with suppress(ConnectionError, TimeoutError):
                while chunk:
                    async with asyncio.timeout(25):
                        await response.write(chunk)
                        chunk = await ffmpeg.stdout.read(65536)
            return response
        except (OSError, TimeoutError) as err:
            raise web.HTTPBadGateway from err
        finally:
            for process in processes:
                with suppress(ProcessLookupError):
                    process.kill()
            await asyncio.gather(*(process.communicate() for process in processes))
