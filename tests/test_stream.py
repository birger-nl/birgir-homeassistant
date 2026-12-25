"""What comes in over the stream, and what it sets off."""

from datetime import timedelta

import pytest
from homeassistant.components.image import async_get_image
from homeassistant.helpers import issue_registry as ir

from custom_components.birgir import follower as follower_module
from custom_components.birgir.diagnostics import async_get_config_entry_diagnostics

from .conftest import melding, until


def find(hass, domain: str, key: str):
    """The kazerne's entity by its translation key, whatever the language made of its name."""
    from homeassistant.helpers import entity_registry as er

    for item in er.async_get(hass).entities.values():
        if item.domain == domain and item.translation_key == key:
            subentry = item.config_subentry_id
            entry = hass.config_entries.async_get_entry(item.config_entry_id)
            if entry.subentries[subentry].subentry_type == "kazerne":
                return hass.states.get(item.entity_id)
    raise AssertionError(key)


async def test_a_new_melding_fires_at_once(hass, birgir, running) -> None:
    """The event, the sensor, the active inzet and the pin."""
    assert find(hass, "event", "melding").state == "unknown"
    birgir.push(melding("aaa111"))
    await until(lambda: find(hass, "event", "melding").state != "unknown")
    await hass.async_block_till_done()

    event = find(hass, "event", "melding")
    assert event.attributes["event_type"] == "high"
    assert event.attributes["code"] == "aaa111"
    assert event.attributes["first_of_incident"] is True
    assert event.attributes["url"] == "https://birgir.nl/m/aaa111?via=ha"
    last = find(hass, "sensor", "laatste_melding")
    assert last.state == "Ongeval wegvervoer (auto)"
    assert [m["code"] for m in last.attributes["meldingen"]] == ["aaa111"]
    assert find(hass, "binary_sensor", "inzet_actief").state == "on"
    (pin,) = hass.states.async_all("geo_location")
    assert pin.attributes["source"] == "birgir"
    assert pin.attributes["latitude"] == 52.17
    assert pin.attributes["icon"] == "mdi:car-emergency"
    assert pin.attributes["friendly_name"] == "P1 Ongeval wegvervoer (auto)"


async def test_the_place_follows_without_a_second_signal(hass, birgir, running) -> None:
    """Enriching changes attributes, never the event's state."""
    birgir.push(
        melding(
            "aaa111",
            located=False,
            latitude=None,
            longitude=None,
            place=None,
            street=None,
            image=None,
        )
    )
    await until(lambda: find(hass, "event", "melding").state != "unknown")
    before = find(hass, "event", "melding")
    assert before.attributes["located"] is False
    assert not hass.states.async_all("geo_location")

    birgir.push(melding("aaa111"), "page.enriched")
    await until(lambda: find(hass, "event", "melding").attributes["located"])
    await hass.async_block_till_done()
    after = find(hass, "event", "melding")
    assert after.state == before.state
    assert after.attributes["place"] == "Klarenbeek"
    assert len(hass.states.async_all("geo_location")) == 1


@pytest.mark.parametrize(
    ("item", "backfill"),
    [
        (melding("old111", ago=timedelta(minutes=30)), False),
        (melding("tst111", isTest=True), False),
        (melding("bck111"), True),
    ],
)
async def test_what_never_signals(hass, birgir, running, item, backfill) -> None:
    """What was missed in an outage, a test, and history processed again."""
    birgir.push(item, backfill=backfill)
    follower = running.runtime_data.followers[0]
    await until(lambda: item["code"] in follower._meldingen)
    await hass.async_block_till_done()
    assert find(hass, "event", "melding").state == "unknown"
    shown = find(hass, "sensor", "laatste_melding").attributes["meldingen"]
    assert [m["code"] for m in shown] == ([] if item["isTest"] else [item["code"]])


async def test_a_second_melding_of_the_inzet(hass, birgir, running) -> None:
    """It says so, and what the inzet's priority was; the list keeps one line and the pin stays one."""
    birgir.push(melding("aaa111", incident="x", priority="med", priorityLabel="P2"))
    birgir.push(melding("bbb222", incident="x", vehicles=["06-2671"]))
    await until(
        lambda: find(hass, "event", "melding").attributes.get("code") == "bbb222"
    )
    await hass.async_block_till_done()
    event = find(hass, "event", "melding")
    assert event.attributes["first_of_incident"] is False
    assert event.attributes["previous_priority"] == "med"
    (line,) = find(hass, "sensor", "laatste_melding").attributes["meldingen"]
    assert line["vehicles"] == ["06-3441", "06-2671"]
    assert line["priority_label"] == "P1"
    assert len(hass.states.async_all("geo_location")) == 1


