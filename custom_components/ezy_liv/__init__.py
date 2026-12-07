"""The CP Plus EzyLiv integration."""

from __future__ import annotations

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_PASSWORD, CONF_USERNAME, Platform
from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .api import EzyLivClient
from .const import (
    CONF_GO2RTC_API,
    CONF_GO2RTC_RTSP,
    DEFAULT_GO2RTC_API,
    DEFAULT_GO2RTC_RTSP,
    DOMAIN,
)
from .coordinator import EzyLivCoordinator

PLATFORMS: list[Platform] = [
    Platform.BINARY_SENSOR,
    Platform.BUTTON,
    Platform.CAMERA,
    Platform.LIGHT,
    Platform.SENSOR,
]


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Set up EzyLiv from a config entry."""
    client = EzyLivClient(
        async_get_clientsession(hass),
        entry.data[CONF_USERNAME],
        entry.data[CONF_PASSWORD],
    )
    coordinator = EzyLivCoordinator(hass, entry, client)
    await coordinator.async_config_entry_first_refresh()

    entry.runtime_data = coordinator
    entry.async_on_unload(entry.add_update_listener(_async_update_listener))
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Unload a config entry and remove its go2rtc streams."""
    coordinator: EzyLivCoordinator = entry.runtime_data
    unloaded = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if unloaded:
        for stream in list(coordinator.streams.values()):
            await stream.async_unregister()
        coordinator.streams.clear()
    return unloaded


async def _async_update_listener(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Reload the entry when its options change."""
    await hass.config_entries.async_reload(entry.entry_id)


async def async_migrate_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Keep older entries working after schema changes."""
    return True


def go2rtc_settings(entry: ConfigEntry) -> tuple[str, str]:
    """Return the configured go2rtc API and RTSP endpoints."""
    return (
        entry.options.get(CONF_GO2RTC_API, DEFAULT_GO2RTC_API),
        entry.options.get(CONF_GO2RTC_RTSP, DEFAULT_GO2RTC_RTSP),
    )


__all__ = ["DOMAIN", "async_setup_entry", "async_unload_entry", "go2rtc_settings"]
