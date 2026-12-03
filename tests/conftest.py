"""Shared fixtures: a scriptable mDNS network on Home Assistant's Zeroconf."""

from __future__ import annotations

from collections.abc import Callable, Generator
from ipaddress import ip_address
import time
from typing import Any, ClassVar
from unittest.mock import AsyncMock, MagicMock, patch

from freezegun.api import FrozenDateTimeFactory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.service_info.zeroconf import ZeroconfServiceInfo
import pytest
from zeroconf import ServiceStateChange
from zeroconf._dns import DNSAddress, DNSService, DNSText
from zeroconf.asyncio import AsyncServiceInfo

from custom_components.airplay_sensor.const import (
    CONF_DEVICE_ID,
    CONF_IDENTIFIER,
    CONF_MODEL,
    CONF_NAME,
    CONF_SERVICE_NAME,
    DOMAIN,
    SERVICE_TYPE,
)

from .common import MockConfigEntry, async_fire_time_changed

_TYPE_A = 1
_TYPE_SRV = 33
_TYPE_TXT = 16
_CLASS_IN = 1

KITCHEN = f"Kitchen.{SERVICE_TYPE}"
KITCHEN_MAC = "aa:bb:cc:dd:ee:01"
KITCHEN_UID = "device:aabbccddee01"


def now_ms() -> float:
    """Test clock in milliseconds, controlled by freezegun."""
    return time.time() * 1000


def txt_bytes(properties: dict[str, str | None]) -> bytes:
    """Encode TXT RDATA."""
    out = bytearray()
    for key, value in properties.items():
        item = key.encode() if value is None else f"{key}={value}".encode()
        out += bytes([len(item)]) + item
    return bytes(out)


class FakeBrowser:
    """Stands in for zeroconf's AsyncServiceBrowser; records the handler."""

    instances: ClassVar[list[FakeBrowser]] = []

    def __init__(self, zc: Any, type_: str, handlers: list[Callable[..., None]]):
        self.zc = zc
        self.type_ = type_
        self.handlers = handlers
        self.cancelled = False
        FakeBrowser.instances.append(self)
        # Like zeroconf, report services already in the cache as Added.
        for name in sorted(
            txt[0].name
            for key in zc.cache.names()
            if key.endswith(SERVICE_TYPE.lower())
            and (txt := zc.cache.async_all_by_details(key, _TYPE_TXT, _CLASS_IN))
        ):
            for handler in handlers:
                handler(
                    zeroconf=zc,
                    service_type=type_,
                    name=name,
                    state_change=ServiceStateChange.Added,
                )

    async def async_cancel(self) -> None:
        self.cancelled = True


