"""Shared, event-driven AirPlay browser on Home Assistant's Zeroconf instance.

One browser serves every configured receiver and every setup flow. It opens no
sockets of its own: it attaches a service browser to Home Assistant's shared
``AsyncZeroconf`` and reads the shared record cache.

State is derived only from the *TXT* record, which carries the flags. Address
records (typically a much shorter TTL) are informational, so an expired A
record never makes a receiver unavailable while its flags are still valid.

The browser never polls. It wakes on browser callbacks, and otherwise exactly
when the earliest tracked TXT record is due to expire, so a receiver that
vanishes without a goodbye packet becomes unavailable when its record lapses.
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
import logging
import time

from homeassistant.components.zeroconf import async_get_async_instance
from homeassistant.const import EVENT_HOMEASSISTANT_STOP
from homeassistant.core import CALLBACK_TYPE, Event, HomeAssistant, callback
from homeassistant.util.hass_dict import HassKey
from zeroconf import (  # type: ignore[attr-defined]  # DNSText is public, not in __all__
    DNSText,
    ServiceStateChange,
    Zeroconf,
    current_time_millis,
)
from zeroconf.asyncio import AsyncServiceBrowser, AsyncServiceInfo

from .const import (
    DISCOVERY_LINGER,
    DOMAIN,
    MIN_EXPIRY_CHECK,
    RESOLVE_TIMEOUT_MS,
    SERVICE_TYPE,
)
from .protocol import Receiver, parse_txt, receiver_from_properties

_LOGGER = logging.getLogger(__name__)

# DNS protocol constants (RFC 1035); avoids importing zeroconf private modules.
_TYPE_TXT = 16
_CLASS_IN = 1
# Loop timers may fire a little early or late relative to the cache clock.
_EXPIRY_TOLERANCE_MS = 100

DATA_BROWSER: HassKey[AirPlayBrowser] = HassKey(f"{DOMAIN}_browser")


@dataclass(slots=True)
class BrowserStats:
    """Counters surfaced through diagnostics."""

    started_monotonic: float | None = None
    callbacks: int = 0
    resolves: int = 0
    resolve_failures: int = 0
    expirations: int = 0
    services_seen: set[str] = field(default_factory=set)


class AirPlayBrowser:
    """Track currently valid AirPlay advertisements.

    All methods and callbacks run in the Home Assistant event loop.
    """

    def __init__(self, hass: HomeAssistant) -> None:
        """Initialize an idle browser."""
        self.hass = hass
        self.receivers: dict[str, Receiver] = {}
        self.stats = BrowserStats()
        self._zeroconf: Zeroconf | None = None
        self._browser: AsyncServiceBrowser | None = None
        self._services: set[str] = set()
        self._tasks: dict[str, asyncio.Task[None]] = {}
        self._listeners: set[CALLBACK_TYPE] = set()
        self._expiry_timer: asyncio.TimerHandle | None = None
        # Expiry (ms) of each service's current TXT record when last scheduled.
        self._expiries: dict[str, float] = {}
        self._users = 0
        self._linger: asyncio.TimerHandle | None = None
        self._start_lock = asyncio.Lock()
        self._running = False

    @property
    def running(self) -> bool:
        """Whether the browser is attached to Zeroconf."""
        return self._running

    @property
    def uptime(self) -> float:
        """Seconds since the browser started, or 0 when stopped."""
        if not self._running or self.stats.started_monotonic is None:
            return 0.0
        return time.monotonic() - self.stats.started_monotonic

    # Lifecycle -----------------------------------------------------------

    async def async_acquire(self) -> None:
        """Register a user, starting the browser for the first one."""
        async with self._start_lock:
            self._cancel_linger()
            self._users += 1
            if self._running:
                return
            try:
                instance = await async_get_async_instance(self.hass)
                self._zeroconf = instance.zeroconf
                self._running = True
                self.stats.started_monotonic = time.monotonic()
                self._browser = AsyncServiceBrowser(
                    self._zeroconf, SERVICE_TYPE, handlers=[self._service_changed]
                )
                _LOGGER.debug("Browsing %s on the shared Zeroconf", SERVICE_TYPE)
            except BaseException:
                self._users -= 1
                await self._async_stop()
                raise

    async def async_release(self, linger: float = 0) -> None:
        """Unregister a user, stopping the browser after the last one.

        With ``linger``, an idle browser keeps listening that many seconds
        more, so a setup form's submit step sees the same receivers it showed.
        """
        async with self._start_lock:
            self._users = max(0, self._users - 1)
            if self._users:
                return
            self._cancel_linger()
            if linger > 0 and self._running:
                self._linger = self.hass.loop.call_later(linger, self._linger_expired)
                return
            await self._async_stop()

    @callback
    def _cancel_linger(self) -> None:
        if self._linger is not None:
            self._linger.cancel()
            self._linger = None

    @callback
    def _linger_expired(self) -> None:
        self._linger = None
        self.hass.async_create_background_task(
            self._async_stop_if_idle(), f"{DOMAIN} stop idle browser"
        )

    async def _async_stop_if_idle(self) -> None:
        async with self._start_lock:
            if self._users == 0 and self._linger is None:
                await self._async_stop()

    async def async_shutdown(self) -> None:
        """Stop regardless of users; Home Assistant is shutting down."""
        async with self._start_lock:
            self._users = 0
            # Don't write "unavailable" into history just before the restart;
            # after startup, sensors are unavailable until seen anyway.
            self._listeners.clear()
            await self._async_stop()

    async def _async_stop(self) -> None:
        """Cancel resources owned by this browser; never the shared Zeroconf."""
        self._cancel_linger()
        if self._running:
            _LOGGER.debug("Stopped browsing %s", SERVICE_TYPE)
        self._running = False
        if self._expiry_timer is not None:
            self._expiry_timer.cancel()
            self._expiry_timer = None
        if self._browser is not None:
            browser, self._browser = self._browser, None
            await browser.async_cancel()
        tasks = list(self._tasks.values())
        self._tasks.clear()
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        self._services.clear()
        self._expiries.clear()
        self._zeroconf = None
        if self.receivers:
            self.receivers.clear()
            self._notify()

    # Subscription --------------------------------------------------------

    @callback
    def async_subscribe(self, listener: CALLBACK_TYPE) -> CALLBACK_TYPE:
        """Call ``listener`` whenever the set of valid receivers changes."""
        self._listeners.add(listener)

        @callback
        def _unsubscribe() -> None:
            self._listeners.discard(listener)

        return _unsubscribe

    @callback
    def _notify(self) -> None:
        for listener in tuple(self._listeners):
            listener()

    # Browser callbacks ---------------------------------------------------

    @callback
    def _service_changed(
        self,
        zeroconf: Zeroconf,
        service_type: str,
        name: str,
        state_change: ServiceStateChange,
    ) -> None:
        """React to a browser event; must return immediately."""
        if not self._running:
            return
        self.stats.callbacks += 1
        _LOGGER.debug("%s: browser reports %s", name, state_change.name.lower())
        if task := self._tasks.pop(name, None):
            task.cancel()
        if state_change is ServiceStateChange.Removed:
            self._services.discard(name)
            self._set_receiver(name, None, "removed (goodbye or record lapsed)")
            self._schedule_expiry_check()
            return
        self._services.add(name)
        self.stats.services_seen.add(name)
        # Use what is already cached right away; fetch anything missing.
        self._refresh(name)
        self._schedule_expiry_check()
        self._tasks[name] = self.hass.async_create_background_task(
            self._async_resolve(name), f"{DOMAIN} resolve {name}"
        )

    async def _async_resolve(self, name: str) -> None:
        """Ask the network for any missing SRV/TXT/address records."""
        zeroconf = self._zeroconf
        assert zeroconf is not None
        self.stats.resolves += 1
        try:
            info = AsyncServiceInfo(SERVICE_TYPE, name)
            await info.async_request(zeroconf, RESOLVE_TIMEOUT_MS)
        except (OSError, ValueError, RuntimeError):
            self.stats.resolve_failures += 1
            _LOGGER.debug("Unable to resolve AirPlay service %s", name, exc_info=True)
        finally:
            if self._tasks.get(name) is asyncio.current_task():
                del self._tasks[name]
        if self._running and name in self._services:
            self._refresh(name)
            self._schedule_expiry_check()

    # Cache interpretation -----------------------------------------------

    @callback
    def _current_txt(self, name: str, now: float) -> DNSText | None:
        """Return the TXT record currently in force for a service.

        That is the unexpired record that expires last. Creation time is not
        a safe guide: on a cache-flush answer (RFC 6762 section 10.2)
        zeroconf re-stamps the *superseded* record as created now with a
        1 s TTL, so it can look newer than its replacement. Ties go to the
        record added to the cache last.
        """
        assert self._zeroconf is not None
        current: DNSText | None = None
        current_expiry = 0.0
        for record in self._zeroconf.cache.async_all_by_details(
            name, _TYPE_TXT, _CLASS_IN
        ):
            if not isinstance(record, DNSText) or record.is_expired(now):
                continue
            expiry = record.get_expiration_time(100)
            if current is None or expiry >= current_expiry:
                current, current_expiry = record, expiry
        return current

    @callback
    def _refresh(self, name: str) -> None:
        """Rebuild one receiver from the cache, or drop it if its TXT lapsed."""
        assert self._zeroconf is not None
        now = current_time_millis()
        txt = self._current_txt(name, now)
        if txt is None:
            self._set_receiver(name, None, "no valid TXT record (expired or missing)")
            return
        # Addresses are best effort: they only help an IP-based setup lookup.
        info = AsyncServiceInfo(SERVICE_TYPE, name)
        info.load_from_cache(self._zeroconf, now)
        addresses = tuple(info.parsed_scoped_addresses())
        if not addresses and (previous := self.receivers.get(name)):
            addresses = previous.addresses
        self._set_receiver(
            name,
            receiver_from_properties(name, parse_txt(txt.text), addresses),
            f"valid for {txt.get_remaining_ttl(now):.0f} s",
        )

    @callback
    def _set_receiver(self, name: str, receiver: Receiver | None, reason: str) -> None:
        previous = self.receivers.get(name)
        if previous == receiver:
            return
        if receiver is None:
            assert previous is not None
            del self.receivers[name]
            _LOGGER.debug("%s: gone, %s", previous.name, reason)
        else:
            self.receivers[name] = receiver
            if previous is None:
                _LOGGER.debug(
                    "%s: advertising, %s, identity %s, model %s, addresses %s, %s",
                    receiver.name,
                    receiver.describe_flags(),
                    receiver.unique_id,
                    receiver.model or "unknown",
                    ", ".join(receiver.addresses) or "none",
                    reason,
                )
            elif previous.flags != receiver.flags:
                _LOGGER.debug(
                    "%s: %s -> %s",
                    receiver.name,
                    previous.describe_flags(),
                    receiver.describe_flags(),
                )
            else:
                _LOGGER.debug(
                    "%s: advertisement details changed (addresses %s)",
                    receiver.name,
                    ", ".join(receiver.addresses) or "none",
                )
        self._notify()

    # Expiry scheduling ---------------------------------------------------

    @callback
    def _schedule_expiry_check(self) -> None:
        """Wake when the earliest tracked TXT record is due to expire."""
        if self._expiry_timer is not None:
            self._expiry_timer.cancel()
            self._expiry_timer = None
        if not self._running or self._zeroconf is None:
            return
        now = current_time_millis()
        self._expiries = {
            name: txt.get_expiration_time(100)
            for name in self._services
            if (txt := self._current_txt(name, now)) is not None
        }
        if not self._expiries:
            return
        delay = max(MIN_EXPIRY_CHECK, (min(self._expiries.values()) - now) / 1000)
        self._expiry_timer = self.hass.loop.call_later(delay, self._expiry_check)

    @callback
    def _expiry_check(self) -> None:
        self._expiry_timer = None
        if not self._running:
            return
        now = current_time_millis()
        due = {
            name
            for name, expiry in self._expiries.items()
            if expiry <= now + _EXPIRY_TOLERANCE_MS
        }
        before = set(self.receivers)
        for name in tuple(self._services):
            self._refresh(name)
        self.stats.expirations += len(before - set(self.receivers))
        for name in due:
            if (receiver := self.receivers.get(name)) and (
                txt := self._current_txt(name, now)
            ):
                _LOGGER.debug(
                    "%s: announcement renewed in the background, valid for %.0f s",
                    receiver.name,
                    txt.get_remaining_ttl(now),
                )
        self._schedule_expiry_check()


@callback
def async_get_browser(hass: HomeAssistant) -> AirPlayBrowser:
    """Return the browser shared by this Home Assistant instance."""
    if (browser := hass.data.get(DATA_BROWSER)) is None:
        browser = hass.data[DATA_BROWSER] = AirPlayBrowser(hass)

        async def _async_shutdown(_: Event) -> None:
            await browser.async_shutdown()

        hass.bus.async_listen_once(EVENT_HOMEASSISTANT_STOP, _async_shutdown)
    return browser


async def async_discover(hass: HomeAssistant, listen: float) -> list[Receiver]:
    """Return currently advertised receivers for a setup form.

    When the shared browser has already been listening for ``listen``
    seconds, its view is current and no wait is needed.
    """
    browser = async_get_browser(hass)
    await browser.async_acquire()
    try:
        if (remaining := listen - browser.uptime) > 0:
            await asyncio.sleep(remaining)
        return list(browser.receivers.values())
    finally:
        await browser.async_release(linger=DISCOVERY_LINGER)
