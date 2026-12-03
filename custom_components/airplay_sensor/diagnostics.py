"""Downloadable diagnostics with identifying details redacted."""

from __future__ import annotations

from typing import Any

from homeassistant.components.diagnostics import async_redact_data
from homeassistant.core import HomeAssistant

from . import AirPlayConfigEntry
from .const import CONF_DEVICE_ID, CONF_IDENTIFIER, CONF_NAME, CONF_SERVICE_NAME
from .protocol import PLAYING_MASK, Receiver

TO_REDACT = {
    CONF_DEVICE_ID,
    CONF_IDENTIFIER,
    CONF_NAME,
    CONF_SERVICE_NAME,
    "addresses",
    "title",
    "unique_id",
    "name",
}


def _receiver(receiver: Receiver | None) -> dict[str, Any] | None:
    if receiver is None:
        return None
    return {
        "service_name": receiver.service_name,
        "name": receiver.name,
        "addresses": list(receiver.addresses),
        "has_device_id": receiver.device_id is not None,
        "identity_source": "device_id" if receiver.device_id else "service_name",
        "model": receiver.model,
        "raw_flags": receiver.raw_flags,
        "flags": None if receiver.flags is None else hex(receiver.flags),
        "flags_interpretable": receiver.supported,
        "detection_bits_set": receiver.active_bits,
        "session_active": receiver.playing,
    }


async def async_get_config_entry_diagnostics(
    hass: HomeAssistant, entry: AirPlayConfigEntry
) -> dict[str, Any]:
    """Explain what the sensor sees and why it reports what it does."""
    monitor = entry.runtime_data
    browser = monitor.browser
    receiver = monitor.receiver
    if receiver is None:
        resolution = "not_advertising"
    elif not receiver.supported:
        resolution = "flags_not_interpretable"
    else:
        resolution = "resolved"
    same_name = [
        r
        for r in browser.receivers.values()
        if r.unique_id != monitor.unique_id
        and r.name.casefold() == entry.data.get(CONF_NAME, "").casefold()
    ]
    other_models = sorted({r.model or "unknown" for r in browser.receivers.values()})
    return {
        "entry": async_redact_data(
            {
                "title": entry.title,
                "unique_id": entry.unique_id,
                "data": dict(entry.data),
                "version": f"{entry.version}.{entry.minor_version}",
            },
            TO_REDACT,
        ),
        "detection": {
            "rule": f"flags & {hex(PLAYING_MASK)} != 0",
            "resolution": resolution,
            "available": monitor.available,
            "playing": monitor.playing,
            "last_advertisement_change": (
                monitor.last_advertisement.isoformat()
                if monitor.last_advertisement
                else None
            ),
            "last_change": (
                monitor.last_change.isoformat() if monitor.last_change else None
            ),
            "identity_kind": str(entry.unique_id).split(":", 1)[0],
            "other_receivers_with_same_name": len(same_name),
        },
        "receiver": async_redact_data(_receiver(receiver), TO_REDACT),
        "browser": {
            "running": browser.running,
            "uptime_seconds": round(browser.uptime, 1),
            "valid_advertisements": len(browser.receivers),
            "services_seen": len(browser.stats.services_seen),
            "callbacks": browser.stats.callbacks,
            "resolves": browser.stats.resolves,
            "resolve_failures": browser.stats.resolve_failures,
            "expirations": browser.stats.expirations,
            "models_on_network": other_models,
        },
    }