class FakeNetwork:
    """Put AirPlay records in the shared cache and fire browser events."""

    def __init__(self, hass: HomeAssistant, zc: MagicMock) -> None:
        self.hass = hass
        self.cache = zc.zeroconf.cache
        self.zc = zc.zeroconf

    @property
    def browsers(self) -> list[FakeBrowser]:
        return [b for b in FakeBrowser.instances if not b.cancelled]

    def _fire(self, name: str, change: ServiceStateChange) -> None:
        for browser in self.browsers:
            for handler in browser.handlers:
                handler(
                    zeroconf=self.zc,
                    service_type=SERVICE_TYPE,
                    name=name,
                    state_change=change,
                )

    def records(
        self,
        name: str,
        *,
        flags: str | None = "0x4",
        deviceid: str | None = KITCHEN_MAC,
        model: str | None = "AudioAccessory5,1",
        address: str | None = "192.168.1.20",
        ttl: int = 4500,
        address_ttl: int = 120,
        extra: dict[str, str | None] | None = None,
    ) -> list[Any]:
        props: dict[str, str | None] = {}
        if deviceid is not None:
            props["deviceid"] = deviceid
        if flags is not None:
            props["flags"] = flags
        if model is not None:
            props["model"] = model
        props.update(extra or {})
        created = now_ms()
        server = f"{name.split('.')[0].lower()}-host.local."
        records: list[Any] = [
            DNSText(name, _TYPE_TXT, _CLASS_IN, ttl, txt_bytes(props), created),
            DNSService(name, _TYPE_SRV, _CLASS_IN, ttl, 0, 0, 7000, server, created),
        ]
        if address is not None:
            packed = bytes(int(part) for part in address.split("."))
            records.append(
                DNSAddress(
                    server, _TYPE_A, _CLASS_IN, address_ttl, packed, created=created
                )
            )
        return records

    def advertise(
        self, name: str = KITCHEN, *, announce: bool = True, **kwargs: Any
    ) -> None:
        """Cache a (new or changed) advertisement and fire Added/Updated."""
        known = bool(self.cache.async_all_by_details(name, _TYPE_TXT, _CLASS_IN))
        records = self.records(name, **kwargs)
        self.cache.async_add_records(records)
        # Like zeroconf on a cache-flush answer (RFC 6762 10.2): superseded
        # records older than 1 s are re-stamped "created now, TTL 1 s" and
        # linger in the cache for one more second.
        self.cache.async_mark_unique_records_older_than_1s_to_expire(
            {(name, _TYPE_TXT, _CLASS_IN)}, records, now_ms()
        )
        if announce:
            self._fire(
                name, ServiceStateChange.Updated if known else ServiceStateChange.Added
            )

    def remove(self, name: str = KITCHEN) -> None:
        """A goodbye packet: records gone and the browser reports Removed."""
        for record in list(self.cache.async_entries_with_name(name)):
            self.cache.async_remove_records([record])
        self._fire(name, ServiceStateChange.Removed)

    def zeroconf_info(self, name: str = KITCHEN, **kwargs: Any) -> ZeroconfServiceInfo:
        props: dict[str, Any] = {"deviceid": KITCHEN_MAC, "flags": "0x4"}
        props.update(kwargs)
        props = {k: v for k, v in props.items() if v is not None}
        return ZeroconfServiceInfo(
            ip_address=ip_address("192.168.1.20"),
            ip_addresses=[ip_address("192.168.1.20")],
            hostname="kitchen-host.local.",
            name=name,
            port=7000,
            type=SERVICE_TYPE,
            properties=props,
        )


@pytest.fixture(autouse=True)
def auto_enable_custom_integrations(enable_custom_integrations: None) -> None:
    """Load custom_components/ in every test."""


@pytest.fixture
def network(
    hass: HomeAssistant, mock_async_zeroconf: MagicMock
) -> Generator[FakeNetwork]:
    """A deterministic mDNS world: real DNSCache, fake browser, frozen clock."""
    FakeBrowser.instances = []
    with (
        patch(
            "custom_components.airplay_sensor.discovery.AsyncServiceBrowser",
            FakeBrowser,
        ),
        patch(
            "custom_components.airplay_sensor.discovery.current_time_millis",
            now_ms,
        ),
        patch.object(AsyncServiceInfo, "async_request", AsyncMock(return_value=True)),
        patch("custom_components.airplay_sensor.config_flow.DISCOVERY_TIMEOUT", 0),
    ):
        yield FakeNetwork(hass, mock_async_zeroconf)


ENTITY_ID = "binary_sensor.kitchen_airplay_playing"


def kitchen_entry(**overrides: Any) -> MockConfigEntry:
    """A config entry for the Kitchen receiver, identified by device ID."""
    data = {
        CONF_IDENTIFIER: "Kitchen",
        CONF_NAME: "Kitchen",
        CONF_SERVICE_NAME: KITCHEN,
        CONF_DEVICE_ID: "aabbccddee01",
        CONF_MODEL: "AudioAccessory5,1",
    }
    data.update(overrides.pop("data", {}))
    return MockConfigEntry(
        domain=DOMAIN,
        title=overrides.pop("title", "Kitchen"),
        unique_id=overrides.pop("unique_id", KITCHEN_UID),
        data=data,
        **overrides,
    )


async def setup_entry(hass: HomeAssistant, entry: MockConfigEntry) -> None:
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)


async def settle(hass: HomeAssistant) -> None:
    await hass.async_block_till_done(wait_background_tasks=True)


async def advance(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, seconds: float
) -> None:
    """Move wall and loop time forward, firing due timers."""
    freezer.tick(seconds)
    async_fire_time_changed(hass)
    await settle(hass)
