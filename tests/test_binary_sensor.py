"""Sensor state driven by advertisements, expiry, and recovery."""

from __future__ import annotations

import logging
from unittest.mock import AsyncMock, patch

from freezegun.api import FrozenDateTimeFactory
from homeassistant.config_entries import ConfigEntryState
from homeassistant.const import STATE_OFF, STATE_ON, STATE_UNAVAILABLE
from homeassistant.core import HomeAssistant, State
from homeassistant.helpers import device_registry as dr, entity_registry as er
import pytest
from zeroconf.asyncio import AsyncServiceInfo

from custom_components.airplay_sensor.const import CONF_DEVICE_ID, DOMAIN
from custom_components.airplay_sensor.discovery import DATA_BROWSER

from .common import MockConfigEntry, mock_restore_cache
from .conftest import (
    ENTITY_ID,
    KITCHEN,
    KITCHEN_UID,
    FakeNetwork,
    advance,
    kitchen_entry,
    settle,
    setup_entry,
)

DEN = f"Den.{KITCHEN.split('.', 1)[1]}"


def state(hass: HomeAssistant) -> str:
    current = hass.states.get(ENTITY_ID)
    assert current is not None
    return current.state


async def test_entity_naming_and_device(
    hass: HomeAssistant, network: FakeNetwork
) -> None:
    network.advertise()
    entry = kitchen_entry()
    await setup_entry(hass, entry)

    entity = er.async_get(hass).async_get(ENTITY_ID)
    assert entity is not None
    assert entity.unique_id == f"{KITCHEN_UID}_playing"
    assert entity.translation_key == "airplay_playing"
    current = hass.states.get(ENTITY_ID)
    assert current is not None
    assert current.attributes["friendly_name"] == "Kitchen AirPlay playing"

    devices = dr.async_entries_for_config_entry(dr.async_get(hass), entry.entry_id)
    assert len(devices) == 1
    device = devices[0]
    assert device.identifiers == {(DOMAIN, KITCHEN_UID)}
    assert device.name == "Kitchen"
    assert device.model == "AudioAccessory5,1"


@pytest.mark.parametrize(
    ("flags", "expected"),
    [
        ("0x4", STATE_OFF),
        ("0x800", STATE_ON),
        ("0x20000", STATE_ON),
        ("0x20800", STATE_ON),
        ("0x1000", STATE_OFF),
    ],
)
async def test_flags_to_state(
    hass: HomeAssistant, network: FakeNetwork, flags: str, expected: str
) -> None:
    network.advertise(flags=flags)
    await setup_entry(hass, kitchen_entry())
    assert state(hass) == expected


async def test_startup_without_confirmed_state_ignores_restore(
    hass: HomeAssistant, network: FakeNetwork
) -> None:
    """An old "on" is never restored: unavailable until really seen."""
    mock_restore_cache(hass, [State(ENTITY_ID, STATE_ON)])
    await setup_entry(hass, kitchen_entry())
    assert state(hass) == STATE_UNAVAILABLE

    network.advertise(flags="0x4")
    await settle(hass)
    assert state(hass) == STATE_OFF


async def test_session_lifecycle_is_pushed(
    hass: HomeAssistant, network: FakeNetwork
) -> None:
    """idle -> connect/play -> pause (still on) -> disconnect -> idle."""
    network.advertise(flags="0x4")
    await setup_entry(hass, kitchen_entry())
    assert state(hass) == STATE_OFF

    changes: list[str] = []
    hass.bus.async_listen(
        "state_changed",
        lambda event: changes.append(event.data["new_state"].state)
        if event.data["entity_id"] == ENTITY_ID
        else None,
    )

    network.advertise(flags="0x20804")
    await settle(hass)
    assert state(hass) == STATE_ON

    # Unchanged flags re-announced: no new state written.
    network.advertise(flags="0x20804")
    await settle(hass)

    network.advertise(flags="0x4")
    await settle(hass)
    assert state(hass) == STATE_OFF
    assert changes == [STATE_ON, STATE_OFF]


async def test_entity_does_not_poll(hass: HomeAssistant, network: FakeNetwork) -> None:
    network.advertise()
    await setup_entry(hass, kitchen_entry())
    entity = hass.data["entity_components"]["binary_sensor"].get_entity(ENTITY_ID)
    assert entity is not None
    assert entity.should_poll is False


