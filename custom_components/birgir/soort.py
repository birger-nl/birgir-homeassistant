"""What a brandweer melding is about, as Birgir names it."""

from __future__ import annotations

from typing import Any

SERVICE_ICONS = {
    "fire": "mdi:fire-truck",
    "ambulance": "mdi:ambulance",
    "police": "mdi:police-badge",
    "knrm": "mdi:ferry",
}

# The codes are Birgir's and never change; the names are those in its app.
SOORTEN = {
    "brand": ("Brand", "mdi:fire"),
    "oms": ("Automatische melding", "mdi:smoke-detector-variant-alert"),
    "stof": ("Gas en gevaarlijke stof", "mdi:gas-cylinder"),
    "verkeer": ("Verkeersongeval", "mdi:car-emergency"),
    "water": ("Waterongeval", "mdi:waves"),
    "storm": ("Storm en wateroverlast", "mdi:weather-windy"),
    "dier": ("Dier", "mdi:paw"),
    "hulp": ("Technische hulp", "mdi:tools"),
    "ambu": ("Ambulance-assistentie", "mdi:medical-bag"),
}


def soort_name(melding: dict[str, Any]) -> str | None:
    """Its name, or None when it says nothing: overig, geen, onbekend, another dienst."""
    return SOORTEN.get(melding.get("soort") or "", (None, None))[0]


def icon(melding: dict[str, Any]) -> str:
    """What it is about, else whose it is."""
    if known := SOORTEN.get(melding.get("soort") or ""):
        return known[1]
    return SERVICE_ICONS.get(melding.get("service") or "", "mdi:alarm-light")
