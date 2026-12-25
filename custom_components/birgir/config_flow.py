"""Linking Home Assistant to a Birgir account with a code, and choosing what to follow."""

from __future__ import annotations

import asyncio
from collections.abc import Mapping
from typing import Any

import voluptuous as vol
from homeassistant.config_entries import (
    SOURCE_REAUTH,
    ConfigEntry,
    ConfigEntryState,
    ConfigFlow,
    ConfigFlowResult,
    ConfigSubentryFlow,
    OptionsFlow,
    SubentryFlowResult,
)
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.selector import (
    NumberSelector,
    NumberSelectorConfig,
    SelectOptionDict,
    SelectSelector,
    SelectSelectorConfig,
    TextSelector,
)
from homeassistant.loader import async_get_integration

from .api import BirgirClient, BirgirCodeExpiredError, BirgirError, DeviceCode
from .const import (
    BASE_URL,
    CONF_MAP_DAYS,
    CONF_NUMBER,
    CONF_SOURCE,
    CONF_TOKENS,
    CONF_URL,
    DEFAULT_MAP_DAYS,
    DOMAIN,
    FILTER,
    KAZERNE,
    MAX_FOLLOWED,
    MAX_MAP_DAYS,
)


async def _client(hass: HomeAssistant, url: str) -> BirgirClient:
    version = str((await async_get_integration(hass, DOMAIN)).version)
    return BirgirClient(async_get_clientsession(hass), url, version)