async def test_one_pin_for_two_followed(hass, birgir, running) -> None:
    """The same inzet at the kazerne and in the filter."""
    birgir.push(melding("aaa111"))
    birgir.push(melding("aaa111"), source="filter:abc123")
    await until(
        lambda: (
            [s.attributes["followed"] for s in hass.states.async_all("geo_location")]
            == [["Brandweerkazerne Klarenbeek", "Branden"]]
        )
    )


async def test_a_removed_melding_goes_everywhere(hass, birgir, running) -> None:
    """Removed on request at Birgir."""
    birgir.push(melding("aaa111"))
    await until(lambda: hass.states.async_all("geo_location"))
    birgir.send(
        "station:1564", "page.removed", {"type": "page.removed", "code": "aaa111"}
    )
    await until(lambda: not hass.states.async_all("geo_location"))
    assert find(hass, "sensor", "laatste_melding").state == "unknown"


async def test_reopens_where_it_was(hass, birgir, running, monkeypatch) -> None:
    """The server ends a stream every 15 minutes; the next starts after the last event, and nothing is lost."""
    monkeypatch.setattr(follower_module, "BACKOFF", (0.01,))
    birgir.push(melding("aaa111"))
    await until(lambda: find(hass, "event", "melding").state != "unknown")
    position = birgir.position
    lists = len([r for r in birgir.requests if "/meldingen" in r])
    birgir.stream_headers.clear()
    birgir.end_streams()
    await until(lambda: len(birgir.stream_headers) == 2)
    assert str(position) in [h.get("Last-Event-ID") for h in birgir.stream_headers]
    assert lists == len([r for r in birgir.requests if "/meldingen" in r])
    await until(lambda: find(hass, "binary_sensor", "verbinding").state == "on")


async def test_resync_reads_the_list_and_signals_nothing(hass, birgir, running) -> None:
    """Too far behind to catch up."""
    birgir.meldingen["station:1564"] = [melding("ccc333")]
    birgir.send("station:1564", "resync")
    await until(lambda: find(hass, "sensor", "laatste_melding").state != "unknown")
    assert find(hass, "event", "melding").state == "unknown"


async def test_tokens_are_refreshed_and_kept(hass, birgir, running) -> None:
    """A token refused is refreshed once; the streams and entities stay as they are."""
    birgir.access = "expired"
    birgir.end_streams()
    await until(lambda: running.data["tokens"]["refresh_token"] == "refresh-1")
    await until(lambda: len(birgir.streams.get("station:1564", [])) == 1)
    assert birgir.refreshes == 1
    followers = running.runtime_data.followers
    await hass.async_block_till_done()
    assert running.runtime_data.followers is followers


async def test_a_deleted_filter_is_said(hass, birgir, running) -> None:
    """Not silently nothing."""
    birgir.gone.add("filter:abc123")
    birgir.end_streams()
    await until(lambda: ir.async_get(hass).issues)
    ((domain, issue),) = ir.async_get(hass).issues
    assert domain == "birgir"
    assert issue.startswith("gone_")


async def test_quiet_kazerne(hass, birgir, entry) -> None:
    """Its last uitruk shows however long ago; the figures are the server's; an old inzet has no pin."""
    birgir.meldingen["station:1564"] = [melding("old111", ago=timedelta(days=60))]
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert find(hass, "sensor", "laatste_melding").attributes["code"] == "old111"
    assert find(hass, "binary_sensor", "inzet_actief").state == "off"
    assert find(hass, "sensor", "dagen_zonder_incident").state == "5"
    vehicle = find(hass, "sensor", "voertuig")
    assert vehicle.state == "16"
    assert vehicle.attributes["month"] == 2
    assert not hass.states.async_all("geo_location")
    await hass.config_entries.async_unload(entry.entry_id)


