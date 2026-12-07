"""Cloud client for the EseeCloud / dvr163 backend used by CP Plus EzyLiv.

Protocol notes (reverse engineered from the iOS app `com.cpplusworld.ezyliv`
1.0.6, bundle `eseecloud`):

* Every request is protected by a per-request nonce fetched from
  ``GET /message/nonce?method=get`` which returns ``{"nonce", "request_id"}``.
* Login signs ``MD5(UPPER(nonce) + UPPER(user) + UPPER(request_id) + SALT)``
  with ``Japass^2>.j`` and posts form fields to ``/user/user``.
* After login the bearer token is sent as ``access_token`` and the device list
  is ``GET /device/device?method=list_v3``.
* ``DeviceApi`` endpoints sign the sorted ``key+value`` concatenation of all
  form fields with ``8oi2j^d#98LIU23``.

The device list returns the camera's own admin credential (``device_password``),
which is exactly what the kp2p handshake needs, so a cloud login is enough to
open the live stream using the cloud-issued credential alone.
"""

from __future__ import annotations

import hashlib
import json
import logging
import random
import string
from dataclasses import dataclass, field
from typing import Any

import aiohttp

from .const import (
    APP_BUNDLE,
    CONNECT_CONFUSE,
    DEFAULT_OPENAPI,
    DEFAULT_TIMEOUT,
    REAL_BUNDLE,
    SIGN_KEY_DEVICE,
    SIGN_KEY_LOGIN,
)

_LOGGER = logging.getLogger(__name__)


class EzyLivError(Exception):
    """Base error for the EzyLiv cloud API."""


class EzyLivAuthError(EzyLivError):
    """Raised when the account credentials are rejected."""


class EzyLivConnectionError(EzyLivError):
    """Raised when the cloud API cannot be reached."""


def md5_hex(value: str) -> str:
    """Return the lowercase hex MD5 of ``value``."""
    return hashlib.md5(value.encode("utf-8")).hexdigest()


def derive_device_password(eseeid: str, dev_key: str) -> str:
    """Derive a camera's admin password from its cloud ``devKey``.

    Mirrors ``kESEncrypter``: ``MD5(zfill(eseeid, 10) + devKey + "JAE&.^F12")``.
    """
    return md5_hex(f"{str(eseeid).zfill(10)}{dev_key}{CONNECT_CONFUSE}")


@dataclass(slots=True)
class EseeDevice:
    """A camera or NVR channel as reported by the cloud."""

    eseeid: str
    name: str
    dev_type: str = ""
    channel_count: int = 1
    username: str = "admin"
    password: str = ""
    dev_key: str = ""
    online: bool = False
    monopoly: int = 0
    tutk_id: str = ""
    raw: dict[str, Any] = field(default_factory=dict)

    @property
    def login_hash(self) -> str:
        """Return the kp2p admin login hash (32 hex characters)."""
        if self.password:
            return self.password
        if self.dev_key:
            return derive_device_password(self.eseeid, self.dev_key)
        return ""

    @property
    def reported_model(self) -> str:
        """Return the model string the cloud reports, if it is meaningful.

        CP Plus tenants return ``devisetype: 0`` for every camera, so this is
        usually empty and the user-supplied override or a generic label wins.
        """
        candidate = self.dev_type.strip()
        if candidate in ("", "0", "none", "null"):
            return ""
        return candidate

    @property
    def has_battery(self) -> bool:
        """Return True when the camera looks like a battery-powered unit.

        The cloud only exposes a handful of fields per model, so this checks
        the common battery keys and treats an explicit ``powerType`` as
        authoritative. Cameras that hide the information can still get the
        wake button through the integration option.
        """
        for key in ("battery", "batteryPower", "batteryLevel", "battery_percent"):
            value = self.raw.get(key)
            if isinstance(value, bool):
                return value
            try:
                if value is not None and int(value) > 0:
                    return True
            except (TypeError, ValueError):
                continue
        if str(self.raw.get("powerType", "")).lower() in ("battery", "solar", "battery_solar"):
            return True
        return bool(self.raw.get("isBattery")) or bool(self.raw.get("batteryPowered"))

    @property
    def channels(self) -> list[int]:
        """Return the channel indexes this device exposes."""
        return list(range(max(1, self.channel_count)))


def _pick(payload: dict[str, Any], *keys: str, default: Any = "") -> Any:
    """Return the first present, non-empty value among ``keys``."""
    for key in keys:
        value = payload.get(key)
        if value not in (None, "", []):
            return value
    return default


