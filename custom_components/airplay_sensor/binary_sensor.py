"""The "AirPlay playing" binary sensor."""

from __future__ import annotations

from homeassistant.components.binary_sensor import BinarySensorEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import AirPlayConfigEntry
from .const import CONF_MODEL, DOMAIN

# Each entity's state is pushed by the monitor; there is nothing to poll.
PARALLEL_UPDATES = 0


async def async_setup_entry(
    hass: HomeAssistant,
    entry: AirPlayConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Add the receiver's session sensor."""
    async_add_entities([AirPlayPlayingSensor(entry)])


class AirPlayPlayingSensor(BinarySensorEntity):
    """Whether the receiver advertises an active AirPlay session.

    This is a session heuristic, not a media player or an audio detector. It
    deliberately does not restore state: after a restart it stays unavailable
    until the receiver's current advertisement has been seen.
    """

    _attr_has_entity_name = True
    _attr_translation_key = "airplay_playing"
    _attr_should_poll = False

    def __init__(self, entry: AirPlayConfigEntry) -> None:
        """Bind to the entry's monitor."""
        self._monitor = entry.runtime_data
        assert entry.unique_id is not None
        self._attr_unique_id = f"{entry.unique_id}_playing"
        # No MAC "connections": linking would merge this device with, e.g.,
        # the Apple TV integration's device and the two would fight over its name.
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, entry.unique_id)},
            name=entry.title,
            model=entry.data.get(CONF_MODEL),
        )

    @property
    def available(self) -> bool:
        """Unavailable whenever no valid, interpretable advertisement exists."""
        return self._monitor.available

    @property
    def is_on(self) -> bool | None:
        """Whether a session is inferred from the current flags."""
        return self._monitor.playing

    async def async_added_to_hass(self) -> None:
        """Follow the monitor for the lifetime of the entity."""
        self.async_on_remove(self._monitor.async_subscribe(self.async_write_ha_state))
