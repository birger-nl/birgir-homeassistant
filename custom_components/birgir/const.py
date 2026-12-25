"""Constants of the Birgir integration."""

from datetime import timedelta

from homeassistant.const import Platform

DOMAIN = "birgir"
BASE_URL = "https://birgir.nl"
CLIENT_ID = "birgir-homeassistant"
SCOPE = "birgir.home-assistant offline_access"

PLATFORMS = [
    Platform.BINARY_SENSOR,
    Platform.BUTTON,
    Platform.EVENT,
    Platform.GEO_LOCATION,
    Platform.IMAGE,
    Platform.SENSOR,
]

CONF_URL = "url"
CONF_TOKENS = "tokens"
CONF_SOURCE = "source"
CONF_NUMBER = "number"
CONF_MAP_DAYS = "map_days"

KAZERNE = "kazerne"
FILTER = "filter"

# What the integration follows at most: each holds one open stream.
MAX_FOLLOWED = 10

DEFAULT_MAP_DAYS = 7
MAX_MAP_DAYS = 30

# A melding older than this when it arrives (after an outage) is shown, but signals nothing.
SIGNAL_MAX_AGE = timedelta(minutes=5)

# How long "Inzet actief" stays on after a P1 or P2.
ACTIVE_FOR = timedelta(minutes=10)
ACTIVE_PRIORITIES = ("rea", "high", "med")

# The priorities as event types; NO_PRIORITY for a melding without one.
NO_PRIORITY = "none"
EVENT_TYPES = ["rea", "high", "med", "low", NO_PRIORITY]
PRIORITY_RANK = {"rea": 4, "high": 3, "med": 2, "low": 1}

# How many inzetten the list attribute holds, for the card.
LIST_LENGTH = 10

CARD_URL = "/birgir/birgir-card.js"
