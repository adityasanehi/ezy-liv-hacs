"""Spotlight control over the kp2p control channel."""

from __future__ import annotations

from typing import Any, ClassVar

from homeassistant.components.light import ColorMode, LightEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .coordinator import EzyLivCoordinator
from .entity import EzyLivEntity
from .kp2p.session import ControlSession


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    """Add a spotlight entity per camera that advertises one."""
    coordinator: EzyLivCoordinator = entry.runtime_data
    async_add_entities(
        EzyLivSpotlight(coordinator, eseeid) for eseeid in coordinator.data
    )


class EzyLivSpotlight(EzyLivEntity, LightEntity):
    """The camera's white light / floodlight."""

    _attr_name = "Spotlight"
    _attr_color_mode = ColorMode.ONOFF
    _attr_supported_color_modes: ClassVar[set[ColorMode]] = {ColorMode.ONOFF}

    def __init__(self, coordinator: EzyLivCoordinator, eseeid: str) -> None:
        """Initialise the light."""
        super().__init__(coordinator, eseeid)
        self._attr_unique_id = f"{eseeid}_spotlight"
        self._is_on = False

    @property
    def is_on(self) -> bool:
        """Return the last commanded state."""
        return self._is_on

    async def async_turn_on(self, **kwargs: Any) -> None:
        """Turn the spotlight on."""
        await self._apply(True)

    async def async_turn_off(self, **kwargs: Any) -> None:
        """Turn the spotlight off."""
        await self._apply(False)

    async def _apply(self, on: bool) -> None:
        """Send the command in an executor and remember the state."""
        device = self.device
        await self.hass.async_add_executor_job(
            self._send, device.eseeid, device.login_hash, on
        )
        self._is_on = on
        self.async_write_ha_state()

    @staticmethod
    def _send(eseeid: str, login_hash: str, on: bool) -> None:
        """Blocking kp2p call."""
        with ControlSession(eseeid, login_hash) as session:
            session.set_light(on)
