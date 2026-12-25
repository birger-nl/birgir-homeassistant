"""Linking, and choosing what to follow."""

from unittest.mock import patch

from homeassistant.config_entries import SOURCE_USER, ConfigEntryState
from homeassistant.data_entry_flow import FlowResultType

from custom_components.birgir.const import DOMAIN

from .conftest import until


async def _start(hass, birgir):
    with patch("custom_components.birgir.config_flow.BASE_URL", birgir.url):
        return await hass.config_entries.flow.async_init(
            DOMAIN, context={"source": SOURCE_USER}
        )


async def _finish(hass, flow_id: str):
    """What the frontend does once the waiting is over."""
    await until(
        lambda: hass.config_entries.flow.async_get(flow_id)["step_id"] != "link"
    )
    return await hass.config_entries.flow.async_configure(flow_id)


async def test_link_with_a_code(hass, birgir) -> None:
    """The code shows until its owner approves it; then the tokens are kept."""
    result = await _start(hass, birgir)
    assert result["type"] is FlowResultType.SHOW_PROGRESS
    assert result["description_placeholders"]["code"] == "KLRG-7Q4M"
    assert result["description_placeholders"]["url"].endswith("?code=KLRG-7Q4M")

    birgir.approved = True
    result = await _finish(hass, result["flow_id"])
    assert result["type"] is FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done()
    entry = hass.config_entries.async_entries(DOMAIN)[0]
    assert entry.data["tokens"]["access_token"] == "access-1"
    assert entry.data["url"] == birgir.url


async def test_a_refused_code_offers_a_new_one(hass, birgir) -> None:
    """Expired: ask for another."""
    result = await _start(hass, birgir)
    birgir.refusal = "expired_token"
    flow = hass.config_entries.flow
    result = await _finish(hass, result["flow_id"])
    assert result["step_id"] == "expired"

    birgir.refusal = None
    birgir.approved = True
    result = await flow.async_configure(result["flow_id"], {})
    assert result["type"] is FlowResultType.SHOW_PROGRESS
    result = await _finish(hass, result["flow_id"])
    assert result["type"] is FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done()


async def test_no_connection(hass, birgir) -> None:
    """Nothing to show without a code."""
    with patch("custom_components.birgir.config_flow.BASE_URL", "http://127.0.0.1:1"):
        result = await hass.config_entries.flow.async_init(
            DOMAIN, context={"source": SOURCE_USER}
        )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "cannot_connect"


async def test_follow_a_second_kazerne(hass, birgir, running) -> None:
    """Search, pick, and it streams besides the first."""
    birgir.kazerne = {**birgir.kazerne, "number": 77}
    flow = hass.config_entries.subentries
    result = await flow.async_init(
        (running.entry_id, "kazerne"), context={"source": SOURCE_USER}
    )
    result = await flow.async_configure(result["flow_id"], {"query": "nergens"})
    assert result["errors"] == {"query": "nothing_found"}

    with patch(
        "custom_components.birgir.api.BirgirClient.search_kazernes",
        return_value=[
            {"number": 77, "name": "Brandweerkazerne Beekbergen", "town": "Beekbergen"}
        ],
    ):
        result = await flow.async_configure(result["flow_id"], {"query": "beekbergen"})
    assert result["step_id"] == "pick"
    result = await flow.async_configure(result["flow_id"], {"kazerne": "77"})
    assert result["type"] is FlowResultType.CREATE_ENTRY
    await until(lambda: birgir.streams.get("station:77"))
    await hass.async_block_till_done()
    assert hass.states.get("event.brandweerkazerne_beekbergen_nieuwe_melding") or any(
        "beekbergen" in s.entity_id for s in hass.states.async_all("event")
    )


async def test_following_twice_is_refused(hass, birgir, running) -> None:
    """Once is enough."""
    flow = hass.config_entries.subentries
    result = await flow.async_init(
        (running.entry_id, "kazerne"), context={"source": SOURCE_USER}
    )
    result = await flow.async_configure(result["flow_id"], {"query": "Klarenbeek"})
    result = await flow.async_configure(result["flow_id"], {"kazerne": "1564"})
    assert result["reason"] == "already_configured"

    result = await flow.async_init(
        (running.entry_id, "filter"), context={"source": SOURCE_USER}
    )
    assert result["reason"] == "no_filters"


async def test_link_again(hass, birgir, running) -> None:
    """An ended link asks for a new code and keeps what is followed."""
    birgir.revoked = True
    birgir.access = "other"
    birgir.end_streams()
    await until(lambda: hass.config_entries.flow.async_progress())
    result = hass.config_entries.flow.async_progress()[0]
    assert result["step_id"] == "reauth_confirm"

    birgir.approved = True
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {})
    assert result["type"] is FlowResultType.SHOW_PROGRESS
    result = await _finish(hass, result["flow_id"])
    assert result["reason"] == "reauth_successful"
    await until(lambda: birgir.streams.get("station:1564"))
    await hass.async_block_till_done()
    assert running.data["tokens"]["access_token"] == "other"
    assert len(running.subentries) == 2


async def test_map_days(hass, running) -> None:
    """The option reloads with the new window."""
    result = await hass.config_entries.options.async_init(running.entry_id)
    await hass.config_entries.options.async_configure(
        result["flow_id"], {"map_days": 14}
    )
    await until(
        lambda: (
            getattr(running, "runtime_data", None)
            and running.runtime_data.map_days == 14
            and running.state is ConfigEntryState.LOADED
        )
    )
    await hass.async_block_till_done()
