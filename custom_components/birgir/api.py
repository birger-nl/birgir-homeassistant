"""The Birgir API: linking with a code (RFC 8628), reading, and the live stream."""

from __future__ import annotations

import asyncio
import json
import time
from collections.abc import AsyncIterator, Callable
from dataclasses import dataclass
from typing import Any

import aiohttp

from .const import CLIENT_ID, SCOPE

DEVICE_GRANT = "urn:ietf:params:oauth:grant-type:device_code"
API = "/api/home-assistant"
TIMEOUT = aiohttp.ClientTimeout(total=30)

# The stream sends a ping every 15 seconds; four missed ones mean a dead connection.
STREAM_TIMEOUT = aiohttp.ClientTimeout(total=None, sock_connect=20, sock_read=60)

# Refresh an access token this long before it ends.
EXPIRY_MARGIN = 60


class BirgirError(Exception):
    """Birgir cannot be reached, or answered something unexpected."""

    def __init__(self, message: str, retry_after: float | None = None) -> None:
        """Keep how long the server asked to wait."""
        super().__init__(message)
        self.retry_after = retry_after


class BirgirAuthError(BirgirError):
    """The link is gone: unlinked in Birgir, or not used for 90 days."""


class BirgirNotFoundError(BirgirError):
    """The followed kazerne or filter does not exist (any more)."""


class BirgirCodeExpiredError(BirgirError):
    """Nobody approved the code in time."""


@dataclass(frozen=True, slots=True)
class DeviceCode:
    """A code waiting for its owner's approval."""

    device_code: str
    user_code: str
    url: str
    complete_url: str
    interval: float
    expires_in: float


@dataclass(frozen=True, slots=True)
class StreamEvent:
    """One event of the live stream; `opened` is the first, and carries only a position."""

    type: str
    id: str | None
    melding: dict[str, Any] | None = None
    code: str | None = None
    backfill: bool = False


def _tokens(answer: dict[str, Any]) -> dict[str, Any]:
    return {
        "access_token": answer["access_token"],
        "refresh_token": answer["refresh_token"],
        "expires_at": time.time() + float(answer.get("expires_in", 3600)),
    }


def _retry_after(response: aiohttp.ClientResponse) -> float | None:
    try:
        return float(response.headers["Retry-After"])
    except KeyError, ValueError:
        return None


