"""Shared browser lifecycle: reference counting, linger, shutdown."""

from __future__ import annotations

from unittest.mock import patch

from freezegun.api import FrozenDateTimeFactory
from homeassistant.const import EVENT_HOMEASSISTANT_STOP
from homeassistant.core import HomeAssistant
import pytest

from custom_components.airplay_sensor.const import DISCOVERY_LINGER
from custom_components.airplay_sensor.discovery import (
    async_discover,
    async_get_browser,
)

from .conftest import FakeNetwork, advance, kitchen_entry, settle, setup_entry


async def test_discover_returns_current_receivers(
    hass: HomeAssistant, network: FakeNetwork
) -> None:
    network.advertise()
    receivers = await async_discover(hass, 0)
    assert [r.name for r in receivers] == ["Kitchen"]


async def test_linger_then_stop(
    hass: HomeAssistant, network: FakeNetwork, freezer: FrozenDateTimeFactory
) -> None:
    await async_discover(hass, 0)
    browser = async_get_browser(hass)
    assert browser.running
    await advance(hass, freezer, DISCOVERY_LINGER - 1)
    assert browser.running
    await advance(hass, freezer, 2)
    assert not browser.running
    assert network.browsers == []


async def test_entry_setup_during_linger_reuses_browser(
    hass: HomeAssistant, network: FakeNetwork, freezer: FrozenDateTimeFactory
) -> None:
    network.advertise(flags="0x800")
    await async_discover(hass, 0)
    await setup_entry(hass, kitchen_entry())
    await advance(hass, freezer, DISCOVERY_LINGER + 1)
    assert async_get_browser(hass).running
    assert len(network.browsers) == 1


async def test_discover_waits_only_on_cold_start(
    hass: HomeAssistant, network: FakeNetwork, freezer: FrozenDateTimeFactory
) -> None:
    slept: list[float] = []

    async def fake_sleep(delay: float) -> None:
        slept.append(delay)

    with patch("custom_components.airplay_sensor.discovery.asyncio.sleep", fake_sleep):
        await async_discover(hass, 4)
        assert slept == [pytest.approx(4, abs=0.1)]
        freezer.tick(10)
        with patch(
            "custom_components.airplay_sensor.discovery.time.monotonic",
            return_value=async_get_browser(hass).stats.started_monotonic + 10,  # type: ignore[operator]
        ):
            await async_discover(hass, 4)
    assert len(slept) == 1


async def test_shutdown_stops_browser(
    hass: HomeAssistant, network: FakeNetwork
) -> None:
    network.advertise(flags="0x4")
    await setup_entry(hass, kitchen_entry())
    browser = async_get_browser(hass)
    hass.bus.async_fire(EVENT_HOMEASSISTANT_STOP)
    await settle(hass)
    assert not browser.running
    # No "unavailable" written on the way down.
    assert hass.states.get("binary_sensor.kitchen_airplay_playing").state == "off"  # type: ignore[union-attr]
    assert browser.uptime == 0
    assert network.browsers == []


async def test_start_failure_is_clean(
    hass: HomeAssistant, network: FakeNetwork
) -> None:
    browser = async_get_browser(hass)
    with (
        patch(
            "custom_components.airplay_sensor.discovery.AsyncServiceBrowser",
            side_effect=OSError("no multicast"),
        ),
        pytest.raises(OSError, match="no multicast"),
    ):
        await browser.async_acquire()
    assert not browser.running
    assert browser._users == 0
    # A later attempt succeeds.
    await browser.async_acquire()
    assert browser.running
    await browser.async_release()
    assert not browser.running


async def test_events_after_stop_are_ignored(
    hass: HomeAssistant, network: FakeNetwork
) -> None:
    browser = async_get_browser(hass)
    await browser.async_acquire()
    fake = network.browsers[0]
    await browser.async_release()
    network.cache.async_add_records(network.records("Kitchen._airplay._tcp.local."))
    from zeroconf import ServiceStateChange

    fake.handlers[0](
        zeroconf=network.zc,
        service_type="_airplay._tcp.local.",
        name="Kitchen._airplay._tcp.local.",
        state_change=ServiceStateChange.Added,
    )
    assert browser.receivers == {}
