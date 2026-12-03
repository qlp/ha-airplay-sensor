"""Detection rule and identity matching, without Home Assistant."""

from __future__ import annotations

import pytest

from custom_components.airplay_sensor.protocol import (
    PLAYING_MASK,
    AmbiguousReceiverError,
    Receiver,
    ReceiverNotFoundError,
    UnsupportedReceiverError,
    format_mac,
    instance_name,
    is_session_active,
    normalize_mac,
    parse_flags,
    parse_txt,
    receiver_from_properties,
    select_receiver,
)

NAME = "Kitchen._airplay._tcp.local."


def make(
    name: str = NAME,
    flags: str | None = "0x4",
    deviceid: str | None = "AA:BB:CC:DD:EE:01",
    addresses: tuple[str, ...] = ("192.168.1.20",),
) -> Receiver:
    props: dict[str, str | None] = {}
    if flags is not None:
        props["flags"] = flags
    if deviceid is not None:
        props["deviceid"] = deviceid
    return receiver_from_properties(name, props, addresses)


# Detection bits ------------------------------------------------------------


def test_mask_is_upstream_rule() -> None:
    assert PLAYING_MASK == 0x800 | 0x20000


@pytest.mark.parametrize(
    ("flags", "expected"),
    [
        ("0x800", True),  # bit 11 alone
        ("0x20000", True),  # bit 17 alone
        ("0x20800", True),  # both
        ("0x20804", True),  # with unrelated bits
        ("0x4", False),  # typical idle receiver
        ("0x0", False),  # all clear
        ("0x1000", False),  # neighbour of bit 11
        ("0x400", False),  # neighbour of bit 11
        ("0x10000", False),  # neighbour of bit 17
        ("0x40000", False),  # neighbour of bit 17
        ("0xFFFFFFFFFFFDF7FF", False),  # every bit except the two
    ],
)
def test_detection_bits(flags: str, expected: bool) -> None:
    receiver = make(flags=flags)
    assert receiver.supported
    assert receiver.playing is expected
    assert is_session_active(parse_flags(flags)) is expected


def test_active_bits_reported() -> None:
    assert make(flags="0x800").active_bits == ["0x800"]
    assert make(flags="0x20000").active_bits == ["0x20000"]
    assert make(flags="0x20800").active_bits == ["0x800", "0x20000"]
    assert make(flags="0x4").active_bits == []
    assert make(flags=None).active_bits == []


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("0x4", 4),
        ("0X4", 4),
        ("4", 4),
        ("0x20800", 0x20800),
        (" 0x800 ", 0x800),
        ("0xffffffffffffffff", 2**64 - 1),
    ],
)
def test_parse_flags_valid(value: str, expected: int) -> None:
    assert parse_flags(value) == expected


@pytest.mark.parametrize(
    "value",
    [None, "", "0x", "0xZZ", "hello", "-0x4", "0x4,0x1", "0x1ffffffffffffffff", "1.5"],
)
def test_parse_flags_malformed_is_unknown_not_off(value: str | None) -> None:
    assert parse_flags(value) is None
    receiver = make(flags=value)
    assert not receiver.supported
    assert receiver.playing is None


def test_missing_flags_is_unknown() -> None:
    receiver = receiver_from_properties(NAME, {"deviceid": "aa:bb:cc:dd:ee:01"}, ())
    assert receiver.flags is None
    assert receiver.playing is None


# TXT parsing ---------------------------------------------------------------


def test_parse_txt() -> None:
    data = b"\x09flags=0x4\x00\x08Deviceid\x0bmodel=Shair\x08flags=0x9"
    # Empty strings are skipped, keys lowercase, first occurrence wins,
    # and a key without "=" is a present-but-valueless attribute.
    assert parse_txt(data) == {"flags": "0x4", "deviceid": None, "model": "Shair"}


def test_parse_txt_truncated_and_odd() -> None:
    assert parse_txt(b"\x09flags=0x4\x10short") == {"flags": "0x4"}
    assert parse_txt(b"\x01=") == {}
    assert parse_txt(b"\x07name=\xff\xfe") == {"name": "��"}
    assert parse_txt(b"") == {}


