"""Setup, discovery confirmation, and reconfiguration."""

from __future__ import annotations

from typing import Any

from homeassistant.config_entries import SOURCE_USER, SOURCE_ZEROCONF
from homeassistant.const import STATE_ON
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers import entity_registry as er
import pytest

from custom_components.airplay_sensor.const import (
    CONF_DEVICE_ID,
    CONF_IDENTIFIER,
    CONF_MODEL,
    CONF_NAME,
    CONF_SERVICE_NAME,
    DOMAIN,
)
from custom_components.airplay_sensor.discovery import DATA_BROWSER

from .conftest import (
    ENTITY_ID,
    KITCHEN,
    KITCHEN_UID,
    FakeNetwork,
    kitchen_entry,
    settle,
    setup_entry,
)

SUFFIX = KITCHEN.split(".", 1)[1]
DEN = f"Den.{SUFFIX}"
DEN_UID = "device:aabbccddee02"


def options(result: dict[str, Any]) -> list[dict[str, str]]:
    schema = result["data_schema"].schema
    selector = next(iter(schema.values()))
    return list(selector.config["options"])


async def start(hass: HomeAssistant) -> dict[str, Any]:
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_USER}
    )
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "user"
    return dict(result)


async def submit(
    hass: HomeAssistant, result: dict[str, Any], identifier: str
) -> dict[str, Any]:
    return dict(
        await hass.config_entries.flow.async_configure(
            result["flow_id"], {CONF_IDENTIFIER: identifier}
        )
    )


# User flow ---------------------------------------------------------------


async def test_user_lists_discovered_receivers(
    hass: HomeAssistant, network: FakeNetwork
) -> None:
    network.advertise()
    network.advertise(DEN, deviceid="aa:bb:cc:dd:ee:02", model=None, address=None)
    network.advertise(f"Mac.{SUFFIX}", deviceid="aa:bb:cc:dd:ee:03", flags=None)
    result = await start(hass)
    assert result["description_placeholders"] == {"count": "2"}
    assert sorted(options(result), key=lambda o: o["label"]) == [
        {"value": DEN, "label": "Den (aa:bb:cc:dd:ee:02)"},
        {
            "value": KITCHEN,
            "label": "Kitchen (AudioAccessory5,1, 192.168.1.20, aa:bb:cc:dd:ee:01)",
        },
    ]


@pytest.mark.parametrize(
    "identifier",
    [
        KITCHEN,
        "Kitchen",
        "kitchen",
        "AA:BB:CC:DD:EE:01",
        "aabbccddee01",
        "192.168.1.20",
    ],
)
async def test_user_creates_entry(
    hass: HomeAssistant, network: FakeNetwork, identifier: str
) -> None:
    network.advertise(flags="0x800")
    result = await submit(hass, await start(hass), identifier)
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["title"] == "Kitchen"
    assert result["result"].unique_id == KITCHEN_UID
    assert result["data"] == {
        CONF_IDENTIFIER: identifier,
        CONF_NAME: "Kitchen",
        CONF_SERVICE_NAME: KITCHEN,
        CONF_DEVICE_ID: "aabbccddee01",
        CONF_MODEL: "AudioAccessory5,1",
    }
    await settle(hass)
    assert hass.states.get(ENTITY_ID).state == STATE_ON  # type: ignore[union-attr]


async def test_user_without_device_id_uses_service_name(
    hass: HomeAssistant, network: FakeNetwork
) -> None:
    network.advertise(deviceid=None)
    result = await submit(hass, await start(hass), "Kitchen")
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["result"].unique_id == f"service:{KITCHEN.lower()}"


@pytest.mark.parametrize(
    ("identifier", "error"),
    [
        ("Garage", "not_found"),
        ("aa:bb:cc:dd:ee:99", "not_found"),
        ("10.9.9.9", "not_found"),
        ("192.168.1.20", "ambiguous"),
        ("Mac", "unsupported"),
    ],
)
async def test_user_errors_then_recover(
    hass: HomeAssistant, network: FakeNetwork, identifier: str, error: str
) -> None:
    network.advertise()
    # Two shairport-sync instances on one host share an IP address.
    network.advertise(f"Kitchen Pi.{SUFFIX}", deviceid="aa:bb:cc:dd:ee:05")
    network.advertise(f"Mac.{SUFFIX}", deviceid="aa:bb:cc:dd:ee:03", flags="x")
    result = await submit(hass, await start(hass), identifier)
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {CONF_IDENTIFIER: error}
    # The typed value is kept for correction, and the user can still finish.
    assert next(iter(result["data_schema"].schema)).default() == identifier
    result = await submit(hass, result, "Kitchen")
    assert result["type"] is FlowResultType.CREATE_ENTRY


async def test_user_duplicate(hass: HomeAssistant, network: FakeNetwork) -> None:
    network.advertise()
    await setup_entry(hass, kitchen_entry())
    result = await start(hass)
    assert options(result) == []  # already-configured receivers are not offered
    result = await submit(hass, result, "aa:bb:cc:dd:ee:01")
    assert result["errors"] == {CONF_IDENTIFIER: "already_configured"}


