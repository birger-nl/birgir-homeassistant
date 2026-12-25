"""Proefmelding: try the lamps and the voice without waiting for a melding."""

from __future__ import annotations

from homeassistant.components.button import ButtonEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import BirgirConfigEntry
from .entity import BirgirEntity
from .follower import Follower


async def async_setup_entry(
    hass: HomeAssistant,
    entry: BirgirConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """One per followed kazerne or filter."""
    for follower in entry.runtime_data.followers:
        async_add_entities([Proefmelding(follower)], config_subentry_id=follower.id)


class Proefmelding(BirgirEntity, ButtonEntity):
    """Sets off what "Nieuwe melding" sets off. Works without a connection: nothing goes to Birgir."""

    def __init__(self, follower: Follower) -> None:
        """One per device."""
        super().__init__(follower, "proefmelding")

    async def async_press(self) -> None:
        """Signal it."""
        self.follower.try_out()
