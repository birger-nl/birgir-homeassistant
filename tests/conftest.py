"""A Birgir of our own on localhost: the same addresses and shapes as the real one, driven by the tests."""

import asyncio
import json
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from aiohttp import web
from homeassistant.config_entries import ConfigSubentryData
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.birgir.const import DOMAIN


def melding(code: str, **changes: Any) -> dict[str, Any]:
    """A melding as `/api/home-assistant` sends it."""
    received = changes.pop("ago", timedelta())
    return {
        "code": code,
        "incident": f"i{code}",
        "receivedAt": (datetime.now(UTC) - received).isoformat(),
        "title": "Ongeval wegvervoer (auto)",
        "text": "P 1 Ongeval wegvervoer (auto) Oudhuizerstraat Klarenbeek 063441",
        "spoken": "Prio 1, brandweer. Ongeval wegvervoer, auto. Oudhuizerstraat in Klarenbeek.",
        "priority": "high",
        "priorityLabel": "P1",
        "service": "fire",
        "serviceName": "Brandweer",
        "isTest": False,
        "isRepositioning": False,
        "street": "Oudhuizerstraat",
        "place": "Klarenbeek",
        "region": "Noord- en Oost-Gelderland",
        "latitude": 52.17,
        "longitude": 6.07,
        "precise": True,
        "located": True,
        "vehicles": ["06-3441"],
        "soort": "verkeer",
        "url": f"https://birgir.nl/m/{code}?via=ha",
        "image": f"https://birgir.nl/m/{code}/kaart.png",
        **changes,
    }


KAZERNE = {
    "number": 1564,
    "name": "Brandweerkazerne Klarenbeek",
    "town": "Klarenbeek",
    "latitude": 52.17,
    "longitude": 6.07,
    "daysWithoutIncident": 5,
    "lastIncidentAt": "2026-12-20T04:45:00Z",
    "url": "https://birgir.nl/kazerne/brandweerkazerne-klarenbeek-1564?via=ha",
    "vehicles": [
        {"number": "06-3441", "type": "TST-NBB", "month": 2, "year": 16},
        {"number": "06-3472", "type": "VIA", "month": 0, "year": 2},
    ],
}


class FakeBirgir:
    """What the server knows, and what it was asked."""

    def __init__(self) -> None:
        self.url = ""
        self.meldingen: dict[str, list[dict[str, Any]]] = {}
        self.kazerne = dict(KAZERNE)
        self.approved = False
        self.refusal: str | None = None
        self.access = "access-1"
        self.refreshes = 0
        self.revoked = False
        self.gone: set[str] = set()
        self.position = 100
        self.streams: dict[str, list[asyncio.Queue]] = {}
        self.stream_headers: list[dict[str, str]] = []
        self.requests: list[str] = []

    def _tokens(self) -> web.Response:
        return web.json_response(
            {
                "access_token": self.access,
                "refresh_token": f"refresh-{self.refreshes}",
                "expires_in": 3600,
                "token_type": "Bearer",
            }
        )

    async def device(self, request: web.Request) -> web.Response:
        form = await request.post()
        assert form["client_id"] == "birgir-homeassistant"
        assert "birgir.home-assistant" in form["scope"]
        page = "https://birgir.nl/koppelen/home-assistant"
        return web.json_response(
            {
                "device_code": "device",
                "user_code": "KLRG-7Q4M",
                "verification_uri": page,
                "verification_uri_complete": f"{page}?code=KLRG-7Q4M",
                "expires_in": 900,
                "interval": 0.01,
            }
        )

    async def token(self, request: web.Request) -> web.Response:
        form = await request.post()
        if form["grant_type"] == "refresh_token":
            if self.revoked or form["refresh_token"] != f"refresh-{self.refreshes}":
                return web.json_response({"error": "invalid_grant"}, status=400)
            self.refreshes += 1
            self.access = f"access-{self.refreshes + 1}"
            return self._tokens()
        assert form["device_code"] == "device"
        if self.refusal:
            return web.json_response({"error": self.refusal}, status=400)
        if not self.approved:
            return web.json_response({"error": "authorization_pending"}, status=400)
        return self._tokens()

    def _door(self, request: web.Request) -> None:
        self.requests.append(request.path_qs)
        assert request.headers["User-Agent"].startswith("BirgirHomeAssistant/")
        if request.headers.get("Authorization") != f"Bearer {self.access}":
            raise web.HTTPUnauthorized
        if request.query.get("source") in self.gone:
            raise web.HTTPNotFound

    async def account(self, request: web.Request) -> web.Response:
        self._door(request)
        return web.json_response({"filters": [{"code": "abc123", "name": "Branden"}]})

    async def list_meldingen(self, request: web.Request) -> web.Response:
        self._door(request)
        items = self.meldingen.get(request.query["source"], [])
        return web.json_response({"items": items})

    async def station(self, request: web.Request) -> web.Response:
        self._door(request)
        return web.json_response(self.kazerne)

    async def posts(self, request: web.Request) -> web.Response:
        found = "klarenbeek" in request.query["q"].lower()
        return web.json_response({"items": [{**KAZERNE, "path": ""}] if found else []})

    async def stream(self, request: web.Request) -> web.StreamResponse:
        self._door(request)
        self.stream_headers.append(dict(request.headers))
        queue: asyncio.Queue = asyncio.Queue()
        self.streams.setdefault(request.query["source"], []).append(queue)
        response = web.StreamResponse(headers={"Content-Type": "text/event-stream"})
        await response.prepare(request)
        await response.write(f": birgir live\nid: {self.position}\n\n".encode())
        try:
            while (text := await queue.get()) is not None:
                await response.write(text.encode())
        finally:
            self.streams[request.query["source"]].remove(queue)
        return response

    def send(self, source: str, kind: str, data: dict[str, Any] | None = None) -> None:
        """One event to every open stream of `source`."""
        self.position += 1
        text = f"id: {self.position}\nevent: {kind}\ndata: {json.dumps(data or {})}\n\n"
        for queue in self.streams.get(source, []):
            queue.put_nowait(text)

    def push(
        self,
        item: dict[str, Any],
        kind: str = "page.created",
        source: str = "station:1564",
        backfill: bool = False,
    ) -> None:
        """A melding, as it happens."""
        self.send(
            source,
            kind,
            {
                "type": kind,
                "code": item["code"],
                "melding": item,
                "backfill": backfill,
            },
        )

    def end_streams(self) -> None:
        """As the server does every 15 minutes."""
        for queues in self.streams.values():
            for queue in queues:
                queue.put_nowait(None)


