"""Birgir P2000: meldingen of your kazerne, pushed to Home Assistant."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from homeassistant.components.http import StaticPathConfig
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.typing import ConfigType
from homeassistant.loader import async_get_integration

from .api import BirgirAuthError, BirgirClient, BirgirError
from .const import (
    CARD_URL,
    CONF_MAP_DAYS,
    CONF_TOKENS,
    CONF_URL,
    DEFAULT_MAP_DAYS,
    DOMAIN,
    PLATFORMS,
)
from .follower import Follower

CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)


@dataclass
class BirgirData:
    """What the platforms share."""

    client: BirgirClient
    map_days: int
    followers: list[Follower] = field(default_factory=list)


type BirgirConfigEntry = ConfigEntry[BirgirData]


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    """Serve the card, so that nobody has to add a dashboard resource."""
    if hass.http is None:
        return True
    version = str((await async_get_integration(hass, DOMAIN)).version)
    path = Path(__file__).parent / "frontend" / "birgir-card.js"
    await hass.http.async_register_static_paths(
        [StaticPathConfig(CARD_URL, str(path), True)]
    )
    if "frontend" in hass.config.components:
        from homeassistant.components.frontend import add_extra_js_url

        add_extra_js_url(hass, f"{CARD_URL}?v={version}")
    return True


async def async_setup_entry(hass: HomeAssistant, entry: BirgirConfigEntry) -> bool:
    """Open a stream for every kazerne and filter."""
    version = str((await async_get_integration(hass, DOMAIN)).version)

    @callback
    def keep(tokens: dict[str, Any]) -> None:
        hass.config_entries.async_update_entry(
            entry, data={**entry.data, CONF_TOKENS: tokens}
        )

    @callback
    def auth_failed() -> None:
        entry.async_start_reauth(hass)

    client = BirgirClient(
        async_get_clientsession(hass),
        entry.data[CONF_URL],
        version,
        entry.data[CONF_TOKENS],
        keep,
    )
    data = BirgirData(client, int(entry.options.get(CONF_MAP_DAYS, DEFAULT_MAP_DAYS)))
    for subentry in entry.subentries.values():
        follower = Follower(
            hass,
            client,
            subentry.subentry_id,
            subentry.title,
            dict(subentry.data),
            auth_failed,
        )
        try:
            # With the figures at hand every entity exists from the start; without a connection they come later.
            await follower.load()
        except BirgirAuthError as err:
            raise ConfigEntryAuthFailed from err
        except BirgirError:
            pass
        data.followers.append(follower)
    entry.runtime_data = data

    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    for follower in data.followers:
        entry.async_on_unload(follower.start())
        entry.async_create_background_task(
            hass, follower.run(), f"birgir stream {follower.title}"
        )

    # Saving refreshed tokens is an update too; only a change of what is followed or shown needs a reload.
    before = _shape(entry)

    async def updated(hass: HomeAssistant, changed: BirgirConfigEntry) -> None:
        if _shape(changed) != before:
            hass.config_entries.async_schedule_reload(changed.entry_id)

    entry.async_on_unload(entry.add_update_listener(updated))
    return True


def _shape(entry: ConfigEntry) -> tuple[Any, ...]:
    return (
        dict(entry.options),
        {k: (s.title, dict(s.data)) for k, s in entry.subentries.items()},
    )


async def async_unload_entry(hass: HomeAssistant, entry: BirgirConfigEntry) -> bool:
    """Close the streams and take the entities away."""
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
