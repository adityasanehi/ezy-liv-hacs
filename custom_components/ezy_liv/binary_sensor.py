"""Online state for CP Plus EzyLiv cameras."""

from __future__ import annotations

from homeassistant.components.binary_sensor import (
    BinarySensorDeviceClass,
    BinarySensorEntity,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .coordinator import EzyLivCoordinator
from .entity import EzyLivEntity


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    """Add one connectivity sensor per camera."""
    coordinator: EzyLivCoordinator = entry.runtime_data
    async_add_entities(
        EzyLivOnlineSensor(coordinator, eseeid) for eseeid in coordinator.data
    )


class EzyLivOnlineSensor(EzyLivEntity, BinarySensorEntity):
    """Cloud reported connectivity of a camera."""

    _attr_device_class = BinarySensorDeviceClass.CONNECTIVITY
    _attr_name = "Online"
    # Must stay available while the camera is offline, otherwise it could never
    # report "off" - it would just be "unavailable" like everything else.
    available_when_offline = True

    def __init__(self, coordinator: EzyLivCoordinator, eseeid: str) -> None:
        """Initialise the sensor."""
        super().__init__(coordinator, eseeid)
        self._attr_unique_id = f"{eseeid}_online"

    @property
    def is_on(self) -> bool:
        """Return True when the camera reports online."""
        return self.online
