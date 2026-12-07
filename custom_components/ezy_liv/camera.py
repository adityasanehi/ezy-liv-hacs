"""Camera entities backed by the kp2p bridge and go2rtc."""

from __future__ import annotations

import logging
import shutil
import sys

from homeassistant.components.camera import Camera, CameraEntityFeature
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
) -> str:
    """Build the ``exec:`` command go2rtc runs for this channel."""
    script = hass.config.path(f"custom_components/{DOMAIN}/kp2p/bridge.py")
    python = shutil.which("python3") or sys.executable or "python3"
    return (
        f"{python} {script} --eseeid {eseeid} --hash {login_hash}"
        f" --channel {channel} --stream {stream} --channels {channels} --output {{output}}"
    )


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
        # Without a unique_id the entity never enters the entity registry, so
        # it is missing from the device page and from the entity list.
        self._attr_unique_id = f"{eseeid}_{channel}"
        self._attr_name = None if self.device.channel_count < 2 else f"Channel {channel + 1}"

    async def async_added_to_hass(self) -> None:
        """Register the go2rtc stream when the entity is added."""
        await super().async_added_to_hass()
        device = self.device
        api = self.coordinator.config_entry.options.get(CONF_GO2RTC_API, DEFAULT_GO2RTC_API)
        rtsp = self.coordinator.config_entry.options.get(CONF_GO2RTC_RTSP, DEFAULT_GO2RTC_RTSP)
        stream = Go2RtcStream(
            async_get_clientsession(self.hass),
            api,
            rtsp,
            stream_name(self.eseeid, self.channel),
            bridge_command(
                self.hass,
                self.eseeid,
                device.login_hash,
                self.channel,
                self._quality,
                device.channel_count,
            ),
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
        """Remove the go2rtc stream on teardown."""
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
        """Return the RTSP URL served by go2rtc."""
        if self._stream is None:
            return None
        return self._stream.rtsp_source

    async def async_camera_image(
        self, width: int | None = None, height: int | None = None
    ) -> bytes | None:
        """Return a snapshot rendered by go2rtc."""
        if self._stream is None:
            return None
        return await self._stream.async_snapshot()