async def test_user_flow_keeps_browser_briefly(
    hass: HomeAssistant, network: FakeNetwork
) -> None:
    """The form's browser lingers so submit sees the same receivers."""
    network.advertise()
    await start(hass)
    browser = hass.data[DATA_BROWSER]
    assert browser.running
    assert len(network.browsers) == 1
    await start(hass)
    assert len(network.browsers) == 1  # reused, not restarted


# Zeroconf discovery ------------------------------------------------------


async def test_zeroconf_confirm(hass: HomeAssistant, network: FakeNetwork) -> None:
    network.advertise(flags="0x800")
    result = await hass.config_entries.flow.async_init(
        DOMAIN,
        context={"source": SOURCE_ZEROCONF},
        data=network.zeroconf_info(model="AppleTV11,1"),
    )
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "zeroconf_confirm"
    assert result["description_placeholders"] == {
        "name": "Kitchen",
        "model": "AppleTV11,1",
    }
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {})
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["result"].unique_id == KITCHEN_UID
    assert result["data"][CONF_IDENTIFIER] == KITCHEN
    await settle(hass)
    assert hass.states.get(ENTITY_ID).state == STATE_ON  # type: ignore[union-attr]


async def test_zeroconf_unknown_model(
    hass: HomeAssistant, network: FakeNetwork
) -> None:
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_ZEROCONF}, data=network.zeroconf_info()
    )
    assert result["description_placeholders"]["model"] == "unknown model"


async def test_zeroconf_already_configured(
    hass: HomeAssistant, network: FakeNetwork
) -> None:
    await setup_entry(hass, kitchen_entry())
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_ZEROCONF}, data=network.zeroconf_info()
    )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "already_configured"


async def test_zeroconf_unsupported(hass: HomeAssistant, network: FakeNetwork) -> None:
    result = await hass.config_entries.flow.async_init(
        DOMAIN,
        context={"source": SOURCE_ZEROCONF},
        data=network.zeroconf_info(flags=None),
    )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "not_supported"


# Reconfigure -------------------------------------------------------------


async def test_reconfigure_same_device_after_rename(
    hass: HomeAssistant, network: FakeNetwork
) -> None:
    network.remove()
    network.advertise(DEN, flags="0x800")  # renamed; same device ID
    entry = kitchen_entry()
    await setup_entry(hass, entry)
    result = await entry.start_reconfigure_flow(hass)
    assert result["step_id"] == "reconfigure"
    # The form preselects the receiver this entry follows.
    schema = result["data_schema"].schema
    assert next(iter(schema)).default() == DEN

    result = await submit(hass, dict(result), "Den")
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "reconfigure_successful"
    assert entry.unique_id == KITCHEN_UID
    assert entry.title == "Den"  # followed the receiver: never customised
    assert entry.data[CONF_SERVICE_NAME] == DEN
    assert len(hass.config_entries.async_entries(DOMAIN)) == 1


async def test_reconfigure_to_other_device_keeps_entity(
    hass: HomeAssistant, network: FakeNetwork
) -> None:
    network.advertise(flags="0x4")
    network.advertise(DEN, deviceid="aa:bb:cc:dd:ee:02", flags="0x800")
    entry = kitchen_entry(title="Hi-fi")
    await setup_entry(hass, entry)
    ent_reg = er.async_get(hass)
    entity_id = ent_reg.async_get_entity_id(
        "binary_sensor", DOMAIN, f"{KITCHEN_UID}_playing"
    )
    assert entity_id is not None

    result = await entry.start_reconfigure_flow(hass)
    result = await submit(hass, dict(result), "aa:bb:cc:dd:ee:02")
    assert result["reason"] == "reconfigure_successful"
    await settle(hass)

    assert entry.unique_id == DEN_UID
    assert entry.title == "Hi-fi"  # a user-chosen title is kept
    entity = ent_reg.async_get(entity_id)
    assert entity is not None
    assert entity.unique_id == f"{DEN_UID}_playing"
    assert len(er.async_entries_for_config_entry(ent_reg, entry.entry_id)) == 1
    assert hass.states.get(entity_id).state == STATE_ON  # type: ignore[union-attr]


async def test_reconfigure_errors(hass: HomeAssistant, network: FakeNetwork) -> None:
    network.advertise()
    network.advertise(DEN, deviceid="aa:bb:cc:dd:ee:02")
    entry = kitchen_entry()
    await setup_entry(hass, entry)
    await setup_entry(
        hass, kitchen_entry(unique_id=DEN_UID, title="Den", data={CONF_NAME: "Den"})
    )
    result = dict(await entry.start_reconfigure_flow(hass))
    assert result["description_placeholders"]["name"] == "Kitchen"
    assert [o["value"] for o in options(result)] == [KITCHEN]

    result = await submit(hass, result, "Den")
    assert result["errors"] == {CONF_IDENTIFIER: "already_configured"}
    result = await submit(hass, result, "Nowhere")
    assert result["errors"] == {CONF_IDENTIFIER: "not_found"}
    assert entry.unique_id == KITCHEN_UID
