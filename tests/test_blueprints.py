"""The blueprints, run by Home Assistant itself."""

import asyncio
import shutil
from datetime import UTC, datetime
from pathlib import Path

import pytest
from homeassistant.components.light import ColorMode
from homeassistant.config_entries import ConfigEntryState
from homeassistant.helpers import device_registry as dr
from homeassistant.setup import async_setup_component
from pytest_homeassistant_custom_component.common import (
    MockConfigEntry,
    async_mock_service,
)

from .conftest import melding, until

ROOT = Path(__file__).parent.parent / "blueprints" / "automation" / "birgir"


@pytest.fixture
async def alarm(hass, running, tmp_path):
    """Set up `licht_en_stem` with a lamp and a satellite."""
    hass.config.config_dir = str(tmp_path)
    shutil.copytree(ROOT, tmp_path / "blueprints" / "automation" / "birgir")
    hass.states.async_set(
        "light.hal",
        "off",
        {"supported_color_modes": [ColorMode.HS], "supported_features": 0},
    )
    assert await async_setup_component(hass, "scene", {"scene": []})
    calls = {
        "light": async_mock_service(hass, "light", "turn_on"),
        "say": async_mock_service(hass, "assist_satellite", "announce"),
    }
    events = [s.entity_id for s in hass.states.async_all("event")]

    async def setup(**inputs):
        assert await async_setup_component(
            hass,
            "automation",
            {
                "automation": {
                    "id": "alarm",
                    "use_blueprint": {
                        "path": "birgir/licht_en_stem.yaml",
                        "input": {
                            "meldingen": events,
                            "lampen": ["light.hal"],
                            "satellieten": ["assist_satellite.woonkamer"],
                            "duur": 5,
                            "stil": False,
                            **inputs,
                        },
                    },
                }
            },
        )
        await hass.async_block_till_done()
        assert hass.states.async_all("automation")[0].state == "on"
        return calls

    return setup


async def test_light_first_then_voice_with_the_place(hass, birgir, alarm) -> None:
    """The lamps do not wait; the voice does, and then says where."""
    calls = await alarm()
    birgir.push(
        melding(
            "aaa111",
            located=False,
            spoken="Prio 1, brandweer. Ongeval wegvervoer, auto.",
        )
    )
    await until(lambda: calls["light"])
    assert calls["light"][0].data["rgb_color"] == [255, 40, 20]
    await asyncio.sleep(0.1)
    assert not calls["say"]

    birgir.push(melding("aaa111"), "page.enriched")
    await until(lambda: calls["say"])
    assert calls["say"][0].data["message"].endswith("Oudhuizerstraat in Klarenbeek.")
    assert hass.states.async_entity_ids("scene")


async def test_once_per_inzet_and_from_the_priority(hass, birgir, alarm) -> None:
    """P2 stays quiet; the same inzet as P1 does not; its next melding does, and so does the other followed filter."""
    calls = await alarm()
    birgir.push(melding("aaa111", incident="x", priority="med", priorityLabel="P2"))
    birgir.push(melding("bbb222", incident="x"))
    await until(lambda: calls["say"])
    birgir.push(melding("ccc333", incident="x"))
    birgir.push(melding("bbb222", incident="x"), source="filter:abc123")
    await asyncio.sleep(0.3)
    assert len(calls["say"]) == 1


async def test_quiet_at_night_keeps_the_lamps(hass, birgir, alarm) -> None:
    """Quiet all day, so that the test's clock does not matter."""
    calls = await alarm(stil=True, stil_van="00:00:00", stil_tot="23:59:59")
    birgir.push(melding("aaa111"))
    await until(lambda: calls["light"])
    await asyncio.sleep(0.2)
    assert not calls["say"] or datetime.now(UTC).strftime("%M:%S") == "59:59"


NOWHERE = {
    "street": None,
    "place": None,
    "image": None,
    "latitude": None,
    "longitude": None,
    "located": False,
}


async def test_only_nearby_waits_for_the_place(hass, birgir, alarm) -> None:
    """Nothing until it is known where; then only within the distance, once, whether or not the place came later."""
    hass.config.latitude, hass.config.longitude = 52.18, 6.07
    calls = await alarm(afstand=2)
    # No place at all, too far away, and near.
    birgir.push(melding("aaa111", **NOWHERE))
    await asyncio.sleep(0.1)
    birgir.push(melding("aaa111", **{**NOWHERE, "located": True}), "page.enriched")
    birgir.push(melding("bbb222", latitude=52.3))
    birgir.push(melding("ccc333", **NOWHERE))
    await asyncio.sleep(0.3)
    assert not calls["light"]
    birgir.push(melding("ccc333"), "page.enriched")
    await until(lambda: calls["say"])
    # Located from the start, after one that was not: both triggers see it, one signal.
    birgir.push(melding("ddd444", **NOWHERE))
    await asyncio.sleep(0.1)
    birgir.push(melding("eee555"))
    await until(lambda: len(calls["say"]) == 2)
    await asyncio.sleep(0.2)
    assert len(calls["light"]) == len(calls["say"]) == 2


