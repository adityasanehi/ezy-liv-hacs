"""NGW rendezvous lookup for the EseeCloud / JUAN ``kp2p`` network.

The NGW host is plain HTTP (port 80, no TLS) and needs no account: an EseeID is
enough to be handed a relay address plus the session tokens used by the media
channel.

Signature (``link_ngw_sign4app``) verified against live traffic::

    query = UPPER("ch_count=..&extconv=..&id=..&r=..&timestamp=..")
    sign1 = MD5(query)
    offset = timestamp % 10
    length = (timestamp // 10) % 10 + 1
    sign  = MD5(sign1[offset:offset+length] + "9an-ngw$app&*" + str(timestamp))
"""

from __future__ import annotations

import hashlib
import http.client
import json
import random
import time
from typing import Any

NGW_HOSTS = ("ngw-cli-4.dvr163.com", "ngw-cli-3.dvr163.com", "ngw-cli-9.dvr163.com")
NGW_SALT = "9an-ngw$app&*"
DEFAULT_CHANNELS = 4
DEFAULT_EXTCONV = 3


class NgwError(RuntimeError):
    """Raised when no NGW host answers."""


def md5_hex(value: str) -> str:
    """Return the lowercase hex MD5 of ``value``."""
    return hashlib.md5(value.encode("utf-8")).hexdigest()


def sign(eseeid: str, ch_count: int, extconv: int, rand: int, timestamp: int) -> str:
    """Compute the ``sign`` query parameter for a rendezvous request."""
    query = (
        f"ch_count={ch_count}&extconv={extconv}&id={eseeid}&r={rand}&timestamp={timestamp}"
    ).upper()
    sign1 = md5_hex(query)
    offset = timestamp % 10
    length = (timestamp // 10) % 10 + 1
    return md5_hex(f"{sign1[offset : offset + length]}{NGW_SALT}{timestamp}")


def get_rendezvous(
    eseeid: str,
    ch_count: int = DEFAULT_CHANNELS,
    extconv: int = DEFAULT_EXTCONV,
    timeout: float = 10.0,
) -> dict[str, Any]:
    """Return the rendezvous payload for ``eseeid``.

    The result contains ``ipv4``/``tcpport`` (control relay), ``apconv``,
    ``amconv`` and ``sid`` - the tokens needed to open the media channel.
    """
    timestamp = int(time.time())
    rand = random.randint(10_000_000, 99_999_999)
    path = (
        f"/address/clientV2?id={eseeid}&ch_count={ch_count}"
        f"&extconv={extconv}&timestamp={timestamp}"
        f"&sign={sign(eseeid, ch_count, extconv, rand, timestamp)}&r={rand}"
    )
    last_error: Exception | None = None
    for host in NGW_HOSTS:
        try:
            connection = http.client.HTTPConnection(host, 80, timeout=timeout)
            connection.request(
                "GET",
                path,
                headers={"User-Agent": "KP2P", "Accept": "*/*", "Connection": "close"},
            )
            response = connection.getresponse()
            body = response.read().decode("utf-8", "replace")
            connection.close()
            if response.status != 200:
                last_error = NgwError(f"{host} HTTP {response.status}: {body[:160]}")
                continue
            payload = json.loads(body)
            if payload.get("error"):
                # Semantic refusal (unknown device, offline, ...) - other hosts
                # would answer the same, so surface it instead of retrying.
                raise NgwError(
                    f"{payload.get('message') or 'NGW error'} (code {payload.get('error')})"
                )
            if "ipv4" not in payload:
                last_error = NgwError(f"{host} returned {body[:160]}")
                continue
            return payload
        except (OSError, ValueError) as err:
            last_error = err
    raise NgwError(f"no NGW host answered: {last_error}")
