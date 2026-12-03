"""Live state for one configured receiver."""

from __future__ import annotations

from datetime import datetime
import logging

from homeassistant.core import CALLBACK_TYPE, HomeAssistant, callback
from homeassistant.util import dt as dt_util

from .discovery import AirPlayBrowser, async_get_browser
from .protocol import Receiver

_LOGGER = logging.getLogger(__name__)


class ReceiverMonitor:
    """Follow one advertised identity, never an old name or reassigned IP.

    The monitor starts with no confirmed state: until a valid advertisement
    for this identity is seen, the sensor is unavailable.
    """

    def __init__(self, hass: HomeAssistant, unique_id: str, title: str) -> None:
        """Initialize without subscribing."""
        self.hass = hass
        self.unique_id = unique_id
        self.title = title
        self.browser: AirPlayBrowser = async_get_browser(hass)
        self.receiver: Receiver | None = None
        # When this identity's advertisement last appeared or changed.
        self.last_advertisement: datetime | None = None
        self.last_change: datetime | None = None
        self._listeners: set[CALLBACK_TYPE] = set()
        self._unsubscribe: CALLBACK_TYPE | None = None
        self._was_available: bool | None = None

    @property
    def available(self) -> bool:
        """Availability requires a valid advertisement with valid flags."""
        return self.receiver is not None and self.receiver.supported

    @property
    def playing(self) -> bool | None:
        """Never manufacture an "off" from missing data."""
        return self.receiver.playing if self.available and self.receiver else None

    @callback
    def async_subscribe(self, listener: CALLBACK_TYPE) -> CALLBACK_TYPE:
        """Register an entity listener."""
        self._listeners.add(listener)

        @callback
        def _unsubscribe() -> None:
            self._listeners.discard(listener)

        return _unsubscribe

    @callback
    def _async_find(self) -> Receiver | None:
        """Pick this identity's advertisement, preferring interpretable flags."""
        candidates = [
            r for r in self.browser.receivers.values() if r.unique_id == self.unique_id
        ]
        for receiver in reversed(candidates):
            if receiver.supported:
                return receiver
        return candidates[-1] if candidates else None

    @callback
    def _async_updated(self) -> None:
        receiver = self._async_find()
        if receiver == self.receiver:
            return
        previous_playing = self.playing
        self.receiver = receiver
        now = dt_util.utcnow()
        if receiver is not None:
            self.last_advertisement = now
        available = self.available
        if self._was_available and not available:
            _LOGGER.info(
                "AirPlay receiver %s is unavailable; waiting for it to advertise",
                self.title,
            )
        elif self._was_available is False and available:
            _LOGGER.info("AirPlay receiver %s is advertising again", self.title)
        self._was_available = available
        if self.playing != previous_playing:
            self.last_change = now
        _LOGGER.debug("%s sensor: %s", self.title, self._explain())
        for listener in tuple(self._listeners):
            listener()

    def _explain(self) -> str:
        """Say what the sensor reports and why, for debug logs."""
        receiver = self.receiver
        if receiver is None:
            return "unavailable, no current advertisement for this receiver"
        source = (
            "" if receiver.name == self.title else f", advertised as {receiver.name}"
        )
        if not receiver.supported:
            return f"unavailable, {receiver.describe_flags()}{source}"
        state = "on" if receiver.playing else "off"
        return f"{state}, {receiver.describe_flags()}{source}"

    async def async_start(self) -> None:
        """Begin following advertisements; initial state stays unconfirmed."""
        await self.browser.async_acquire()
        self._unsubscribe = self.browser.async_subscribe(self._async_updated)
        # Another entry may have started the browser long ago.
        self._async_updated()

    async def async_stop(self) -> None:
        """Detach from the shared browser and drop subscribers."""
        if self._unsubscribe is not None:
            self._unsubscribe()
            self._unsubscribe = None
        self._listeners.clear()
        await self.browser.async_release()
