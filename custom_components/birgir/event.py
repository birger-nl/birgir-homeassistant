"""Nieuwe melding: the entity automations listen to."""

from __future__ import annotations

from typing import Any

from homeassistant.components.event import EventEntity
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import BirgirConfigEntry
from .const import EVENT_TYPES, NO_PRIORITY
from .entity import BirgirEntity
from .follower import Follower, Melding, summary


async def async_setup_entry(
    hass: HomeAssistant,
    entry: BirgirConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """One per followed kazerne or filter."""
    for follower in entry.runtime_data.followers:
        async_add_entities([NieuweMelding(follower)], config_subentry_id=follower.id)


class NieuweMelding(BirgirEntity, EventEntity):
    """Fires at once for every new melding.

    The place often follows a few seconds later. It then changes this entity's attributes (`located` becomes true)
    and never its state, so an automation runs once and can wait for the place.
    """

    _attr_event_types = EVENT_TYPES
    _unrecorded_attributes = frozenset({"spoken", "image", "url", "text"})

    def __init__(self, follower: Follower) -> None:
        """Start without a melding."""
        super().__init__(follower, "melding")
        self._code: str | None = None
        self._details: dict[str, Any] = {}

    async def async_added_to_hass(self) -> None:
        """Listen for what may set something off, besides the changes."""
        await super().async_added_to_hass()
        self.async_on_remove(self.follower.listen_signal(self._signal))

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """The melding as it is now."""
        return self._details

    @callback
    def _signal(self, melding: Melding, extra: dict[str, Any]) -> None:
        self._code = melding["code"]
        self._details = summary(self.follower.hass, melding)
        self._trigger_event(melding.get("priority") or NO_PRIORITY, extra)
        self.async_write_ha_state()

    @callback
    def _update(self) -> None:
        if self._code is None:
            return
        for melding in self.follower.meldingen:
            if melding["code"] == self._code:
                details = summary(self.follower.hass, melding)
                if details != self._details:
                    self._details = details
                    self.async_write_ha_state()
                return