class BirgirClient:
    """Talks to one Birgir with the tokens of one link."""

    def __init__(
        self,
        session: aiohttp.ClientSession,
        url: str,
        version: str,
        tokens: dict[str, Any] | None = None,
        on_tokens: Callable[[dict[str, Any]], None] | None = None,
    ) -> None:
        """Take the link's tokens; `on_tokens` keeps the new ones, as a refresh token works once."""
        self._session = session
        self._url = url.rstrip("/")
        self._headers = {"User-Agent": f"BirgirHomeAssistant/{version}"}
        self._tokens = tokens
        self._on_tokens = on_tokens
        self._refreshing = asyncio.Lock()

    async def request_code(self) -> DeviceCode:
        """Ask for a code the owner approves on Birgir."""
        status, answer = await self._post_form(
            "/oauth/device", {"client_id": CLIENT_ID, "scope": SCOPE}
        )
        if status != 200:
            raise BirgirError(f"no code: {status}")
        return DeviceCode(
            answer["device_code"],
            answer["user_code"],
            answer["verification_uri"],
            answer.get("verification_uri_complete", answer["verification_uri"]),
            float(answer.get("interval", 5)),
            float(answer.get("expires_in", 900)),
        )

    async def wait_for_approval(self, code: DeviceCode) -> dict[str, Any]:
        """Wait until the owner approved `code`, and return the tokens."""
        interval = code.interval
        deadline = time.monotonic() + code.expires_in
        while time.monotonic() < deadline:
            await asyncio.sleep(interval)
            try:
                status, answer = await self._post_form(
                    "/oauth/token",
                    {
                        "grant_type": DEVICE_GRANT,
                        "client_id": CLIENT_ID,
                        "device_code": code.device_code,
                    },
                )
            except BirgirError:
                # A lost connection says nothing about the code: keep asking.
                continue
            if status == 200:
                return _tokens(answer)
            error = answer.get("error")
            if error == "slow_down":
                interval += 5
            elif status == 429 or status >= 500 or error == "authorization_pending":
                continue
            else:
                break
        raise BirgirCodeExpiredError("the code was not approved")

    async def account(self) -> dict[str, Any]:
        """Return the account's saved filters."""
        return await self._get(f"{API}/account")

    async def meldingen(self, source: str, limit: int) -> list[dict[str, Any]]:
        """Return the newest meldingen of `source`, however old, newest first."""
        answer = await self._get(
            f"{API}/meldingen", {"source": source, "limit": str(limit)}
        )
        return answer["items"]

    async def kazerne(self, number: int) -> dict[str, Any]:
        """Return a kazerne's figures."""
        return await self._get(f"{API}/kazerne/{number}")

    async def search_kazernes(self, query: str) -> list[dict[str, Any]]:
        """Find kazernes by name or town (public, no link needed)."""
        answer = await self._get("/api/kazerne/posts", {"q": query}, linked=False)
        return answer["items"]

    async def image(self, url: str) -> bytes | None:
        """Return a map card, or None when there is none (yet)."""
        try:
            async with self._session.get(
                url, headers=self._headers, timeout=TIMEOUT
            ) as response:
                if response.status != 200 or not response.content_type.startswith(
                    "image/"
                ):
                    return None
                return await response.read()
        except (aiohttp.ClientError, TimeoutError) as err:
            raise BirgirError(str(err)) from err

    async def stream(
        self, source: str, last_event_id: str | None
    ) -> AsyncIterator[StreamEvent]:
        """Yield the events of `source` as they happen, until the server ends the stream (every 15 minutes)."""
        headers = {"Accept": "text/event-stream"}
        if last_event_id is not None:
            headers["Last-Event-ID"] = last_event_id
        try:
            async with await self._open(
                f"{API}/stream", {"source": source}, headers, STREAM_TIMEOUT
            ) as response:
                async for event in _events(response.content):
                    yield event
        except (aiohttp.ClientError, TimeoutError) as err:
            raise BirgirError(str(err) or type(err).__name__) from err

    async def _post_form(
        self, path: str, form: dict[str, str]
    ) -> tuple[int, dict[str, Any]]:
        try:
            async with self._session.post(
                self._url + path, data=form, headers=self._headers, timeout=TIMEOUT
            ) as response:
                try:
                    answer = await response.json(content_type=None)
                except ValueError:
                    answer = None
                return response.status, answer if isinstance(answer, dict) else {}
        except (aiohttp.ClientError, TimeoutError) as err:
            raise BirgirError(str(err) or type(err).__name__) from err

    async def _get(
        self, path: str, params: dict[str, str] | None = None, linked: bool = True
    ) -> dict[str, Any]:
        try:
            async with await self._open(path, params, {}, TIMEOUT, linked) as response:
                return await response.json()
        except (aiohttp.ClientError, TimeoutError, ValueError) as err:
            raise BirgirError(str(err) or type(err).__name__) from err

    async def _open(
        self,
        path: str,
        params: dict[str, str] | None,
        headers: dict[str, str],
        timeout: aiohttp.ClientTimeout,
        linked: bool = True,
    ) -> aiohttp.ClientResponse:
        """Send a GET; a token refused before its time is refreshed once."""
        for attempt in (1, 2):
            token = await self._access_token() if linked else None
            sent = {**self._headers, **headers}
            if token:
                sent["Authorization"] = f"Bearer {token}"
            response = await self._session.get(
                self._url + path, params=params, headers=sent, timeout=timeout
            )
            if response.status == 200:
                return response
            status = response.status
            retry_after = _retry_after(response)
            response.release()
            if status == 401 and linked:
                if attempt == 1:
                    await self._refresh(token)
                    continue
                raise BirgirAuthError("the link was refused")
            if status == 404:
                raise BirgirNotFoundError(path)
            raise BirgirError(f"{path} answered {status}", retry_after)
        raise BirgirAuthError("the link was refused")

    async def _access_token(self) -> str:
        if self._tokens is None:
            raise BirgirAuthError("not linked")
        if self._tokens["expires_at"] - EXPIRY_MARGIN <= time.time():
            await self._refresh(self._tokens["access_token"])
        return self._tokens["access_token"]

    async def _refresh(self, refused: str | None) -> None:
        """Refresh the tokens, once for all requests that found `refused` no longer valid."""
        async with self._refreshing:
            if self._tokens is None:
                raise BirgirAuthError("not linked")
            if self._tokens["access_token"] != refused:
                return
            status, answer = await self._post_form(
                "/oauth/token",
                {
                    "grant_type": "refresh_token",
                    "client_id": CLIENT_ID,
                    "refresh_token": self._tokens["refresh_token"],
                },
            )
            if status == 200:
                self._tokens = _tokens(answer)
                if self._on_tokens:
                    self._on_tokens(self._tokens)
            elif answer.get("error") == "invalid_grant":
                raise BirgirAuthError("the link has ended")
            else:
                raise BirgirError(f"refreshing answered {status}")


async def _events(content: aiohttp.StreamReader) -> AsyncIterator[StreamEvent]:
    """Read server-sent events: `opened` for the first block, then every melding event; pings only move the position on."""
    last_id: str | None = None
    name = ""
    data: list[str] = []
    opened = False
    buffer = b""
    async for chunk in content.iter_any():
        # Lines can be longer than StreamReader's own limit.
        buffer += chunk
        *lines, buffer = buffer.split(b"\n")
        for raw in lines:
            line = raw.rstrip(b"\r").decode()
            if line:
                field, _, value = line.partition(":")
                value = value.removeprefix(" ")
                if field == "id":
                    last_id = value
                elif field == "event":
                    name = value
                elif field == "data":
                    data.append(value)
                continue
            if not opened:
                opened = True
                yield StreamEvent("opened", last_id)
            if name.startswith("page.") or name == "resync":
                body = json.loads("\n".join(data)) if data else {}
                yield StreamEvent(
                    name,
                    last_id,
                    body.get("melding"),
                    body.get("code"),
                    bool(body.get("backfill")),
                )
            elif name or last_id:
                yield StreamEvent("ping", last_id)
            name = ""
            data = []
