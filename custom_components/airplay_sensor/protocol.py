"""AirPlay advertisement interpretation, independent of Home Assistant.

Nothing in this module imports Home Assistant or touches the network, so the
detection rule and identity matching can be tested in isolation.

The session heuristic is ported from Steve Cosman's airplay-music-watcher
(MIT licensed). See THIRD_PARTY_NOTICES.md for attribution and license text.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from ipaddress import ip_address
import re

SERVICE_SUFFIX = "._airplay._tcp.local."

# Status-flag bits that upstream found to indicate an active session:
#   0x800   (bit 11) - most reliable on HomePod and Belkin Soundform
#   0x20000 (bit 17) - most reliable on Apple TV
# Either bit is enough. See https://openairplay.github.io/airplay-spec/status_flags.html
FLAG_BIT_11: int = 0x800
FLAG_BIT_17: int = 0x20000
PLAYING_MASK: int = FLAG_BIT_11 | FLAG_BIT_17

_MAC = re.compile(
    r"(?:[0-9a-f]{12}|(?:[0-9a-f]{2}:){5}[0-9a-f]{2}|(?:[0-9a-f]{2}-){5}[0-9a-f]{2})",
    re.IGNORECASE,
)
# The TXT value is hexadecimal, normally written with a 0x prefix (e.g. 0x4).
_FLAGS = re.compile(r"(?:0x)?([0-9a-f]{1,16})", re.IGNORECASE)


def normalize_mac(value: str) -> str | None:
    """Return a canonical lowercase MAC, or None for anything else.

    Accepts aa:bb:cc:dd:ee:ff, aa-bb-cc-dd-ee-ff, and aabbccddeeff, so a
    receiver called "Kitchen" is never mistaken for an identifier.
    """
    value = value.strip()
    if not _MAC.fullmatch(value):
        return None
    return value.replace(":", "").replace("-", "").lower()


def format_mac(value: str) -> str:
    """Render a normalized MAC in the familiar colon-separated form."""
    return ":".join(value[i : i + 2] for i in range(0, len(value), 2))


def parse_flags(value: str | None) -> int | None:
    """Parse the AirPlay ``flags`` TXT field.

    Returns None when the field is missing or not interpretable. An
    unparseable value is *unknown*, never "not playing".
    """
    if value is None:
        return None
    match = _FLAGS.fullmatch(value.strip())
    return None if match is None else int(match.group(1), 16)


def is_session_active(flags: int | None) -> bool | None:
    """Apply the upstream rule: either session bit means an active session."""
    return None if flags is None else bool(flags & PLAYING_MASK)


def parse_txt(data: bytes) -> dict[str, str | None]:
    """Decode a DNS TXT RDATA blob (length-prefixed strings) into properties.

    Keys are lowercased; the first occurrence of a key wins (RFC 6763 6.4).
    A key without "=" maps to None. Truncated blobs keep what was complete.
    """
    properties: dict[str, str | None] = {}
    index = 0
    while index < len(data):
        length = data[index]
        index += 1
        chunk = data[index : index + length]
        if len(chunk) < length:
            break
        index += length
        if not chunk:
            continue
        key, sep, value = chunk.partition(b"=")
        name = key.decode("ascii", "replace").lower()
        if not name or name in properties:
            continue
        properties[name] = value.decode("utf-8", "replace") if sep else None
    return properties


def instance_name(service_name: str) -> str:
    """Return the human-readable instance part of a full service name."""
    if service_name.lower().endswith(SERVICE_SUFFIX):
        return service_name[: -len(SERVICE_SUFFIX)]
    return service_name


@dataclass(frozen=True, slots=True)
class Receiver:
    """One currently valid AirPlay service advertisement."""

    service_name: str
    name: str
    device_id: str | None
    addresses: tuple[str, ...]
    raw_flags: str | None
    flags: int | None
    model: str | None = None

    @property
    def unique_id(self) -> str:
        """Stable identity: advertised device ID, else the full service name.

        The device ID survives renames and DHCP changes. The service-name
        fallback survives DHCP changes but not renames.
        """
        if self.device_id:
            return f"device:{self.device_id}"
        return f"service:{self.service_name.lower()}"

    @property
    def supported(self) -> bool:
        """Whether the advertisement carries interpretable session flags."""
        return self.flags is not None

    @property
    def playing(self) -> bool | None:
        """Infer session activity; this does not prove audio is audible."""
        return is_session_active(self.flags)

    @property
    def active_bits(self) -> list[str]:
        """Which detection bits are set, for diagnostics."""
        if self.flags is None:
            return []
        return [
            label
            for bit, label in ((FLAG_BIT_11, "0x800"), (FLAG_BIT_17, "0x20000"))
            if self.flags & bit
        ]

    def describe_flags(self) -> str:
        """Explain the flags for logs, e.g. "flags 0x20804 (session bits 0x800)"."""
        if self.flags is None:
            shown = "missing" if self.raw_flags is None else repr(self.raw_flags)
            return f"flags {shown} (unreadable)"
        if not self.active_bits:
            return f"flags {hex(self.flags)} (no session bits)"
        return f"flags {hex(self.flags)} (session bits {' + '.join(self.active_bits)})"

    def matches(self, identifier: str) -> bool:
        """Match a receiver name, full service name, advertised MAC, or IP."""
        identifier = identifier.strip()
        if not identifier:
            return False
        folded = identifier.casefold()
        if folded in (self.name.casefold(), self.service_name.casefold()):
            return True
        if mac := normalize_mac(identifier):
            return mac == self.device_id
        try:
            wanted = ip_address(identifier)
        except ValueError:
            return False
        return any(_same_address(wanted, candidate) for candidate in self.addresses)


def _same_address(wanted: object, candidate: str) -> bool:
    try:
        parsed = ip_address(candidate.split("%", 1)[0])
    except ValueError:
        return False
    return parsed == wanted


def receiver_from_properties(
    service_name: str,
    properties: Mapping[str, str | None],
    addresses: Iterable[str] = (),
) -> Receiver:
    """Interpret only the fields needed for identity and session detection."""
    props = {key.lower(): value for key, value in properties.items()}
    device_id = props.get("deviceid")
    # Some receivers advertise "pi" or "psi" but no deviceid; we deliberately
    # do not use those, because they are not shown to users anywhere.
    return Receiver(
        service_name=service_name,
        name=instance_name(service_name),
        device_id=normalize_mac(device_id) if device_id else None,
        addresses=tuple(addresses),
        raw_flags=props.get("flags"),
        flags=parse_flags(props.get("flags")),
        model=props.get("model") or None,
    )


class ResolutionError(ValueError):
    """Base class for identifier resolution failures."""

    reason = "unknown"


class ReceiverNotFoundError(ResolutionError):
    """No advertised receiver matches the supplied identifier."""

    reason = "not_found"


class AmbiguousReceiverError(ResolutionError):
    """An identifier matches more than one physical receiver."""

    reason = "ambiguous"


class UnsupportedReceiverError(ResolutionError):
    """The receiver does not advertise interpretable session flags."""

    reason = "unsupported"


def select_receiver(receivers: Iterable[Receiver], identifier: str) -> Receiver:
    """Resolve an identifier to exactly one supported receiver.

    Repeated advertisements of the same physical device collapse into one.
    """
    matches: dict[str, Receiver] = {}
    for receiver in receivers:
        if receiver.matches(identifier):
            # Prefer a supported advert when one device appears twice.
            current = matches.get(receiver.unique_id)
            if current is None or (not current.supported and receiver.supported):
                matches[receiver.unique_id] = receiver
    if not matches:
        raise ReceiverNotFoundError
    if len(matches) > 1:
        raise AmbiguousReceiverError
    receiver = next(iter(matches.values()))
    if not receiver.supported:
        raise UnsupportedReceiverError
    return receiver