async def test_without_a_distance_the_place_signals_nothing(
    hass, birgir, alarm
) -> None:
    """The second trigger is only there for the distance."""
    calls = await alarm()
    birgir.push(melding("aaa111", **NOWHERE))
    await until(lambda: calls["light"])
    birgir.push(melding("aaa111"), "page.enriched")
    await until(lambda: calls["say"])
    await asyncio.sleep(0.2)
    assert len(calls["light"]) == len(calls["say"]) == 1


async def test_only_these_soorten_in_their_colour(hass, birgir, alarm) -> None:
    """Fire stays quiet; a traffic accident has the colour of hulpverlening."""
    calls = await alarm(soorten=["verkeer"], per_soort=True)
    birgir.push(melding("aaa111", soort="brand"))
    birgir.push(melding("bbb222", soort=None))
    await asyncio.sleep(0.2)
    assert not calls["light"]
    birgir.push(melding("ccc333"))
    await until(lambda: calls["light"])
    assert calls["light"][0].data["rgb_color"] == [255, 130, 0]


async def test_the_test_button_passes_every_choice(hass, birgir, alarm) -> None:
    """Whatever was chosen, the lamps and the voice can be tried."""
    calls = await alarm(prioriteit="rea", soorten=["dier"], afstand=1)
    button = hass.states.async_entity_ids("button")[0]
    await hass.services.async_call(
        "button", "press", {"entity_id": button}, blocking=True
    )
    await until(lambda: calls["say"])
    assert calls["light"][0].data["rgb_color"] == [255, 40, 20]
    assert calls["say"][0].data["message"].startswith("Proefmelding.")


async def test_the_phone_is_told_and_then_told_where(
    hass, birgir, running, tmp_path, monkeypatch
) -> None:
    """Two notifications with one tag, so that the second replaces the first."""
    hass.config.config_dir = str(tmp_path)
    shutil.copytree(ROOT, tmp_path / "blueprints" / "automation" / "birgir")
    assert await async_setup_component(hass, "mobile_app", {})
    app = MockConfigEntry(domain="mobile_app", state=ConfigEntryState.LOADED)
    app.add_to_hass(hass)
    phone = dr.async_get(hass).async_get_or_create(
        config_entry_id=app.entry_id, identifiers={("mobile_app", "phone")}
    )
    action = "homeassistant.components.mobile_app.device_action"
    monkeypatch.setattr(f"{action}.webhook_id_from_device_id", lambda *_: "hook")
    monkeypatch.setattr(f"{action}.get_notify_service", lambda *_: "mobile_app_phone")
    told = async_mock_service(hass, "notify", "mobile_app_phone")
    config = {
        "id": "phone",
        "use_blueprint": {
            "path": "birgir/telefoon.yaml",
            "input": {
                "meldingen": [s.entity_id for s in hass.states.async_all("event")],
                "telefoon": phone.id,
                "prioriteit": "high",
            },
        },
    }
    assert await async_setup_component(hass, "automation", {"automation": config})
    await hass.async_block_till_done()
    assert hass.states.async_all("automation")[0].state == "on"

    hass.config.latitude, hass.config.longitude = 52.18, 6.07
    birgir.push(melding("low111", priority="low", priorityLabel="P3"))
    birgir.push(melding("aaa111", **NOWHERE))
    await until(lambda: told)
    assert told[0].data["title"] == "P1 · Ongeval wegvervoer (auto)"
    assert told[0].data["message"].startswith("P 1 Ongeval")
    birgir.push(melding("aaa111"), "page.enriched")
    await until(lambda: len(told) == 2)
    assert told[1].data["message"] == "Oudhuizerstraat, Klarenbeek · 1,1 km van huis"
    data = told[1].data["data"]
    assert data["tag"] == told[0].data["data"]["tag"] == "birgir-aaa111"
    assert data["url"] == "https://birgir.nl/m/aaa111?via=ha"
    assert data["image"] == "https://birgir.nl/m/aaa111/kaart.png"
