"""Shared entity helpers for the CP Plus EzyLiv integration."""

from __future__ import annotations

from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .api import EseeDevice
from .const import DOMAIN
from .coordinator import EzyLivCoordinator


class EzyLivEntity(CoordinatorEntity[EzyLivCoordinator]):
    """Base entity bound to one camera channel.

    Entities whose purpose is to *act* on the camera (live view, spotlight,
    PTZ, wake) become ``unavailable`` as soon as the cloud reports the camera
    offline, because there is nothing to talk to. Entities that *report* state
    (the online sensor, battery, signal, last seen) set
    ``available_when_offline`` so the last known values stay readable - in
    particular the online sensor must stay available, otherwise it could never
    show "off" instead of "unavailable".
    """

    _attr_has_entity_name = True
    available_when_offline: bool = False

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
        """Return False when the camera is gone or reported offline."""
        if not super().available or self.eseeid not in self.coordinator.data:
            return False
        return self.available_when_offline or self.device.online

    @property
    def online(self) -> bool:
        """Return the cloud reported online state."""
        return bool(self.device.online)
