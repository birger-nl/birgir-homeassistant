"""The last melding, and a kazerne's figures."""

from __future__ import annotations

from typing import Any

from homeassistant.components.sensor import SensorEntity, SensorStateClass
from homeassistant.const import UnitOfTime
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import BirgirConfigEntry
from .entity import BirgirEntity
from .follower import Follower, summary
from .soort import icon


async def async_setup_entry(
    hass: HomeAssistant,
    entry: BirgirConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """The last melding for all, the figures for a kazerne; a new vehicle gets its sensor when it appears."""
    for follower in entry.runtime_data.followers:
        async_add_entities([LaatsteMelding(follower)], config_subentry_id=follower.id)
        if follower.number is None:
            continue
        async_add_entities(
            [DagenZonderIncident(follower)], config_subentry_id=follower.id
        )
        _follow_vehicles(entry, follower, async_add_entities)


def _follow_vehicles(
    entry: BirgirConfigEntry,
    follower: Follower,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    known: set[str] = set()

    @callback
    def add_new() -> None:
        numbers = [v["number"] for v in (follower.kazerne or {}).get("vehicles", [])]
        if new := [n for n in numbers if n not in known]:
            known.update(new)
            async_add_entities(
                [Voertuig(follower, n) for n in new], config_subentry_id=follower.id
            )

    add_new()
    entry.async_on_unload(follower.listen(add_new))


class LaatsteMelding(BirgirEntity, SensorEntity):
    """What the last melding was, with the list the card draws."""

    _unrecorded_attributes = frozenset({"meldingen", "url", "image", "birgir_url"})

    def __init__(self, follower: Follower) -> None:
        """One per device."""
        super().__init__(follower, "laatste_melding")

    @property
    def available(self) -> bool:
        """Known once the list was read; a lost connection keeps what is there."""
        return self.follower.loaded

    @property
    def native_value(self) -> str | None:
        """Its title; a state holds 255 characters."""
        last = self.follower.last
        return last["title"][:255] if last else None

    @property
    def icon(self) -> str | None:
        """What it is about."""
        last = self.follower.last
        return icon(last) if last else None

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """The melding, and the newest inzetten."""
        last = self.follower.last
        return {
            **(summary(self.follower.hass, last) if last else {}),
            "meldingen": self.follower.list_attributes(),
            "birgir_url": self.follower.url,
        }


class DagenZonderIncident(BirgirEntity, SensorEntity):
    """As on the kazernescherm."""

    _attr_native_unit_of_measurement = UnitOfTime.DAYS
    _attr_state_class = SensorStateClass.MEASUREMENT

    def __init__(self, follower: Follower) -> None:
        """One per kazerne."""
        super().__init__(follower, "dagen_zonder_incident")

    @property
    def available(self) -> bool:
        """Known once the figures were read."""
        return self.follower.kazerne is not None

    @property
    def native_value(self) -> int | None:
        """Whole days."""
        return (self.follower.kazerne or {}).get("daysWithoutIncident")


class Voertuig(BirgirEntity, SensorEntity):
    """The inzetten of one vehicle this year."""

    _attr_native_unit_of_measurement = "inzetten"
    _attr_state_class = SensorStateClass.TOTAL

    def __init__(self, follower: Follower, number: str) -> None:
        """One per vehicle of the kazerne."""
        super().__init__(follower, "voertuig")
        self._number = number
        self._attr_unique_id = f"{follower.id}_voertuig_{number}"
        self._attr_translation_placeholders = {"number": number}

    @property
    def _vehicle(self) -> dict[str, Any] | None:
        vehicles = (self.follower.kazerne or {}).get("vehicles", [])
        return next((v for v in vehicles if v["number"] == self._number), None)

    @property
    def available(self) -> bool:
        """Gone when the vehicle left the kazerne."""
        return self._vehicle is not None

    @property
    def native_value(self) -> int | None:
        """This year."""
        return self._vehicle["year"] if self._vehicle else None

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Its number, type and this month's inzetten."""
        vehicle = self._vehicle or {}
        return {
            "number": self._number,
            "type": vehicle.get("type"),
            "month": vehicle.get("month"),
        }
