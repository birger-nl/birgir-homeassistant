"""What every entity of a followed kazerne or filter shares."""

from __future__ import annotations

from homeassistant.core import callback
from homeassistant.helpers.entity import Entity

from .follower import Follower


class BirgirEntity(Entity):
    """An entity that follows its device's stream."""

    _attr_has_entity_name = True
    _attr_should_poll = False

    def __init__(self, follower: Follower, key: str) -> None:
        """Belong to the follower's device."""
        self.follower = follower
        self._attr_translation_key = key
        self._attr_unique_id = f"{follower.id}_{key}"
        self._attr_device_info = follower.device_info

    async def async_added_to_hass(self) -> None:
        """Follow the changes."""
        await super().async_added_to_hass()
        self.async_on_remove(self.follower.listen(self._update))

    @callback
    def _update(self) -> None:
        self.async_write_ha_state()
