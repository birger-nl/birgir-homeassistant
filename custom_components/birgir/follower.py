"""What one device follows: a kazerne or a saved filter, kept up to date by its own live stream."""

from __future__ import annotations

import asyncio
import logging
import random
import time
import uuid
from collections.abc import Callable
from datetime import datetime, timedelta
from typing import Any

from homeassistant.core import CALLBACK_TYPE, HomeAssistant, callback
from homeassistant.helpers.device_registry import DeviceEntryType, DeviceInfo
from homeassistant.helpers.event import (
    async_call_later,
    async_track_time_change,
    async_track_time_interval,
)
from homeassistant.helpers.issue_registry import (
    IssueSeverity,
    async_create_issue,
    async_delete_issue,
)
from homeassistant.util import dt as dt_util
from homeassistant.util.location import distance

from .api import (
    BirgirAuthError,
    BirgirClient,
    BirgirError,
    BirgirNotFoundError,
    StreamEvent,
)
from .const import (
    ACTIVE_FOR,
    ACTIVE_PRIORITIES,
    CONF_NUMBER,
    CONF_SOURCE,
    DOMAIN,
    LIST_LENGTH,
    MAX_MAP_DAYS,
    PRIORITY_RANK,
    SIGNAL_MAX_AGE,
)
from .soort import icon, soort_name

_LOGGER = logging.getLogger(__name__)

BACKOFF = (1, 2, 5, 10, 30, 60)
GONE_RETRY = 3600

# How many meldingen are kept whatever their age: a quiet kazerne keeps its last inzetten. The Api's most per answer.
KEEP_NEWEST = 200

# The kazerne's figures follow an inzet a moment later.
FIGURES_DELAY = 60

type Melding = dict[str, Any]


def received_at(melding: Melding) -> datetime:
    """When the melding was heard."""
    return dt_util.parse_datetime(melding["receivedAt"], raise_on_error=True)


def incident_key(melding: Melding) -> str:
    """The inzet a melding belongs to; a melding without one stands alone."""
    return melding.get("incident") or melding["code"]


def distance_km(hass: HomeAssistant, melding: Melding) -> float | None:
    """How far from home, as the crow flies; computed here, so Birgir never learns where home is."""
    lat, lon = melding.get("latitude"), melding.get("longitude")
    if lat is None or lon is None:
        return None
    meters = distance(hass.config.latitude, hass.config.longitude, lat, lon)
    return None if meters is None else round(meters / 1000, 1)


def summary(hass: HomeAssistant, melding: Melding) -> dict[str, Any]:
    """A melding as attributes: snake_case, and only what automations and the card use."""
    return {
        "code": melding["code"],
        "incident": melding.get("incident"),
        "received_at": melding["receivedAt"],
        "title": melding["title"],
        "text": melding["text"],
        "spoken": melding["spoken"],
        "priority": melding.get("priority"),
        "priority_label": melding.get("priorityLabel"),
        "service": melding.get("service"),
        "service_name": melding.get("serviceName"),
        "street": melding.get("street"),
        "place": melding.get("place"),
        "region": melding.get("region"),
        "vehicles": melding.get("vehicles") or [],
        "soort": melding.get("soort"),
        "soort_name": soort_name(melding),
        "distance_km": distance_km(hass, melding),
        "precise": melding.get("precise", False),
        "is_test": melding.get("isTest", False),
        "is_repositioning": melding.get("isRepositioning", False),
        "located": melding.get("located", False),
        "url": melding["url"],
        "image": melding.get("image"),
    }