async def test_malformed_flags_unavailable_then_recover(
    hass: HomeAssistant, network: FakeNetwork
) -> None:
    network.advertise(flags="0x800")
    await setup_entry(hass, kitchen_entry())
    assert state(hass) == STATE_ON

    network.advertise(flags="not-hex")
    await settle(hass)
    assert state(hass) == STATE_UNAVAILABLE

    network.advertise(flags=None)
    await settle(hass)
    assert state(hass) == STATE_UNAVAILABLE

    network.advertise(flags="0x4")
    await settle(hass)
    assert state(hass) == STATE_OFF


async def test_goodbye_then_recovery(hass: HomeAssistant, network: FakeNetwork) -> None:
    network.advertise(flags="0x800")
    await setup_entry(hass, kitchen_entry())
    assert state(hass) == STATE_ON

    network.remove()
    await settle(hass)
    assert state(hass) == STATE_UNAVAILABLE

    network.advertise(flags="0x4")
    await settle(hass)
    assert state(hass) == STATE_OFF


async def test_record_expiry_without_goodbye(
    hass: HomeAssistant, network: FakeNetwork, freezer: FrozenDateTimeFactory
) -> None:
    """Power loss: no goodbye, the TXT record just lapses."""
    network.advertise(flags="0x800", ttl=120)
    await setup_entry(hass, kitchen_entry())
    assert state(hass) == STATE_ON

    await advance(hass, freezer, 100)
    assert state(hass) == STATE_ON  # unchanged flags remain valid

    await advance(hass, freezer, 21)
    assert state(hass) == STATE_UNAVAILABLE
    assert hass.data[DATA_BROWSER].stats.expirations == 1

    network.advertise(flags="0x4", ttl=120)
    await settle(hass)
    assert state(hass) == STATE_OFF


