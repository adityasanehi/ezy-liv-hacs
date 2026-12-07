"""Config flow for the CP Plus EzyLiv integration.

Signing in is only the first step: the cloud reports every camera on the
account, and the user picks which ones to bring into Home Assistant. The same
picker is available later from the options flow so cameras can be added or
removed without re-authenticating.
"""

from __future__ import annotations

import logging
from typing import Any

import voluptuous as vol
from homeassistant.config_entries import ConfigFlow, ConfigFlowResult, OptionsFlow
from homeassistant.const import CONF_PASSWORD, CONF_USERNAME
from homeassistant.core import callback
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.selector import (
    BooleanSelector,
    NumberSelector,
    NumberSelectorConfig,
    NumberSelectorMode,
    SelectOptionDict,
    SelectSelector,
    SelectSelectorConfig,
    SelectSelectorMode,
    TextSelector,
    TextSelectorConfig,
    TextSelectorType,
)

from .api import (
    EseeDevice,
    EzyLivAuthError,
    EzyLivClient,
    EzyLivConnectionError,
    EzyLivError,
)
from .const import (
    CONF_DEVICES,
    CONF_GO2RTC_API,
    CONF_GO2RTC_RTSP,
    CONF_MODELS,
    CONF_STREAM_QUALITY,
    CONF_WAKE_ALWAYS,
    DEFAULT_GO2RTC_API,
    DEFAULT_GO2RTC_RTSP,
    DOMAIN,
)

_LOGGER = logging.getLogger(__name__)

USER_SCHEMA = vol.Schema(
    {
        vol.Required(CONF_USERNAME): TextSelector(
            TextSelectorConfig(type=TextSelectorType.TEXT, autocomplete="username")
        ),
        vol.Required(CONF_PASSWORD): TextSelector(
            TextSelectorConfig(type=TextSelectorType.PASSWORD, autocomplete="current-password")
        ),
    }
)

SETTINGS_SCHEMA = vol.Schema(
    {
        vol.Optional(CONF_GO2RTC_API, default=DEFAULT_GO2RTC_API): str,
        vol.Optional(CONF_GO2RTC_RTSP, default=DEFAULT_GO2RTC_RTSP): str,
        vol.Optional(CONF_STREAM_QUALITY, default=1): NumberSelector(
            NumberSelectorConfig(min=0, max=1, step=1, mode=NumberSelectorMode.BOX)
        ),
    }
)


def device_options(devices: list[EseeDevice]) -> list[SelectOptionDict]:
    """Build the picker options from a device list."""
    options: list[SelectOptionDict] = []
    for device in devices:
        label = f"{device.name} ({device.eseeid})"
        if not device.online:
            label += " - offline"
        options.append(SelectOptionDict(value=device.eseeid, label=label))
    return options


def device_schema(devices: list[EseeDevice], selected: list[str]) -> vol.Schema:
    """Return the multi-select schema for the given devices."""
    return vol.Schema(
        {
            vol.Required(CONF_DEVICES, default=selected): SelectSelector(
                SelectSelectorConfig(
                    options=device_options(devices),
                    multiple=True,
                    mode=SelectSelectorMode.LIST,
                )
            )
        }
    )


