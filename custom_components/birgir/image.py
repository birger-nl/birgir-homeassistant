"""The map card of the last melding."""

from __future__ import annotations

from homeassistant.components.image import ImageEntity
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.util import dt as dt_util

from . import BirgirConfigEntry
from .api import BirgirError
from .entity import BirgirEntity
from .follower import Follower, Melding


async def async_setup_entry(
    hass: HomeAssistant,
    entry: BirgirConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """One per followed kazerne or filter."""
    for follower in entry.runtime_data.followers:
        async_add_entities([Kaart(hass, follower)], config_subentry_id=follower.id)


class Kaart(BirgirEntity, ImageEntity):
    """The newest melding with a place, on the map."""

    _attr_content_type = "image/png"

    def __init__(self, hass: HomeAssistant, follower: Follower) -> None:
        """Start with the melding that is there."""
        ImageEntity.__init__(self, hass)
        BirgirEntity.__init__(self, follower, "kaart")
        self._shown: Melding | None = None
        self._bytes: bytes | None = None
        self._take()

    @callback
    def _take(self) -> bool:
        """Whether there is another card to show: another melding, or this one with more known about it."""
        last = self.follower.last
        if last is None or not last.get("image") or last == self._shown:
            return False
        self._shown = last
        self._bytes = None
        self._attr_image_last_updated = dt_util.utcnow()
        return True

    @callback
    def _update(self) -> None:
        if self._take():
            self.async_write_ha_state()

    async def async_image(self) -> bytes | None:
        """Fetched when somebody looks, then kept."""
        if self._bytes is None and (shown := self._shown):
            try:
                content = await self.follower.client.image(shown["image"])
            except BirgirError:
                return None
            if content and shown is self._shown:
                self._bytes = content
                self._attr_content_type = _type(content)
            return content
        return self._bytes


def _type(content: bytes) -> str:
    if content.startswith(b"\xff\xd8"):
        return "image/jpeg"
    if content[8:12] == b"WEBP":
        return "image/webp"
    return "image/png"
