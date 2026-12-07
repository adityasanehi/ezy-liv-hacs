"""Coordinator for the CP Plus EzyLiv integration."""

from __future__ import annotations

import logging
from datetime import timedelta
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .api import EseeDevice, EzyLivClient, EzyLivError
from .const import CONF_DEVICES, DEFAULT_SCAN_INTERVAL, DOMAIN
from .go2rtc import Go2RtcStream

_LOGGER = logging.getLogger(__name__)

type EzyLivConfigEntry = ConfigEntry[EzyLivCoordinator]


class EzyLivCoordinator(DataUpdateCoordinator[dict[str, EseeDevice]]):
    """Poll the account device list and online state."""

    config_entry: EzyLivConfigEntry

    def __init__(
        self,
        hass: HomeAssistant,
        entry: EzyLivConfigEntry,
        client: EzyLivClient,
        scan_interval: int = DEFAULT_SCAN_INTERVAL,
    ) -> None:
        """Initialise the coordinator."""
        super().__init__(
            hass,
            _LOGGER,
            name=DOMAIN,
            config_entry=entry,
            update_interval=timedelta(seconds=scan_interval),
        )
        self.client = client
        self.streams: dict[str, Go2RtcStream] = {}

    async def _async_update_data(self) -> dict[str, EseeDevice]:
        """Fetch devices and merge the online state."""
        try:
            devices = await self.client.async_get_devices()
            selected = self.config_entry.options.get(CONF_DEVICES)
            if selected:
                known = {device.eseeid for device in devices}
                missing = [eseeid for eseeid in selected if eseeid not in known]
                if missing:
                    _LOGGER.warning(
                        "cameras %s are no longer on the account and were skipped", missing
                    )
                devices = [device for device in devices if device.eseeid in set(selected)]
            states = await self.client.async_get_device_state(
                [device.eseeid for device in devices]
            )
        except EzyLivError as err:
            raise UpdateFailed(str(err)) from err

        merged: dict[str, EseeDevice] = {}
        for device in devices:
            state: dict[str, Any] = states.get(device.eseeid, {})
            if state:
                device.online = str(state.get("status", int(device.online))) == "1"
                device.raw = {**device.raw, **state}
            merged[device.eseeid] = device
        return merged