class EzyLivConfigFlow(ConfigFlow, domain=DOMAIN):
    """Sign in, discover cameras and let the user choose."""

    VERSION = 1

    def __init__(self) -> None:
        """Initialise flow state."""
        self._username: str = ""
        self._password: str = ""
        self._devices: list[EseeDevice] = []
        self._errors: dict[str, str] = {}

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Authenticate against the cloud."""
        if user_input is not None:
            client = EzyLivClient(
                async_get_clientsession(self.hass),
                user_input[CONF_USERNAME],
                user_input[CONF_PASSWORD],
            )
            try:
                await client.async_login()
                devices = await client.async_get_devices()
            except EzyLivAuthError:
                self._errors["base"] = "invalid_auth"
            except EzyLivConnectionError:
                self._errors["base"] = "cannot_connect"
            except EzyLivError as err:
                _LOGGER.debug("unexpected EzyLiv error: %s", err)
                self._errors["base"] = "unknown"
            else:
                if not devices:
                    self._errors["base"] = "no_devices"
                else:
                    self._username = user_input[CONF_USERNAME]
                    self._password = user_input[CONF_PASSWORD]
                    self._devices = devices
                    await self.async_set_unique_id(self._username.lower())
                    self._abort_if_unique_id_configured()
                    return await self.async_step_devices()

        return self.async_show_form(
            step_id="user", data_schema=USER_SCHEMA, errors=self._errors
        )

    async def async_step_devices(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Pick which cameras to add."""
        if user_input is not None:
            chosen = user_input.get(CONF_DEVICES) or []
            if not chosen:
                self._errors["base"] = "no_devices_selected"
            else:
                return self.async_create_entry(
                    title=f"CP Plus EzyLiv ({self._username})",
                    data={
                        CONF_USERNAME: self._username,
                        CONF_PASSWORD: self._password,
                    },
                    options={
                        CONF_DEVICES: chosen,
                        CONF_MODELS: {},
                        CONF_WAKE_ALWAYS: False,
                        CONF_GO2RTC_API: DEFAULT_GO2RTC_API,
                        CONF_GO2RTC_RTSP: DEFAULT_GO2RTC_RTSP,
                        CONF_STREAM_QUALITY: 1,
                    },
                )
        available = [device.eseeid for device in self._devices if device.online]
        return self.async_show_form(
            step_id="devices",
            data_schema=device_schema(self._devices, available),
            errors=self._errors,
            description_placeholders={"count": str(len(self._devices))},
        )

    @staticmethod
    @callback
    def async_get_options_flow(config_entry) -> OptionsFlow:
        """Return the options flow."""
        return EzyLivOptionsFlow()


class EzyLivOptionsFlow(OptionsFlow):
    """Add or remove cameras, label models and tune the stream."""

    def __init__(self) -> None:
        """Initialise flow state."""
        self._devices: list[EseeDevice] = []

    @staticmethod
    def model_key(device: EseeDevice) -> str:
        """Return the form key for one camera's model override."""
        return f"Model for {device.name} ({device.eseeid})"

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Show the camera picker, model labels and stream settings."""
        errors: dict[str, str] = {}
        if not self._devices:
            client = EzyLivClient(
                async_get_clientsession(self.hass),
                self.config_entry.data[CONF_USERNAME],
                self.config_entry.data[CONF_PASSWORD],
            )
            try:
                await client.async_login()
                self._devices = await client.async_get_devices()
            except EzyLivError as err:
                _LOGGER.warning("could not refresh the camera list: %s", err)
                errors["base"] = "cannot_connect"

        options = self.config_entry.options
        selected = options.get(CONF_DEVICES) or [device.eseeid for device in self._devices]
        models = dict(options.get(CONF_MODELS) or {})

        if user_input is not None:
            chosen = user_input.get(CONF_DEVICES) or []
            if not chosen:
                errors["base"] = "no_devices_selected"
            else:
                data = {
                    key: value
                    for key, value in user_input.items()
                    if not key.startswith("Model for ")
                }
                data[CONF_MODELS] = {
                    device.eseeid: str(user_input.get(self.model_key(device), "")).strip()
                    for device in self._devices
                    if str(user_input.get(self.model_key(device), "")).strip()
                }
                return self.async_create_entry(title="", data=data)

        schema = vol.Schema(
            {
                vol.Required(CONF_DEVICES, default=selected): SelectSelector(
                    SelectSelectorConfig(
                        options=device_options(self._devices),
                        multiple=True,
                        mode=SelectSelectorMode.LIST,
                    )
                ),
                vol.Optional(
                    CONF_WAKE_ALWAYS, default=bool(options.get(CONF_WAKE_ALWAYS, False))
                ): BooleanSelector(),
                vol.Optional(
                    CONF_GO2RTC_API, default=options.get(CONF_GO2RTC_API, DEFAULT_GO2RTC_API)
                ): str,
                vol.Optional(
                    CONF_GO2RTC_RTSP, default=options.get(CONF_GO2RTC_RTSP, DEFAULT_GO2RTC_RTSP)
                ): str,
                vol.Optional(
                    CONF_STREAM_QUALITY, default=options.get(CONF_STREAM_QUALITY, 1)
                ): NumberSelector(
                    NumberSelectorConfig(min=0, max=1, step=1, mode=NumberSelectorMode.BOX)
                ),
            }
        )
        for device in self._devices:
            schema = schema.extend(
                {
                    vol.Optional(
                        self.model_key(device), default=models.get(device.eseeid, "")
                    ): TextSelector(
                        TextSelectorConfig(type=TextSelectorType.TEXT)
                    )
                }
            )
        return self.async_show_form(
            step_id="init",
            data_schema=schema,
            errors=errors,
            description_placeholders={"count": str(len(self._devices))},
        )
