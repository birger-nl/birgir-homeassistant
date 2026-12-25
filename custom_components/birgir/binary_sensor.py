"""Inzet actief, and whether the stream is open."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from homeassistant.components.binary_sensor import (
    BinarySensorDeviceClass,
    BinarySensorEntity,
)
from homeassistant.const import EntityCategory
from homeassistant.core import CALLBACK_TYPE, HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.event import async_track_point_in_utc_time

from . import BirgirConfigEntry
from .const import ACTIVE_FOR
from .entity import BirgirEntity
from .follower import Follower, received_at


async def async_setup_entry(
    hass: HomeAssistant,
    entry: BirgirConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Both for every followed kazerne or filter."""
    for follower in entry.runtime_data.followers:
        async_add_entities(
            [InzetActief(follower), Verbinding(follower)],
            config_subentry_id=follower.id,
        )


class InzetActief(BirgirEntity, BinarySensorEntity):
    """On for ten minutes after a P1 or P2."""

    def __init__(self, follower: Follower) -> None:
        """One per device."""
        super().__init__(follower, "inzet_actief")
        self._off_later: CALLBACK_TYPE | None = None

    async def async_added_to_hass(self) -> None:
        """An inzet of just before a restart is still active."""
        await super().async_added_to_hass()
        self.async_on_remove(self._cancel)
        self._plan()

    @property
    def is_on(self) -> bool:
        """Whether there is one."""
        return self.follower.active is not None

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Which, and until when."""
        if (active := self.follower.active) is None:
            return {}
        return {
            "code": active["code"],
            "until": (received_at(active) + ACTIVE_FOR).isoformat(),
        }

    @callback
    def _update(self) -> None:
        self._plan()
        super()._update()

    @callback
    def _plan(self) -> None:
        self._cancel()
        if active := self.follower.active:
            self._off_later = async_track_point_in_utc_time(
                self.hass, self._off, received_at(active) + ACTIVE_FOR
            )

    @callback
    def _off(self, _now: datetime) -> None:
        self._off_later = None
        self.async_write_ha_state()

    @callback
    def _cancel(self) -> None:
        if self._off_later:
            self._off_later()
            self._off_later = None


class Verbinding(BirgirEntity, BinarySensorEntity):
    """Whether meldingen come in: worth a warning of your own."""

    _attr_device_class = BinarySensorDeviceClass.CONNECTIVITY
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(self, follower: Follower) -> None:
        """One per device."""
        super().__init__(follower, "verbinding")

    @property
    def is_on(self) -> bool:
        """Open."""
        return self.follower.connected
