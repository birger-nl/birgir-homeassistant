"""Every inzet as a pin on Home Assistant's own map."""

from __future__ import annotations

from datetime import timedelta
from typing import Any

from homeassistant.components.geo_location import GeolocationEvent
from homeassistant.const import UnitOfLength
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.util import dt as dt_util

from . import BirgirConfigEntry, BirgirData
from .const import DOMAIN
from .follower import Melding, incident_key, received_at, summary

ICONS = {
    "fire": "mdi:fire",
    "ambulance": "mdi:ambulance",
    "police": "mdi:police-badge",
    "knrm": "mdi:ferry",
}

SOORT_ICONS = {
    "verkeer": "mdi:car-emergency",
    "water": "mdi:waves",
    "storm": "mdi:weather-windy",
    "dier": "mdi:paw",
    "stof": "mdi:gas-cylinder",
    "oms": "mdi:smoke-detector-variant-alert",
}


async def async_setup_entry(
    hass: HomeAssistant,
    entry: BirgirConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Pins come and go with the inzetten."""
    pins = Pins(hass, entry.runtime_data, async_add_entities)
    pins.update()
    for follower in entry.runtime_data.followers:
        entry.async_on_unload(follower.listen(pins.update))


class Pins:
    """One pin per inzet, also when several followed kazernes went to it."""

    def __init__(
        self,
        hass: HomeAssistant,
        data: BirgirData,
        async_add_entities: AddConfigEntryEntitiesCallback,
    ) -> None:
        """Start without pins."""
        self._hass = hass
        self._data = data
        self._add = async_add_entities
        self._pins: dict[str, Inzet] = {}

    @callback
    def update(self) -> None:
        """Add, move and take away."""
        since = dt_util.utcnow() - timedelta(days=self._data.map_days)
        wanted: dict[str, tuple[Melding, list[str]]] = {}
        for follower in self._data.followers:
            for melding in follower.inzetten:
                if received_at(melding) < since or melding.get("latitude") is None:
                    continue
                key = incident_key(melding)
                if key in wanted:
                    wanted[key][1].append(follower.title)
                else:
                    wanted[key] = (melding, [follower.title])

        for key in [k for k in self._pins if k not in wanted]:
            pin = self._pins.pop(key)
            self._hass.async_create_task(pin.async_remove(force_remove=True))
        new = []
        for key, (melding, followed) in wanted.items():
            if pin := self._pins.get(key):
                pin.show(melding, followed)
            else:
                self._pins[key] = pin = Inzet(self._hass, melding, followed)
                new.append(pin)
        if new:
            self._add(new)


class Inzet(GeolocationEvent):
    """A pin. Without a unique id: it would leave a line in the registry for every inzet."""

    _attr_should_poll = False
    _attr_source = DOMAIN
    _attr_unit_of_measurement = UnitOfLength.KILOMETERS

    def __init__(
        self, hass: HomeAssistant, melding: Melding, followed: list[str]
    ) -> None:
        """Stand where the melding is."""
        self.hass = hass
        self._melding = melding
        self._followed = followed
        self._place()

    @callback
    def show(self, melding: Melding, followed: list[str]) -> None:
        """Take what is now known about it."""
        if melding == self._melding and followed == self._followed:
            return
        self._melding = melding
        self._followed = followed
        self._place()
        if self.platform is not None and self.entity_id:
            self.async_write_ha_state()

    def _place(self) -> None:
        melding = self._melding
        self._attr_latitude = melding["latitude"]
        self._attr_longitude = melding["longitude"]
        self._attr_distance = self.hass.config.distance(
            melding["latitude"], melding["longitude"]
        )
        label = melding.get("priorityLabel")
        self._attr_name = f"{label} {melding['title']}" if label else melding["title"]
        self._attr_icon = SOORT_ICONS.get(
            melding.get("soort") or "",
            ICONS.get(melding.get("service") or "", "mdi:alarm-light"),
        )

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """The melding, and which followed kazernes went."""
        details = summary(self._melding)
        for field in ("spoken", "located", "is_repositioning", "image"):
            details.pop(field)
        return {
            **details,
            "precise": self._melding.get("precise", False),
            "followed": self._followed,
        }