class EzyLivClient:
    """Minimal async client for the EseeCloud cloud API."""

    def __init__(
        self,
        session: aiohttp.ClientSession,
        username: str,
        password: str,
        base_url: str = DEFAULT_OPENAPI,
        timeout: int = DEFAULT_TIMEOUT,
    ) -> None:
        """Initialise the client."""
        self._session = session
        self._username = username
        self._password = password
        self._base_url = base_url.rstrip("/")
        self._timeout = aiohttp.ClientTimeout(total=timeout)
        self._token: str | None = None
        self._nonce_host = base_url.rstrip("/")

    # ------------------------------------------------------------------ HTTP

    async def _request(
        self,
        method: str,
        path: str,
        *,
        params: dict[str, Any] | None = None,
        data: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Perform one API call and return the decoded JSON body."""
        url = f"{self._base_url}{path}"
        try:
            async with self._session.request(
                method,
                url,
                params=params,
                data=data,
                timeout=self._timeout,
                headers={
                    "User-Agent": "okhttp/4.10.0",
                    "Accept": "application/json",
                    "Accept-Encoding": "identity",
                },
            ) as response:
                body = await response.text()
        except aiohttp.ClientError as err:
            raise EzyLivConnectionError(f"{method} {path} failed: {err}") from err
        except TimeoutError as err:
            raise EzyLivConnectionError(f"{method} {path} timed out") from err

        try:
            payload = json.loads(body)
        except ValueError as err:
            raise EzyLivError(f"{method} {path} returned non-JSON: {body[:160]}") from err
        if not isinstance(payload, dict):
            raise EzyLivError(f"{method} {path} returned unexpected JSON: {body[:160]}")
        return payload

    async def _nonce(self) -> tuple[str, str]:
        """Fetch a fresh nonce/request_id pair."""
        payload = await self._request("GET", "/message/nonce", params={"method": "get"})
        nonce = payload.get("nonce")
        request_id = payload.get("request_id")
        if not nonce or not request_id:
            raise EzyLivError(f"nonce endpoint returned {payload}")
        return str(nonce), str(request_id)

    def _sign_login(self, nonce: str, request_id: str) -> str:
        """Sign a login/device-info request (scheme 1)."""
        return md5_hex(
            f"{nonce.upper()}{self._username.upper()}{request_id.upper()}{SIGN_KEY_LOGIN}"
        )

    # ------------------------------------------------------------- endpoints

    async def async_login(self) -> str:
        """Authenticate and store the access token."""
        nonce, request_id = await self._nonce()
        verify = self._sign_login(nonce, request_id)
        payload = await self._request(
            "POST",
            "/user/user",
            params={
                "app_bundle": APP_BUNDLE,
                "request_id": request_id,
                "verify": verify,
            },
            data={
                "method": "login_v2",
                "user": self._username,
                "password": md5_hex(self._password),
                "real_bundle": REAL_BUNDLE,
                "phone_imei": "HA-" + "".join(random.choices(string.hexdigits, k=10)),
                "phone_type": "HomeAssistant",
            },
        )
        token = payload.get("access_token") or payload.get("token")
        if not token:
            error = payload.get("error_description") or payload.get("msg") or payload
            raise EzyLivAuthError(f"login rejected: {error}")
        self._token = str(token)
        _LOGGER.debug("EzyLiv login succeeded for %s", self._username)
        return self._token

    async def async_get_devices(self) -> list[EseeDevice]:
        """Return every device bound to the account."""
        if not self._token:
            await self.async_login()
        payload = await self._request(
            "GET",
            "/device/device",
            params={"access_token": self._token, "method": "list_v3"},
        )
        if payload.get("error"):
            raise EzyLivAuthError(
                f"device list rejected: {payload.get('error_description') or payload}"
            )
        rows = payload.get("list") or payload.get("data") or []
        if isinstance(rows, dict):
            rows = rows.get("list") or []
        return [self._parse_device(row) for row in rows if isinstance(row, dict)]

    def _parse_device(self, row: dict[str, Any]) -> EseeDevice:
        """Normalise one cloud device row.

        The cloud returns the camera credential in ``device_password``. On CP
        Plus tenants that value is the six character ``devKey``, from which the
        32 hex admin hash is derived; some accounts return the hash directly.
        """
        eseeid = str(_pick(row, "eseeid", "eseeId", "id"))
        try:
            channel_count = int(_pick(row, "maxChannel", "max_channel", "channel", default=1) or 1)
        except (TypeError, ValueError):
            channel_count = 1
        try:
            monopoly = int(_pick(row, "monopoly", default=0) or 0)
        except (TypeError, ValueError):
            monopoly = 0

        secret = str(_pick(row, "device_password", "devicePassword", "password"))
        dev_key = str(_pick(row, "devKey", "dev_key", "deviceKey"))
        password = ""
        if secret:
            if len(secret) >= 32:
                password = secret
            else:
                dev_key = dev_key or secret

        return EseeDevice(
            eseeid=eseeid,
            name=str(_pick(row, "nickname", "deviceName", "name", default=eseeid)),
            dev_type=str(_pick(row, "devType", "devicetype", "type")),
            channel_count=channel_count,
            username=str(_pick(row, "device_user", "deviceUser", "username", default="admin")),
            password=password,
            dev_key=dev_key,
            online=bool(int(_pick(row, "status", "online", default=0) or 0)),
            monopoly=monopoly,
            tutk_id=str(_pick(row, "tutkid", "tutkId")),
            raw=row,
        )

    async def async_get_device_state(self, eseeids: list[str]) -> dict[str, dict[str, Any]]:
        """Return ``{eseeid: state}`` using the signed DeviceApi endpoint."""
        if not self._token:
            await self.async_login()
        if not eseeids:
            return {}
        form: dict[str, str] = {
            "appBundle": APP_BUNDLE,
            "accessToken": str(self._token),
            "eseeids": json.dumps(eseeids),
        }
        concat = "".join(key + form[key] for key in sorted(form))
        form["sign"] = md5_hex(concat + SIGN_KEY_DEVICE)
        payload = await self._request(
            "POST", "/NewAppApi/DeviceApi/getDeviceState", data=form
        )
        rows = payload.get("data") or {}
        if isinstance(rows, dict):
            rows = rows.get("list") or []
        return {str(row.get("eseeid")): row for row in rows if isinstance(row, dict)}
