"""Camera entities backed by the kp2p bridge."""

from __future__ import annotations

import logging
import shlex
import shutil
import sys

from homeassistant.components.camera import Camera, CameraEntityFeature
from homeassistant.components.camera.helper import async_get_stream_image
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import (
    CONF_GO2RTC_API,
    CONF_GO2RTC_RTSP,
    CONF_STREAM_QUALITY,
    DEFAULT_GO2RTC_API,
    DEFAULT_GO2RTC_RTSP,
    DOMAIN,
)
from .coordinator import EzyLivCoordinator
from .entity import EzyLivEntity
from .go2rtc import Go2RtcError, Go2RtcStream
from .local_stream import LocalStream

_LOGGER = logging.getLogger(__name__)


def stream_name(eseeid: str, channel: int) -> str:
    """Return the go2rtc stream id for a channel."""
    return f"ezy_liv_{eseeid}_{channel}"


def bridge_command(
    hass: HomeAssistant,
    eseeid: str,
    login_hash: str,
    channel: int,
    stream: int,
    channels: int,
) -> list[str]:
    """Build the command that reads this channel's cloud video."""
    script = hass.config.path(f"custom_components/{DOMAIN}/kp2p/bridge.py")
    return [
        sys.executable,
        script,
        "--eseeid", eseeid,
        "--hash", login_hash,
        "--channel", str(channel),
        "--stream", str(stream),
        "--channels", str(channels),
    ]


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    """Create one camera entity per channel."""
    coordinator: EzyLivCoordinator = entry.runtime_data
    quality = int(entry.options.get(CONF_STREAM_QUALITY, 1))
    entities = []
    for device in coordinator.data.values():
        for channel in device.channels:
            entities.append(EzyLivCamera(coordinator, device.eseeid, channel, quality))
    _LOGGER.debug("creating %d camera entities", len(entities))
    async_add_entities(entities)


class EzyLivCamera(EzyLivEntity, Camera):
    """A live view of one camera channel."""

    _attr_supported_features = CameraEntityFeature.STREAM

    def __init__(
        self,
        coordinator: EzyLivCoordinator,
        eseeid: str,
        channel: int,
        quality: int = 1,
    ) -> None:
        """Initialise the camera."""
        EzyLivEntity.__init__(self, coordinator, eseeid, channel)
        Camera.__init__(self)
        self._quality = quality
        self._stream: Go2RtcStream | None = None
        self._local_stream: LocalStream | None = None
        # Without a unique_id the entity never enters the entity registry, so
        # it is missing from the device page and from the entity list.
        self._attr_unique_id = f"{eseeid}_{channel}"
        self._attr_name = None if self.device.channel_count < 2 else f"Channel {channel + 1}"

    async def async_added_to_hass(self) -> None:
        """Start the stream source and let HA discover its WebRTC provider."""
        await super().async_added_to_hass()
        device = self.device
        api = self.coordinator.config_entry.options.get(CONF_GO2RTC_API, DEFAULT_GO2RTC_API)
        rtsp = self.coordinator.config_entry.options.get(CONF_GO2RTC_RTSP, DEFAULT_GO2RTC_RTSP)
        command = bridge_command(
            self.hass, self.eseeid, device.login_hash, self.channel, self._quality,
            device.channel_count,
        )
        if (api.rstrip("/"), rtsp.rstrip("/")) == (DEFAULT_GO2RTC_API, DEFAULT_GO2RTC_RTSP):
            local_stream = LocalStream(command)
            try:
                await local_stream.async_start()
            except OSError:
                _LOGGER.exception("Could not start the local stream for %s", self.name)
            else:
                self._local_stream = local_stream
        else:
            await self._async_register_external_stream(api, rtsp, command)
        await self.async_refresh_providers(write_state=False)

    async def _async_register_external_stream(
        self, api: str, rtsp: str, command: list[str]
    ) -> None:
        """Keep explicit external go2rtc configurations working."""
        command = [shutil.which("python3") or command[0], *command[1:], "--output", "{output}"]
        stream = Go2RtcStream(
            async_get_clientsession(self.hass),
            api,
            rtsp,
            stream_name(self.eseeid, self.channel),
            shlex.join(command),
        )
        try:
            await stream.async_register()
        except Go2RtcError as err:
            _LOGGER.warning(
                "go2rtc registration failed for %s (%s): %s - set the go2rtc API "
                "URL in the integration options",
                self.name,
                api,
                err,
            )
            return
        except Exception:
            _LOGGER.exception("unexpected error registering the stream for %s", self.name)
            return
        self.coordinator.streams[stream.name] = stream
        self._stream = stream

    async def async_will_remove_from_hass(self) -> None:
        """Remove the media source on teardown."""
        if self._local_stream is not None:
            await self._local_stream.async_stop()
            self._local_stream = None
        await super().async_will_remove_from_hass()
        if self._stream is not None:
            await self._stream.async_unregister()
            self.coordinator.streams.pop(self._stream.name, None)
            self._stream = None

    @property
    def is_streaming(self) -> bool:
        """Return True when the camera is reported online."""
        return self.online

    async def stream_source(self) -> str | None:
        """Return the source URL for HA's WebRTC and HLS players."""
        if self._local_stream is not None:
            return self._local_stream.url
        if self._stream is None:
            return None
        return self._stream.rtsp_source

    async def async_camera_image(
        self, width: int | None = None, height: int | None = None
    ) -> bytes | None:
        """Return a snapshot from the active media source."""
        if self._local_stream is not None:
            return await async_get_stream_image(self, width=width, height=height)
        if self._stream is None:
            return None
        return await self._stream.async_snapshot()