@pytest.fixture(autouse=True)
def _enable(enable_custom_integrations: None) -> None:
    """Load custom_components."""


@pytest.fixture
async def birgir(socket_enabled: None):
    """The server."""
    fake = FakeBirgir()
    app = web.Application()
    app.router.add_post("/oauth/device", fake.device)
    app.router.add_post("/oauth/token", fake.token)
    app.router.add_get("/api/home-assistant/account", fake.account)
    app.router.add_get("/api/home-assistant/meldingen", fake.list_meldingen)
    app.router.add_get("/api/home-assistant/kazerne/{number}", fake.station)
    app.router.add_get("/api/home-assistant/stream", fake.stream)
    app.router.add_get("/api/kazerne/posts", fake.posts)
    runner = web.AppRunner(app, shutdown_timeout=0.1)
    await runner.setup()
    site = web.TCPSite(runner, "127.0.0.1", 0)
    await site.start()
    fake.url = f"http://127.0.0.1:{runner.addresses[0][1]}"
    yield fake
    fake.end_streams()
    await runner.cleanup()
    # The cancelled connection handlers still have to finish.
    await asyncio.sleep(0.05)


KAZERNE_SUBENTRY = ConfigSubentryData(
    data={"source": "station:1564", "number": 1564},
    subentry_type="kazerne",
    title="Brandweerkazerne Klarenbeek",
    unique_id="station:1564",
)
FILTER_SUBENTRY = ConfigSubentryData(
    data={"source": "filter:abc123"},
    subentry_type="filter",
    title="Branden",
    unique_id="filter:abc123",
)


@pytest.fixture
def entry(hass, birgir):
    """A linked Home Assistant that follows a kazerne and a filter."""
    entry = MockConfigEntry(
        domain=DOMAIN,
        title="Birgir",
        data={
            "url": birgir.url,
            "tokens": {
                "access_token": "access-1",
                "refresh_token": "refresh-0",
                "expires_at": datetime.now(UTC).timestamp() + 3600,
            },
        },
        subentries_data=[KAZERNE_SUBENTRY, FILTER_SUBENTRY],
    )
    entry.add_to_hass(hass)
    return entry


async def until(check, seconds: float = 5) -> None:
    """Wait for something that goes through a real connection."""
    async with asyncio.timeout(seconds):
        while not check():
            await asyncio.sleep(0.01)


@pytest.fixture
async def running(hass, birgir, entry):
    """Set up, with both streams open."""
    assert await hass.config_entries.async_setup(entry.entry_id)
    await until(lambda: all(f.connected for f in entry.runtime_data.followers))
    await hass.async_block_till_done()
    yield entry
    await hass.config_entries.async_unload(entry.entry_id)