class BirgirConfigFlow(ConfigFlow, domain=DOMAIN):
    """Show a code and wait for its owner to approve it on Birgir."""

    VERSION = 1

    def __init__(self) -> None:
        """Start without a code."""
        self._url = BASE_URL
        self._api: BirgirClient | None = None
        self._code: DeviceCode | None = None
        self._waiting: asyncio.Task[dict[str, Any]] | None = None

    @classmethod
    @callback
    def async_get_supported_subentry_types(
        cls, config_entry: ConfigEntry
    ) -> dict[str, type[ConfigSubentryFlow]]:
        """What can be followed."""
        return {KAZERNE: KazerneFlow, FILTER: FilterFlow}

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> BirgirOptionsFlow:
        """How long pins stay on the map."""
        return BirgirOptionsFlow()

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Added by hand."""
        return await self.async_step_link()

    async def async_step_reauth(
        self, entry_data: Mapping[str, Any]
    ) -> ConfigFlowResult:
        """The link has ended."""
        self._url = entry_data[CONF_URL]
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Ask for a code only once its owner is there: it lasts 15 minutes."""
        if user_input is None:
            return self.async_show_form(step_id="reauth_confirm")
        return await self.async_step_link()

    async def async_step_link(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Show the code until it is approved."""
        if self._api is None:
            self._api = await _client(self.hass, self._url)
        if self._code is None:
            try:
                self._code = await self._api.request_code()
            except BirgirError:
                return self.async_abort(reason="cannot_connect")
        if self._waiting is None:
            self._waiting = self.hass.async_create_task(
                self._api.wait_for_approval(self._code)
            )
        if not self._waiting.done():
            return self.async_show_progress(
                step_id="link",
                progress_action="approve",
                description_placeholders={
                    "url": self._code.complete_url,
                    "page": self._code.url.removeprefix("https://"),
                    "code": self._code.user_code,
                },
                progress_task=self._waiting,
            )
        if self._waiting.exception():
            return self.async_show_progress_done(next_step_id="expired")
        return self.async_show_progress_done(next_step_id="linked")

    async def async_step_expired(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Offer a new code."""
        assert self._waiting is not None
        if user_input is None:
            expired = isinstance(self._waiting.exception(), BirgirCodeExpiredError)
            return self.async_show_form(
                step_id="expired",
                errors=None if expired else {"base": "cannot_connect"},
            )
        self._code = None
        self._waiting = None
        return await self.async_step_link()

    async def async_step_linked(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Keep the tokens."""
        assert self._waiting is not None
        data = {CONF_URL: self._url, CONF_TOKENS: self._waiting.result()}
        if self.source == SOURCE_REAUTH:
            return self.async_update_reload_and_abort(
                self._get_reauth_entry(), data=data
            )
        return self.async_create_entry(title="Birgir", data=data, description="follow")


class BirgirOptionsFlow(OptionsFlow):
    """How many days an inzet stays on the map."""

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Ask for it."""
        if user_input is not None:
            return self.async_create_entry(
                data={CONF_MAP_DAYS: int(user_input[CONF_MAP_DAYS])}
            )
        days = self.config_entry.options.get(CONF_MAP_DAYS, DEFAULT_MAP_DAYS)
        return self.async_show_form(
            step_id="init",
            data_schema=vol.Schema(
                {
                    vol.Required(CONF_MAP_DAYS, default=days): NumberSelector(
                        NumberSelectorConfig(min=1, max=MAX_MAP_DAYS, step=1)
                    )
                }
            ),
        )


class FollowFlow(ConfigSubentryFlow):
    """What following a kazerne and a filter share."""

    def _refusal(self) -> str | None:
        entry = self._get_entry()
        if entry.state is not ConfigEntryState.LOADED:
            return "not_loaded"
        if len(entry.subentries) >= MAX_FOLLOWED:
            return "too_many"
        return None

    def _followed(self) -> set[str]:
        return {s.data[CONF_SOURCE] for s in self._get_entry().subentries.values()}

    def _follow(
        self, source: str, title: str, extra: dict[str, Any]
    ) -> SubentryFlowResult:
        if source in self._followed():
            return self.async_abort(reason="already_configured")
        return self.async_create_entry(
            title=title, data={CONF_SOURCE: source, **extra}, unique_id=source
        )


class KazerneFlow(FollowFlow):
    """Find a kazerne by its name or town."""

    def __init__(self) -> None:
        """Start without results."""
        self._found: dict[str, dict[str, Any]] = {}

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> SubentryFlowResult:
        """Search."""
        if reason := self._refusal():
            return self.async_abort(reason=reason)
        errors: dict[str, str] = {}
        if user_input is not None:
            api = self._get_entry().runtime_data.client
            try:
                posts = await api.search_kazernes(user_input["query"])
            except BirgirError:
                errors["base"] = "cannot_connect"
            else:
                self._found = {str(p["number"]): p for p in posts}
                if self._found:
                    return await self.async_step_pick()
                errors["query"] = "nothing_found"
        return self.async_show_form(
            step_id="user",
            data_schema=self.add_suggested_values_to_schema(
                vol.Schema({vol.Required("query"): TextSelector()}), user_input
            ),
            errors=errors,
        )

    async def async_step_pick(
        self, user_input: dict[str, Any] | None = None
    ) -> SubentryFlowResult:
        """Choose among what was found."""
        if user_input is not None:
            post = self._found[user_input[KAZERNE]]
            return self._follow(
                f"station:{post['number']}",
                post["name"],
                {CONF_NUMBER: post["number"]},
            )
        options = [
            SelectOptionDict(
                value=number,
                label=" · ".join(p for p in (post["name"], post.get("town")) if p),
            )
            for number, post in self._found.items()
        ]
        return self.async_show_form(
            step_id="pick",
            data_schema=vol.Schema(
                {
                    vol.Required(KAZERNE, default=options[0]["value"]): SelectSelector(
                        SelectSelectorConfig(options=options)
                    )
                }
            ),
        )


class FilterFlow(FollowFlow):
    """Choose one of the account's saved filters."""

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> SubentryFlowResult:
        """Choose."""
        if reason := self._refusal():
            return self.async_abort(reason=reason)
        try:
            account = await self._get_entry().runtime_data.client.account()
        except BirgirError:
            return self.async_abort(reason="cannot_connect")
        followed = self._followed()
        filters = {
            f["code"]: f["name"]
            for f in account["filters"]
            if f"filter:{f['code']}" not in followed
        }
        if not filters:
            return self.async_abort(reason="no_filters")
        if user_input is not None and user_input[FILTER] in filters:
            code = user_input[FILTER]
            return self._follow(f"filter:{code}", filters[code], {})
        return self.async_show_form(
            step_id="user",
            data_schema=vol.Schema(
                {
                    vol.Required(FILTER): SelectSelector(
                        SelectSelectorConfig(
                            options=[
                                SelectOptionDict(value=c, label=n)
                                for c, n in filters.items()
                            ]
                        )
                    )
                }
            ),
        )
