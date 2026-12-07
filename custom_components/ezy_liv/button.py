"""Buttons: wake the camera and nudge PTZ."""

from __future__ import annotations

from collections.abc import Callable

from homeassistant.components.button import ButtonEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import CONF_WAKE_ALWAYS
from .coordinator import EzyLivCoordinator
from .entity import EzyLivEntity
from .kp2p.session import ptz_pulse
from .kp2p.wakeup import wake


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    """Add wake and PTZ buttons for every camera."""
    coordinator: EzyLivCoordinator = entry.runtime_data
    wake_always = bool(entry.options.get(CONF_WAKE_ALWAYS, False))
    entities: list[ButtonEntity] = []
    for eseeid, device in coordinator.data.items():
        # Waking only makes sense for a camera that sleeps on battery. The
        # cloud rarely reports that, so it is opt-in through the options.
        if device.has_battery or wake_always:
            entities.append(EzyLivWakeButton(coordinator, eseeid))
        for direction in ("up", "down", "left", "right"):
            entities.append(EzyLivPtzButton(coordinator, eseeid, direction))
    async_add_entities(entities)


class EzyLivButton(EzyLivEntity, ButtonEntity):
    """Base class for action buttons."""

    def __init__(self, coordinator: EzyLivCoordinator, eseeid: str, key: str, name: str) -> None:
        """Initialise the button."""
        super().__init__(coordinator, eseeid)
        self._attr_unique_id = f"{eseeid}_{key}"
        self._attr_name = name

    async def _run(self, func: Callable[..., object], *args: object) -> None:
        """Run a blocking kp2p call in the executor."""
        await self.hass.async_add_executor_job(func, *args)


class EzyLivWakeButton(EzyLivButton):
    """Send a wake-up request to a sleeping camera."""

    def __init__(self, coordinator: EzyLivCoordinator, eseeid: str) -> None:
        """Initialise the wake button."""
        super().__init__(coordinator, eseeid, "wake", "Wake up")

    async def async_press(self) -> None:
        """Trigger the wake-up."""
        await self._run(wake, self.eseeid)


class EzyLivPtzButton(EzyLivButton):
    """Nudge the camera in one direction."""

    def __init__(self, coordinator: EzyLivCoordinator, eseeid: str, direction: str) -> None:
        """Initialise the PTZ button."""
        super().__init__(coordinator, eseeid, f"ptz_{direction}", f"PTZ {direction}")
        self._direction = direction

    async def async_press(self) -> None:
        """Pulse the camera in this direction."""
        device = self.device
        await self._run(ptz_pulse, device.eseeid, device.login_hash, self._direction)


__all__: list[str] = ["EzyLivButton", "EzyLivPtzButton", "EzyLivWakeButton"]
