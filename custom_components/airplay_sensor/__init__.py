"""AirPlay session detection for Home Assistant."""

from __future__ import annotations

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant
from homeassistant.helpers import config_validation as cv

from .const import DOMAIN
from .monitor import ReceiverMonitor

CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)
PLATFORMS: list[Platform] = [Platform.BINARY_SENSOR]

type AirPlayConfigEntry = ConfigEntry[ReceiverMonitor]


async def async_setup_entry(hass: HomeAssistant, entry: AirPlayConfigEntry) -> bool:
    """Set up even while the receiver is offline; it shows unavailable."""
    assert entry.unique_id is not None
    monitor = ReceiverMonitor(hass, entry.unique_id, entry.title)
    await monitor.async_start()
    entry.runtime_data = monitor
    try:
        await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    except BaseException:
        await monitor.async_stop()
        raise
    return True


async def async_unload_entry(hass: HomeAssistant, entry: AirPlayConfigEntry) -> bool:
    """Unload the platform, then detach from the shared browser."""
    if unloaded := await hass.config_entries.async_unload_platforms(entry, PLATFORMS):
        await entry.runtime_data.async_stop()
    return unloaded
