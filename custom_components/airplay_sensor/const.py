"""Constants for AirPlay Sensor."""

from typing import Final

DOMAIN: Final = "airplay_sensor"
SERVICE_TYPE: Final = "_airplay._tcp.local."

CONF_IDENTIFIER: Final = "identifier"
CONF_SERVICE_NAME: Final = "service_name"
CONF_DEVICE_ID: Final = "device_id"
CONF_NAME: Final = "name"
CONF_MODEL: Final = "model"

# Upper bound for one on-demand SRV/TXT/A query when a service appears or changes.
RESOLVE_TIMEOUT_MS: Final = 3000
# How long the setup form listens when no browser has been running yet.
DISCOVERY_TIMEOUT: Final = 4.0
# How long an otherwise idle browser keeps listening after a setup form.
DISCOVERY_LINGER: Final = 300.0
# Smallest delay before re-checking cache validity, so a record expiring in the
# same millisecond cannot busy-loop the event loop.
MIN_EXPIRY_CHECK: Final = 0.25
