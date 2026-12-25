"""Diagnostics to attach to an issue: no tokens, no names of filters."""

from __future__ import annotations

from typing import Any

from homeassistant.core import HomeAssistant

from . import BirgirConfigEntry


async def async_get_config_entry_diagnostics(
    hass: HomeAssistant, entry: BirgirConfigEntry
) -> dict[str, Any]:
    """How the streams are doing."""
    data = entry.runtime_data
    return {
        "map_days": data.map_days,
        "followed": [
            {
                "kind": f.source.split(":", 1)[0],
                "connected": f.connected,
                "loaded": f.loaded,
                "meldingen": len(f.meldingen),
                "newest": f.last["receivedAt"] if f.last else None,
                "vehicles": len((f.kazerne or {}).get("vehicles", [])),
            }
            for f in data.followers
        ],
    }
