"""Register streams with the go2rtc instance bundled with Home Assistant."""

from __future__ import annotations

import logging

import aiohttp

_LOGGER = logging.getLogger(__name__)


class Go2RtcError(RuntimeError):
    """Raised when go2rtc refuses a stream."""


class Go2RtcStream:
    """Manage one ``exec:`` stream in go2rtc."""

    def __init__(
        self,
        session: aiohttp.ClientSession,
        api_url: str,
        rtsp_url: str,
        name: str,
        command: str,
    ) -> None:
        """Initialise the stream registration."""
        self._session = session
        self._api = api_url.rstrip("/")
        self._rtsp = rtsp_url.rstrip("/")
        self.name = name
        self.command = command

    @property
    def rtsp_source(self) -> str:
        """Return the RTSP URL Home Assistant should consume."""
        return f"{self._rtsp}/{self.name}"

    async def async_register(self) -> None:
        """Create or replace the stream in go2rtc."""
        try:
            async with self._session.put(
                f"{self._api}/api/streams",
                params={"name": self.name, "src": f"exec:{self.command}"},
                timeout=aiohttp.ClientTimeout(total=10),
            ) as response:
                if response.status >= 400:
                    body = await response.text()
                    raise Go2RtcError(f"go2rtc HTTP {response.status}: {body[:200]}")
        except aiohttp.ClientError as err:
            raise Go2RtcError(f"go2rtc unreachable at {self._api}: {err}") from err
        _LOGGER.debug("registered go2rtc stream %s", self.name)

    async def async_unregister(self) -> None:
        """Remove the stream from go2rtc."""
        try:
            async with self._session.delete(
                f"{self._api}/api/streams",
                params={"src": self.name},
                timeout=aiohttp.ClientTimeout(total=10),
            ) as response:
                if response.status >= 400:
                    _LOGGER.debug("go2rtc delete returned %s", response.status)
        except aiohttp.ClientError as err:
            _LOGGER.debug("go2rtc delete failed: %s", err)

    async def async_snapshot(self) -> bytes | None:
        """Return a JPEG snapshot of the stream, when go2rtc can produce one."""
        try:
            async with self._session.get(
                f"{self._api}/api/frame.jpeg",
                params={"src": self.name},
                timeout=aiohttp.ClientTimeout(total=12),
            ) as response:
                if response.status != 200:
                    return None
                return await response.read()
        except aiohttp.ClientError:
            return None
