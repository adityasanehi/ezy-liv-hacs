"""Shared entity helpers for the CP Plus EzyLiv integration."""

from __future__ import annotations

from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .api import EseeDevice
from .const import DOMAIN
from .coordinator import EzyLivCoordinator


class EzyLivEntity(CoordinatorEntity[EzyLivCoordinator]):
    """Base entity bound to one camera channel."""

    _attr_has_entity_name = True

    def __init__(
        self, coordinator: EzyLivCoordinator, eseeid: str, channel: int = 0
    ) -> None:
        """Initialise the entity."""
        super().__init__(coordinator)
        self.eseeid = eseeid
        self.channel = channel

    @property
    def device(self) -> EseeDevice:
        """Return the current device record."""
        return self.coordinator.data[self.eseeid]

    @property
    def device_info(self) -> DeviceInfo:
        """Describe the camera in the device registry."""
        device = self.device
        return DeviceInfo(
            identifiers={(DOMAIN, device.eseeid)},
            name=device.name,
            manufacturer="CP Plus",
            model=device.dev_type or "EzyLiv camera",
            serial_number=device.eseeid,
        )

    @property
    def available(self) -> bool:
        """Return True while the camera is reachable."""
        return super().available and self.eseeid in self.coordinator.data

    @property
    def online(self) -> bool:
        """Return the cloud reported online state."""
        return bool(self.device.online)
