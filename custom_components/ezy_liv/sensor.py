"""Sensors for the CP Plus EzyLiv integration."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import PERCENTAGE
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .coordinator import EzyLivCoordinator
from .entity import EzyLivEntity


def _int_or_none(value: Any) -> int | None:
    """Coerce a cloud value to int, returning None when unusable."""
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _timestamp(value: Any) -> datetime | None:
    """Coerce an epoch value reported by the cloud to an aware datetime."""
    seconds = _int_or_none(value)
    if seconds is None or seconds <= 0:
        return None
    return datetime.fromtimestamp(seconds, tz=UTC)


@dataclass(frozen=True, kw_only=True)
class EzyLivSensorDescription(SensorEntityDescription):
    """Describe one cloud reported value."""

    value_fn: Callable[[dict[str, Any]], Any]


SENSORS: tuple[EzyLivSensorDescription, ...] = (
    EzyLivSensorDescription(
        key="battery",
        name="Battery",
        device_class=SensorDeviceClass.BATTERY,
        native_unit_of_measurement=PERCENTAGE,
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda raw: _int_or_none(raw.get("battery", raw.get("batteryPower"))),
    ),
    EzyLivSensorDescription(
        key="signal",
        name="Signal",
        icon="mdi:wifi",
        native_unit_of_measurement=PERCENTAGE,
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda raw: _int_or_none(raw.get("signal", raw.get("wifiSignal"))),
    ),
    EzyLivSensorDescription(
        key="last_seen",
        name="Last seen",
        device_class=SensorDeviceClass.TIMESTAMP,
        value_fn=lambda raw: _timestamp(raw.get("lastTime") or raw.get("last_time")),
    ),
)


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    """Add sensors for every camera."""
    coordinator: EzyLivCoordinator = entry.runtime_data
    entities = []
    for eseeid, device in coordinator.data.items():
        for description in SENSORS:
            # Only create a sensor when the cloud actually reports the value.
            if description.value_fn(device.raw) is not None:
                entities.append(EzyLivSensor(coordinator, eseeid, description))
    async_add_entities(entities)


class EzyLivSensor(EzyLivEntity, SensorEntity):
    """One value reported by the camera through the cloud."""

    entity_description: EzyLivSensorDescription
    # Keep the last known battery/signal/time readable while the camera sleeps.
    available_when_offline = True

    def __init__(
        self,
        coordinator: EzyLivCoordinator,
        eseeid: str,
        description: EzyLivSensorDescription,
    ) -> None:
        """Initialise the sensor."""
        super().__init__(coordinator, eseeid)
        self.entity_description = description
        self._attr_unique_id = f"{eseeid}_{description.key}"

    @property
    def native_value(self) -> Any:
        """Return the sensor value."""
        return self.entity_description.value_fn(self.device.raw)