class Follower:
    """The meldingen of one source, newest first, and its kazerne's figures."""

    def __init__(
        self,
        hass: HomeAssistant,
        client: BirgirClient,
        subentry_id: str,
        title: str,
        data: dict[str, Any],
        on_auth_failed: CALLBACK_TYPE,
    ) -> None:
        """Follow what the subentry names."""
        self.hass = hass
        self.client = client
        self.id = subentry_id
        self.title = title
        self.source: str = data[CONF_SOURCE]
        self.number: int | None = data.get(CONF_NUMBER)
        self.kazerne: dict[str, Any] | None = None
        self.connected = False
        self.loaded = False
        self._meldingen: dict[str, Melding] = {}
        self._on_auth_failed = on_auth_failed
        self._last_event_id: str | None = None
        self._listeners: list[Callable[[], None]] = []
        self._signals: list[Callable[[Melding, dict[str, Any]], None]] = []
        self._figures_later: CALLBACK_TYPE | None = None

    @property
    def device_info(self) -> DeviceInfo:
        """One device per followed kazerne or filter; its link opens Birgir."""
        return DeviceInfo(
            identifiers={(DOMAIN, self.id)},
            name=self.title,
            manufacturer="Birgir",
            model="Kazerne" if self.number else "Filter",
            entry_type=DeviceEntryType.SERVICE,
            configuration_url=self.url,
        )

    @property
    def url(self) -> str:
        """Where "Alles in Birgir" goes."""
        if self.kazerne:
            return self.kazerne["url"]
        return "https://birgir.nl/?via=ha"

    @property
    def meldingen(self) -> list[Melding]:
        """Real meldingen, newest first: a test is never shown."""
        return sorted(
            (m for m in self._meldingen.values() if not m.get("isTest")),
            key=received_at,
            reverse=True,
        )

    @property
    def last(self) -> Melding | None:
        """The newest melding that sent someone to an inzet."""
        return next((m for m in self.meldingen if not m.get("isRepositioning")), None)

    @property
    def inzetten(self) -> list[Melding]:
        """One melding per inzet, its first, with the vehicles of all of them; the newest inzet first."""
        found: dict[str, Melding] = {}
        for melding in reversed(self.meldingen):
            if melding.get("isRepositioning"):
                continue
            key = incident_key(melding)
            if (first := found.get(key)) is None:
                found[key] = melding
                continue
            merged = dict(first)
            merged["vehicles"] = list(
                dict.fromkeys(
                    [*(first.get("vehicles") or []), *(melding.get("vehicles") or [])]
                )
            )
            if merged.get("latitude") is None:
                for field in (
                    "latitude",
                    "longitude",
                    "precise",
                    "street",
                    "place",
                    "image",
                ):
                    merged[field] = melding.get(field)
            if _rank(melding) > _rank(first):
                merged["priority"] = melding["priority"]
                merged["priorityLabel"] = melding["priorityLabel"]
            found[key] = merged
        return sorted(found.values(), key=received_at, reverse=True)

    def list_attributes(self) -> list[dict[str, Any]]:
        """The newest inzetten, for the card."""
        return [
            {**summary(self.hass, m), "icon": icon(m)}
            for m in self.inzetten[:LIST_LENGTH]
        ]

    @property
    def active(self) -> Melding | None:
        """The newest P1 or P2 of the last ten minutes."""
        since = dt_util.utcnow() - ACTIVE_FOR
        return next(
            (
                m
                for m in self.meldingen
                if m.get("priority") in ACTIVE_PRIORITIES
                and not m.get("isRepositioning")
                and received_at(m) > since
            ),
            None,
        )

    @callback
    def listen(self, update: Callable[[], None]) -> CALLBACK_TYPE:
        """Call `update` whenever something changed."""
        self._listeners.append(update)
        return lambda: self._listeners.remove(update)

    @callback
    def listen_signal(
        self, signal: Callable[[Melding, dict[str, Any]], None]
    ) -> CALLBACK_TYPE:
        """Call `signal` for every new melding that may set something off."""
        self._signals.append(signal)
        return lambda: self._signals.remove(signal)

    @callback
    def start(self) -> CALLBACK_TYPE:
        """Keep the figures and the window right as time passes; returns what stops it."""
        stops = [
            async_track_time_change(
                self.hass, self._midnight, hour=0, minute=1, second=0
            ),
            async_track_time_interval(self.hass, self._prune, timedelta(hours=1)),
        ]

        @callback
        def stop() -> None:
            for undo in stops:
                undo()
            if self._figures_later:
                self._figures_later()
                self._figures_later = None

        return stop

    async def load(self) -> None:
        """Read what is there now. Signals nothing."""
        items = await self.client.meldingen(self.source, KEEP_NEWEST)
        self._meldingen = {m["code"]: m for m in items}
        self.loaded = True
        await self._load_figures()
        self._changed()

    async def _load_figures(self) -> None:
        if self.number is None:
            return
        try:
            self.kazerne = await self.client.kazerne(self.number)
        except BirgirAuthError:
            raise
        except BirgirError as err:
            _LOGGER.debug("No figures for %s: %s", self.title, err)

    async def run(self) -> None:
        """Hold the stream open for as long as Home Assistant runs."""
        failures = 0
        while True:
            opened_at = time.monotonic()
            wait: float
            try:
                async for event in self.client.stream(self.source, self._last_event_id):
                    if event.type != "opened":
                        failures = 0
                    await self._handle(event)
                # Ended by the server, as it does every 15 minutes: open it again at once, unless it ended straight away.
                quick = time.monotonic() - opened_at < 10
                failures = failures + 1 if quick else 0
                if not quick:
                    continue
                wait = _backoff(failures)
            except BirgirAuthError:
                self._set_connected(False)
                self._on_auth_failed()
                return
            except BirgirNotFoundError:
                self._set_connected(False)
                self._report_gone()
                wait = GONE_RETRY
            except BirgirError as err:
                failures += 1
                wait = max(_backoff(failures), err.retry_after or 0)
                _LOGGER.debug(
                    "Stream of %s: %s; again in %.0f s", self.title, err, wait
                )
                self._set_connected(False)
            except Exception:
                failures += 1
                wait = 60
                _LOGGER.exception("Stream of %s failed", self.title)
                self._set_connected(False)
            await asyncio.sleep(wait)

    async def _handle(self, event: StreamEvent) -> None:
        if event.type == "opened":
            async_delete_issue(self.hass, DOMAIN, f"gone_{self.id}")
            # Read the list with the stream open, so that nothing falls in between.
            if self._last_event_id is None or not self.loaded:
                await self.load()
            self._set_connected(True)
        elif event.type == "resync":
            await self.load()
        elif event.type == "page.removed":
            if event.code and self._meldingen.pop(event.code, None):
                self._changed()
        elif event.melding is not None:
            self._take(event)
        # Only now: an event that failed halfway is sent again after reconnecting.
        if event.id is not None:
            self._last_event_id = event.id

    @callback
    def _take(self, event: StreamEvent) -> None:
        melding = event.melding
        assert melding is not None
        known = melding["code"] in self._meldingen
        earlier = [
            m
            for m in self._meldingen.values()
            if m["code"] != melding["code"]
            and melding.get("incident")
            and m.get("incident") == melding["incident"]
            and not m.get("isTest")
        ]
        self._meldingen[melding["code"]] = melding
        self._changed()

        if (
            known
            or event.type != "page.created"
            or event.backfill
            or melding.get("isTest")
            or dt_util.utcnow() - received_at(melding) > SIGNAL_MAX_AGE
        ):
            return

        highest = max(earlier, key=_rank, default=None)
        extra = {
            "first_of_incident": not earlier,
            "previous_priority": highest.get("priority") if highest else None,
        }
        for signal in list(self._signals):
            signal(melding, extra)
        if self.number is not None and self._figures_later is None:
            self._figures_later = async_call_later(
                self.hass, FIGURES_DELAY, self._figures_due
            )

    @callback
    def try_out(self) -> None:
        """Signal a melding of our own making: said to be one in every text, and shown nowhere."""
        what = "Dit is een proef, geen echte melding."
        proef: Melding = {
            "code": f"proef-{uuid.uuid4().hex[:8]}",
            "receivedAt": dt_util.utcnow().isoformat(),
            "title": "Proefmelding",
            "text": what,
            "spoken": f"Proefmelding. {what}",
            "priority": "high",
            "isTest": True,
            "located": True,
            "url": self.url,
        }
        for signal in list(self._signals):
            signal(proef, {"first_of_incident": True, "previous_priority": None})

    async def _figures_due(self, _now: datetime) -> None:
        self._figures_later = None
        await self._refresh_figures()

    async def _midnight(self, _now: datetime) -> None:
        # Spread over ten minutes: every Home Assistant has its midnight at the same time.
        if self.number is not None and self._figures_later is None:
            self._figures_later = async_call_later(
                self.hass, random.uniform(5, 600), self._figures_due
            )

    async def _refresh_figures(self) -> None:
        try:
            await self._load_figures()
        except BirgirAuthError:
            # The stream finds the same, and asks to link again.
            return
        self._changed()

    @callback
    def _prune(self, _now: datetime) -> None:
        oldest = dt_util.utcnow() - timedelta(days=MAX_MAP_DAYS)
        newest = sorted(self._meldingen.values(), key=received_at, reverse=True)
        self._meldingen = {
            m["code"]: m
            for i, m in enumerate(newest)
            if i < KEEP_NEWEST or received_at(m) >= oldest
        }
        self._changed()

    @callback
    def _changed(self) -> None:
        for update in list(self._listeners):
            update()

    @callback
    def _set_connected(self, connected: bool) -> None:
        if self.connected != connected:
            self.connected = connected
            self._changed()

    @callback
    def _report_gone(self) -> None:
        async_create_issue(
            self.hass,
            DOMAIN,
            f"gone_{self.id}",
            is_fixable=False,
            severity=IssueSeverity.WARNING,
            translation_key="gone",
            translation_placeholders={"name": self.title},
        )


def _rank(melding: Melding) -> int:
    return PRIORITY_RANK.get(melding.get("priority") or "", 0)


def _backoff(failures: int) -> float:
    base = BACKOFF[min(failures, len(BACKOFF)) - 1]
    return base * random.uniform(0.8, 1.2)
