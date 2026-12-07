"""Constants for the CP Plus EzyLiv (EseeCloud / dvr163) integration."""

from __future__ import annotations

DOMAIN = "ezy_liv"

# Cloud entry point. The app also ships regional aliases (eu.eseecloud.com and
# friends) but openapi.dvr163.com answers for every account we have seen.
DEFAULT_OPENAPI = "https://openapi.dvr163.com"

# Tenant identifiers baked into the CP Plus EzyLiv build (not secrets - they
# identify the app to the vendor backend). From General.json > APPInfo in the
# 1.0.6 payload. CP Plus ships its own tenant: the generic eseecloud bundle
# "Wa5sQRJYB9Fq4eKlm74GvpF7" routes to a different user pool and login fails
# with error 3210 "User not exists".
APP_BUNDLE = "omgUpmkRd6kNdP4Qd3wQe3gU"
REAL_BUNDLE = "omgUpmkRd6kNdP4Qd3wQe3gU"

# MD5 salts used by the three signing schemes (libencrypt / JAEncrypter).
# The login salt is APPInfo.AppBundleConfusing (kESEncrypterDisturbStr) for this
# build; the generic eseecloud salt "Japass^2>.j" is rejected with 3006.
SIGN_KEY_LOGIN = "6RarLtXO6QEOXCCloDjJKy0Q"
SIGN_KEY_DEVICE = "8oi2j^d#98LIU23"  # DeviceApi signing

# Device password derivation salt (kESEncrypterDisturbStr in the binary).
CONNECT_CONFUSE = "JAE&.^F12"

DEFAULT_SCAN_INTERVAL = 60
DEFAULT_TIMEOUT = 15

# go2rtc, which ships inside Home Assistant Core and is used as the media
# server. Values match the defaults of the bundled go2rtc add-on/integration.
CONF_GO2RTC_API = "go2rtc_api"
CONF_GO2RTC_RTSP = "go2rtc_rtsp"
DEFAULT_GO2RTC_API = "http://127.0.0.1:11984"
DEFAULT_GO2RTC_RTSP = "rtsp://127.0.0.1:18554"

# Options
CONF_DEVICES = "devices"
CONF_MODELS = "models"  # {eseeid: "EZ-P31"} - the cloud does not report a model
CONF_WAKE_ALWAYS = "wake_always"
CONF_STREAM_QUALITY = "stream_quality"
STREAM_MAIN = "main"
STREAM_SUB = "sub"

ATTR_ESEEID = "eseeid"
ATTR_CHANNEL = "channel"
ATTR_DEVICE_STATE = "device_state"