async def test_starts_without_birgir(hass, birgir, entry, monkeypatch) -> None:
    """No connection at the start: the entities are there and fill later."""
    monkeypatch.setattr(follower_module, "BACKOFF", (0.01,))
    real = birgir.url
    hass.config_entries.async_update_entry(
        entry, data={**entry.data, "url": "http://127.0.0.1:1"}
    )
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert find(hass, "sensor", "laatste_melding").state == "unavailable"
    assert find(hass, "binary_sensor", "verbinding").state == "off"

    birgir.meldingen["station:1564"] = [melding("aaa111")]
    entry.runtime_data.client._url = real
    await until(lambda: find(hass, "binary_sensor", "verbinding").state == "on")
    await hass.async_block_till_done()
    assert find(hass, "sensor", "laatste_melding").state == "Ongeval wegvervoer (auto)"
    assert find(hass, "sensor", "voertuig").state == "16"
    await hass.config_entries.async_unload(entry.entry_id)


async def test_the_inzet_ends_after_ten_minutes(hass, birgir, running) -> None:
    """Off by itself, without anything coming in."""
    birgir.push(melding("aaa111", ago=timedelta(minutes=9, seconds=58)))
    await until(lambda: find(hass, "binary_sensor", "inzet_actief").state == "on")
    await until(lambda: find(hass, "binary_sensor", "inzet_actief").state == "off")


async def test_diagnostics_hold_no_secrets(hass, running) -> None:
    """They end up in a public issue."""
    text = str(await async_get_config_entry_diagnostics(hass, running))
    assert "access-1" not in text
    assert "Branden" not in text
    assert "'connected': True" in text


async def test_the_card_is_fetched_when_looked_at(hass, birgir, running) -> None:
    """The picture of the last melding, once, with the type it really has."""
    asked = []

    async def image(url: str) -> bytes:
        asked.append(url)
        return b"\xff\xd8jpeg"

    running.runtime_data.client.image = image
    birgir.push(melding("aaa111"))
    await until(lambda: find(hass, "image", "kaart").state != "unknown")
    assert not asked
    entity_id = find(hass, "image", "kaart").entity_id
    for _ in range(2):
        shown = await async_get_image(hass, entity_id)
        assert (shown.content, shown.content_type) == (b"\xff\xd8jpeg", "image/jpeg")
    assert asked == ["https://birgir.nl/m/aaa111/kaart.png"]


async def test_the_test_button(hass, birgir, running) -> None:
    """Sets off the event, says that it is a test, and is shown nowhere."""
    birgir.push(melding("aaa111"))
    await until(lambda: find(hass, "event", "melding").state != "unknown")
    before = find(hass, "event", "melding").state
    asked = len(birgir.requests)
    button = find(hass, "button", "proefmelding").entity_id
    await hass.services.async_call(
        "button", "press", {"entity_id": button}, blocking=True
    )
    await hass.async_block_till_done()

    event = find(hass, "event", "melding")
    assert event.state != before
    assert event.attributes["event_type"] == "high"
    assert event.attributes["is_test"] is True
    assert event.attributes["title"] == "Proefmelding"
    assert event.attributes["spoken"].startswith("Proefmelding.")
    assert event.attributes["distance_km"] is None
    assert find(hass, "sensor", "laatste_melding").attributes["code"] == "aaa111"
    assert len(hass.states.async_all("geo_location")) == 1
    assert len(birgir.requests) == asked


async def test_distance_and_soort(hass, birgir, running) -> None:
    """From Home Assistant's own home, in kilometres; the soort by name and icon."""
    hass.config.latitude, hass.config.longitude = 52.18, 6.07
    birgir.push(melding("aaa111"))
    await until(lambda: find(hass, "event", "melding").state != "unknown")
    await hass.async_block_till_done()
    event = find(hass, "event", "melding").attributes
    assert event["distance_km"] == 1.1
    assert event["precise"] is True
    assert event["is_test"] is False
    assert (event["soort"], event["soort_name"]) == ("verkeer", "Verkeersongeval")
    last = find(hass, "sensor", "laatste_melding").attributes
    assert last["icon"] == last["meldingen"][0]["icon"] == "mdi:car-emergency"

    birgir.push(melding("bbb222", soort="onbekend", latitude=None, longitude=None))
    await until(lambda: find(hass, "event", "melding").attributes["code"] == "bbb222")
    event = find(hass, "event", "melding").attributes
    assert event["distance_km"] is None
    assert event["soort_name"] is None
    await hass.async_block_till_done()
    last = find(hass, "sensor", "laatste_melding").attributes
    assert last["icon"] == "mdi:fire-truck"
