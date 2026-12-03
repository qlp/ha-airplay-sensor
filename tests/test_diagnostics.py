"""Redacted diagnostics explain detection and resolution."""

from __future__ import annotations

import json

from homeassistant.core import HomeAssistant

from custom_components.airplay_sensor.diagnostics import (
    async_get_config_entry_diagnostics,
)

from .conftest import KITCHEN, FakeNetwork, kitchen_entry, settle, setup_entry

SECRETS = ("aabbccddee01", "aa:bb:cc:dd:ee:01", "192.168.1.20", "Kitchen", "kitchen")


async def test_diagnostics_resolved_and_redacted(
    hass: HomeAssistant, network: FakeNetwork
) -> None:
    network.advertise(flags="0x20004")
    entry = kitchen_entry()
    await setup_entry(hass, entry)
    diag = await async_get_config_entry_diagnostics(hass, entry)

    dump = json.dumps(diag)
    for secret in SECRETS:
        assert secret not in dump, secret

    assert diag["detection"]["resolution"] == "resolved"
    assert diag["detection"]["playing"] is True
    assert diag["detection"]["available"] is True
    assert diag["detection"]["identity_kind"] == "device"
    assert diag["detection"]["rule"] == "flags & 0x20800 != 0"
    assert diag["detection"]["last_advertisement_change"] is not None
    receiver = diag["receiver"]
    assert receiver["flags"] == "0x20004"
    assert receiver["raw_flags"] == "0x20004"
    assert receiver["detection_bits_set"] == ["0x20000"]
    assert receiver["identity_source"] == "device_id"
    assert receiver["model"] == "AudioAccessory5,1"
    assert diag["browser"]["running"] is True
    assert diag["browser"]["valid_advertisements"] == 1
    assert diag["browser"]["models_on_network"] == ["AudioAccessory5,1"]


async def test_diagnostics_not_advertising(
    hass: HomeAssistant, network: FakeNetwork
) -> None:
    entry = kitchen_entry()
    await setup_entry(hass, entry)
    diag = await async_get_config_entry_diagnostics(hass, entry)
    assert diag["detection"]["resolution"] == "not_advertising"
    assert diag["detection"]["playing"] is None
    assert diag["receiver"] is None


async def test_diagnostics_uninterpretable_flags_and_same_name(
    hass: HomeAssistant, network: FakeNetwork
) -> None:
    network.advertise(flags="garbage", model=None)
    network.advertise(
        KITCHEN.replace("Kitchen", "Kitchen"),
        deviceid="aa:bb:cc:dd:ee:01",
        flags="garbage",
        model=None,
    )
    entry = kitchen_entry()
    await setup_entry(hass, entry)
    diag = await async_get_config_entry_diagnostics(hass, entry)
    assert diag["detection"]["resolution"] == "flags_not_interpretable"
    assert diag["receiver"]["flags"] is None
    assert diag["receiver"]["flags_interpretable"] is False
    assert diag["browser"]["models_on_network"] == ["unknown"]
    await settle(hass)