# Identity ------------------------------------------------------------------


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("AA:BB:CC:DD:EE:01", "aabbccddee01"),
        ("aa-bb-cc-dd-ee-01", "aabbccddee01"),
        ("AABBCCDDEE01", "aabbccddee01"),
        ("Kitchen", None),
        ("aa:bb:cc:dd:ee", None),
        ("aa:bb-cc:dd:ee:01", None),
        ("192.168.1.20", None),
    ],
)
def test_normalize_mac(value: str, expected: str | None) -> None:
    assert normalize_mac(value) == expected


def test_format_mac() -> None:
    assert format_mac("aabbccddee01") == "aa:bb:cc:dd:ee:01"


def test_instance_name() -> None:
    assert instance_name(NAME) == "Kitchen"
    assert instance_name("Living Room._AIRPLAY._tcp.local.") == "Living Room"
    assert instance_name("weird") == "weird"


def test_unique_id_prefers_device_id() -> None:
    assert make().unique_id == "device:aabbccddee01"
    assert make(deviceid=None).unique_id == f"service:{NAME.lower()}"
    # A garbage deviceid is ignored rather than trusted.
    assert make(deviceid="nonsense").unique_id == f"service:{NAME.lower()}"


def test_unique_id_survives_dhcp_change() -> None:
    a = make(addresses=("192.168.1.20",))
    b = make(addresses=("192.168.1.99",))
    assert a.unique_id == b.unique_id


def test_unique_id_survives_rename_with_device_id() -> None:
    assert make().unique_id == make(name="Pantry._airplay._tcp.local.").unique_id


@pytest.mark.parametrize(
    "identifier",
    [
        "Kitchen",
        "kitchen",
        "  KITCHEN ",
        NAME,
        "aa:bb:cc:dd:ee:01",
        "AA-BB-CC-DD-EE-01",
        "aabbccddee01",
        "192.168.1.20",
        "fe80::1",
    ],
)
def test_matches(identifier: str) -> None:
    receiver = make(addresses=("192.168.1.20", "fe80::1%eth0"))
    assert receiver.matches(identifier)


@pytest.mark.parametrize(
    "identifier", ["", "Kitch", "aa:bb:cc:dd:ee:02", "192.168.1.21", "::1", "x" * 300]
)
def test_does_not_match(identifier: str) -> None:
    assert not make(addresses=("192.168.1.20", "garbage")).matches(identifier)


def test_mac_does_not_match_without_device_id() -> None:
    assert not make(deviceid=None).matches("aa:bb:cc:dd:ee:01")


# Selection -----------------------------------------------------------------


def test_select_by_each_identifier() -> None:
    kitchen = make()
    other = make(
        name="Den._airplay._tcp.local.",
        deviceid="aa:bb:cc:dd:ee:02",
        addresses=("192.168.1.30",),
    )
    for identifier in ("Kitchen", "aa:bb:cc:dd:ee:01", "192.168.1.20"):
        assert select_receiver([other, kitchen], identifier) is kitchen


def test_select_not_found() -> None:
    with pytest.raises(ReceiverNotFoundError) as err:
        select_receiver([make()], "Garage")
    assert err.value.reason == "not_found"


def test_select_ambiguous_name() -> None:
    a = make(deviceid="aa:bb:cc:dd:ee:01", addresses=("10.0.0.1",))
    b = make(deviceid="aa:bb:cc:dd:ee:02", addresses=("10.0.0.2",))
    with pytest.raises(AmbiguousReceiverError) as err:
        select_receiver([a, b], "Kitchen")
    assert err.value.reason == "ambiguous"
    # The more specific identifiers still disambiguate.
    assert select_receiver([a, b], "aa:bb:cc:dd:ee:02") is b
    assert select_receiver([a, b], "10.0.0.1") is a


def test_select_collapses_duplicate_adverts_of_one_device() -> None:
    bad = make(flags="garbage")
    good = make(flags="0x4")
    assert select_receiver([bad, good], "Kitchen") is good
    assert select_receiver([good, bad], "Kitchen") is good


def test_select_unsupported() -> None:
    with pytest.raises(UnsupportedReceiverError) as err:
        select_receiver([make(flags=None)], "Kitchen")
    assert err.value.reason == "unsupported"


def test_model_is_optional() -> None:
    assert receiver_from_properties(NAME, {"model": ""}, ()).model is None
    assert receiver_from_properties(NAME, {"Model": "X"}, ()).model == "X"