async def test_silent_record_renewal_keeps_state(
    hass: HomeAssistant,
    network: FakeNetwork,
    freezer: FrozenDateTimeFactory,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """A renewed TXT record with unchanged flags fires no browser event."""
    network.advertise(flags="0x800", ttl=120)
    await setup_entry(hass, kitchen_entry())

    network.advertise(DEN, deviceid="aa:bb:cc:dd:ee:02", ttl=4500)
    await advance(hass, freezer, 100)
    network.advertise(flags="0x800", ttl=120, announce=False)

    caplog.set_level(logging.DEBUG, logger="custom_components.airplay_sensor")
    await advance(hass, freezer, 30)  # past the first record's expiry
    assert state(hass) == STATE_ON
    # Only the receiver whose record was due is mentioned.
    assert "Kitchen: announcement renewed in the background" in caplog.text
    assert "Den: announcement" not in caplog.text

    await advance(hass, freezer, 91)  # past the renewed record's expiry
    assert state(hass) == STATE_UNAVAILABLE


async def test_short_address_ttl_does_not_affect_availability(
    hass: HomeAssistant, network: FakeNetwork, freezer: FrozenDateTimeFactory
) -> None:
    network.advertise(flags="0x800", address_ttl=10)
    await setup_entry(hass, kitchen_entry())
    await advance(hass, freezer, 600)
    assert state(hass) == STATE_ON


async def test_dhcp_change_and_rename_keep_identity(
    hass: HomeAssistant, network: FakeNetwork
) -> None:
    network.advertise(flags="0x4", address="192.168.1.20")
    await setup_entry(hass, kitchen_entry())

    network.advertise(flags="0x800", address="192.168.1.99")
    await settle(hass)
    assert state(hass) == STATE_ON

    # Renamed in the Home app: new service name, same advertised device ID.
    network.remove()
    network.advertise(DEN, flags="0x800")
    await settle(hass)
    assert state(hass) == STATE_ON
    assert len(hass.states.async_entity_ids("binary_sensor")) == 1
    monitor = hass.config_entries.async_entries(DOMAIN)[0].runtime_data
    assert monitor._explain().endswith(", advertised as Den")
    network.advertise(DEN, flags="oops")
    await settle(hass)
    assert (
        monitor._explain()
        == "unavailable, flags 'oops' (unreadable), advertised as Den"
    )


async def test_other_receivers_are_independent(
    hass: HomeAssistant, network: FakeNetwork
) -> None:
    """Grouped playback: each receiver reports for itself."""
    network.advertise(flags="0x4")
    network.advertise(DEN, flags="0x800", deviceid="aa:bb:cc:dd:ee:02")
    await setup_entry(hass, kitchen_entry())
    assert state(hass) == STATE_OFF

    network.remove(DEN)
    await settle(hass)
    assert state(hass) == STATE_OFF


async def test_service_name_identity(hass: HomeAssistant, network: FakeNetwork) -> None:
    """Receivers without a device ID are followed by full service name."""
    uid = f"service:{KITCHEN.lower()}"
    network.advertise(flags="0x800", deviceid=None)
    await setup_entry(hass, kitchen_entry(unique_id=uid, data={CONF_DEVICE_ID: None}))
    assert state(hass) == STATE_ON
    entity = er.async_get(hass).async_get(ENTITY_ID)
    assert entity is not None
    assert entity.unique_id == f"{uid}_playing"


async def test_duplicate_adverts_prefer_interpretable_flags(
    hass: HomeAssistant, network: FakeNetwork
) -> None:
    network.advertise(flags="0x800")
    network.advertise(DEN, flags="oops")  # same device ID, unreadable flags
    await setup_entry(hass, kitchen_entry())
    assert state(hass) == STATE_ON


async def test_resolve_failure_uses_cache(
    hass: HomeAssistant, network: FakeNetwork
) -> None:
    with patch.object(
        AsyncServiceInfo, "async_request", AsyncMock(side_effect=OSError)
    ):
        network.advertise(flags="0x800")
        await setup_entry(hass, kitchen_entry())
    assert state(hass) == STATE_ON
    assert hass.data[DATA_BROWSER].stats.resolve_failures == 1


async def test_unload_releases_only_our_resources(
    hass: HomeAssistant, network: FakeNetwork, mock_async_zeroconf: AsyncMock
) -> None:
    network.advertise(flags="0x800")
    first = kitchen_entry()
    second = kitchen_entry(
        unique_id="device:aabbccddee02", title="Den", data={CONF_DEVICE_ID: "x"}
    )
    await setup_entry(hass, first)
    await setup_entry(hass, second)
    assert len(network.browsers) == 1  # one shared browser

    assert await hass.config_entries.async_unload(first.entry_id)
    await settle(hass)
    assert first.state is ConfigEntryState.NOT_LOADED
    assert len(network.browsers) == 1

    assert await hass.config_entries.async_unload(second.entry_id)
    await settle(hass)
    assert network.browsers == []
    browser = hass.data[DATA_BROWSER]
    assert not browser.running
    assert browser.receivers == {}
    mock_async_zeroconf.async_close.assert_not_called()
    assert state(hass) == STATE_UNAVAILABLE


async def test_reload_reports_current_state(
    hass: HomeAssistant, network: FakeNetwork
) -> None:
    network.advertise(flags="0x800")
    entry = kitchen_entry()
    await setup_entry(hass, entry)
    assert await hass.config_entries.async_reload(entry.entry_id)
    await settle(hass)
    assert entry.state is ConfigEntryState.LOADED
    assert state(hass) == STATE_ON
    assert len(network.browsers) == 1


async def test_removed_while_resolving(
    hass: HomeAssistant, network: FakeNetwork
) -> None:
    await setup_entry(hass, kitchen_entry())
    gate = AsyncMock()

    async def slow(*_: object) -> bool:
        await gate()
        await hass.loop.create_future()  # never completes
        return True

    with patch.object(AsyncServiceInfo, "async_request", slow):
        network.advertise(flags="0x800")
        await hass.async_block_till_done()
        assert state(hass) == STATE_ON  # cache was used immediately
        network.remove()
        await settle(hass)
    assert state(hass) == STATE_UNAVAILABLE
    assert hass.data[DATA_BROWSER]._tasks == {}


async def test_setup_failure_releases_browser(
    hass: HomeAssistant, network: FakeNetwork
) -> None:
    entry = kitchen_entry()
    entry.add_to_hass(hass)
    with patch.object(
        hass.config_entries,
        "async_forward_entry_setups",
        AsyncMock(side_effect=RuntimeError("boom")),
    ):
        assert not await hass.config_entries.async_setup(entry.entry_id)
    assert network.browsers == []
    assert isinstance(entry, MockConfigEntry)


async def test_debug_log_explains_lifecycle(
    hass: HomeAssistant,
    network: FakeNetwork,
    freezer: FrozenDateTimeFactory,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Debug logging tells the whole story of a session in plain words."""
    caplog.set_level(logging.DEBUG, logger="custom_components.airplay_sensor")
    network.advertise(flags="0x4", ttl=120)
    await setup_entry(hass, kitchen_entry())
    network.advertise(flags="0x20804", ttl=120)
    await settle(hass)
    network.advertise(flags="junk", ttl=120)
    await settle(hass)
    await advance(hass, freezer, 100)
    network.advertise(flags="junk", ttl=120, announce=False)  # silent renewal
    await advance(hass, freezer, 21)  # first record's expiry: renewal found
    network.remove()
    await settle(hass)

    log = caplog.text
    for expected in (
        "Browsing _airplay._tcp.local. on the shared Zeroconf",
        "Kitchen: advertising, flags 0x4 (no session bits), "
        "identity device:aabbccddee01, model AudioAccessory5,1, "
        "addresses 192.168.1.20, valid for 120 s",
        "Kitchen sensor: off, flags 0x4 (no session bits)",
        "Kitchen: flags 0x4 (no session bits) -> "
        "flags 0x20804 (session bits 0x800 + 0x20000)",
        "Kitchen sensor: on, flags 0x20804 (session bits 0x800 + 0x20000)",
        "Kitchen sensor: unavailable, flags 'junk' (unreadable)",
        "Kitchen: announcement renewed in the background, valid for 99 s",
        "Kitchen: gone, removed (goodbye or record lapsed)",
        "Kitchen sensor: unavailable, no current advertisement for this receiver",
    ):
        assert expected in log, expected


async def test_debug_log_expiry_and_address_change(
    hass: HomeAssistant,
    network: FakeNetwork,
    freezer: FrozenDateTimeFactory,
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.DEBUG, logger="custom_components.airplay_sensor")
    network.advertise(flags="0x4", ttl=120, deviceid=None, model=None, address=None)
    await setup_entry(
        hass,
        kitchen_entry(
            unique_id=f"service:{KITCHEN.lower()}", data={CONF_DEVICE_ID: None}
        ),
    )
    network.advertise(flags="0x4", ttl=120, deviceid=None, model=None)
    await settle(hass)
    await advance(hass, freezer, 121)
    log = caplog.text
    assert "model unknown, addresses none" in log
    assert "Kitchen: advertisement details changed (addresses 192.168.1.20)" in log
    assert "Kitchen: gone, no valid TXT record (expired or missing)" in log
    assert "flags missing" not in log


def test_describe_flags_missing() -> None:
    from custom_components.airplay_sensor.protocol import receiver_from_properties

    receiver = receiver_from_properties(KITCHEN, {}, ())
    assert receiver.describe_flags() == "flags missing (unreadable)"


async def test_dutch_name_and_entity_id(
    hass: HomeAssistant, network: FakeNetwork
) -> None:
    """Dutch is a native entity-ID language: new IDs use the Dutch name."""
    hass.config.language = "nl"
    network.advertise(flags="0x800")
    await setup_entry(hass, kitchen_entry())
    current = hass.states.get("binary_sensor.kitchen_airplay_speelt")
    assert current is not None
    assert current.attributes["friendly_name"] == "Kitchen AirPlay speelt"
    assert current.state == STATE_ON


async def test_cache_flush_applies_new_flags_immediately(
    hass: HomeAssistant,
    network: FakeNetwork,
    freezer: FrozenDateTimeFactory,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Regression: the superseded TXT record lingers 1 s and must not win.

    Seen on real hardware: flag changes applied a second late, and every
    receiver logged "still current" a second after each change.
    """
    caplog.set_level(logging.DEBUG, logger="custom_components.airplay_sensor")
    network.advertise(DEN, flags="0x4", deviceid="aa:bb:cc:dd:ee:02")
    network.advertise(flags="0x404")
    await setup_entry(hass, kitchen_entry())
    for flags, expected in (("0xc04", STATE_ON), ("0x404", STATE_OFF)) * 3:
        await advance(hass, freezer, 5)
        caplog.clear()
        network.advertise(flags=flags)
        await settle(hass)  # no time passes: the change must apply now
        assert state(hass) == expected
        await advance(hass, freezer, 2)  # the old record's 1 s expiry passes
        assert state(hass) == expected
        assert "renewed in the background" not in caplog.text

    browser = hass.data[DATA_BROWSER]
    assert browser._expiry_timer is not None
    assert browser._expiry_timer.when() - hass.loop.time() > 4000


async def test_goodbye_record_expires_after_one_second(
    hass: HomeAssistant, network: FakeNetwork, freezer: FrozenDateTimeFactory
) -> None:
    """A TTL-0 goodbye is cached by zeroconf as a 1 s record, then lapses."""
    network.advertise(flags="0x800")
    await setup_entry(hass, kitchen_entry())
    await advance(hass, freezer, 5)
    network.advertise(flags="0x800", ttl=1)
    await advance(hass, freezer, 0.5)
    assert state(hass) == STATE_ON
    await advance(hass, freezer, 1)
    assert state(hass) == STATE_UNAVAILABLE
