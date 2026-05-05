from __future__ import annotations

import logging
from typing import Any

import voluptuous as vol
from homeassistant.config_entries import ConfigFlow, ConfigFlowResult
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers import selector

from .const import (
    CONF_DIVISION_ID,
    CONF_LEAGUE_ID,
    CONF_PLAYER_ID,
    CONF_PLAYER_NAME,
    CONF_SCAN_INTERVAL,
    CONF_SEASON_ID,
    CONF_SPORT,
    CONF_TEAM_ID,
    CONF_TEAM_NAME,
    DEFAULT_SCAN_INTERVAL,
    DOMAIN,
    MAX_SCAN_INTERVAL,
    MIN_SCAN_INTERVAL,
    SPORTS,
)
from .coordinator import AuthFailedError, ShiftStatsAPI

_LOGGER = logging.getLogger(__name__)


class CannotConnectError(Exception):
    pass


class TeamNotFoundError(Exception):
    pass


class PlayerNotFoundError(Exception):
    pass


def _names_match(api_name: str, user_name: str) -> bool:
    a = api_name.lower().strip()
    b = user_name.lower().strip()
    return a == b or b in a or a in b


class ShiftStatsConfigFlow(ConfigFlow, domain=DOMAIN):
    VERSION = 1

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        errors: dict[str, str] = {}

        if user_input is not None:
            try:
                discovered = await self._validate_input(user_input)
            except CannotConnectError:
                errors["base"] = "cannot_connect"
            except TeamNotFoundError:
                errors[CONF_TEAM_NAME] = "team_not_found"
            except PlayerNotFoundError:
                errors[CONF_PLAYER_NAME] = "player_not_found"
            except AuthFailedError:
                errors["base"] = "invalid_auth"
            except Exception:
                _LOGGER.exception("Unexpected error during ShiftStats config flow")
                errors["base"] = "unknown"
            else:
                data = {**user_input, **discovered}
                unique_id = (
                    f"{data[CONF_SEASON_ID]}_{data[CONF_TEAM_ID]}"
                )
                await self.async_set_unique_id(unique_id)
                self._abort_if_unique_id_configured()

                sport_label = data.get(CONF_SPORT, "").capitalize()
                title = f"{discovered[CONF_TEAM_NAME]} ({sport_label})"
                return self.async_create_entry(title=title, data=data)

        schema = vol.Schema(
            {
                vol.Required(CONF_LEAGUE_ID): selector.TextSelector(
                    selector.TextSelectorConfig(type=selector.TextSelectorType.TEXT)
                ),
                vol.Required(CONF_SEASON_ID): selector.TextSelector(
                    selector.TextSelectorConfig(type=selector.TextSelectorType.TEXT)
                ),
                vol.Required(CONF_TEAM_NAME): selector.TextSelector(
                    selector.TextSelectorConfig(type=selector.TextSelectorType.TEXT)
                ),
                vol.Required(CONF_PLAYER_NAME): selector.TextSelector(
                    selector.TextSelectorConfig(type=selector.TextSelectorType.TEXT)
                ),
                vol.Required(CONF_SPORT, default=SPORTS[1]): selector.SelectSelector(
                    selector.SelectSelectorConfig(
                        options=[
                            selector.SelectOptionDict(
                                value=s,
                                label=s.capitalize(),
                            )
                            for s in SPORTS
                        ],
                        mode=selector.SelectSelectorMode.DROPDOWN,
                    )
                ),
                vol.Optional(
                    CONF_SCAN_INTERVAL, default=DEFAULT_SCAN_INTERVAL
                ): selector.NumberSelector(
                    selector.NumberSelectorConfig(
                        min=MIN_SCAN_INTERVAL,
                        max=MAX_SCAN_INTERVAL,
                        step=1,
                        mode=selector.NumberSelectorMode.BOX,
                    )
                ),
            }
        )

        return self.async_show_form(
            step_id="user",
            data_schema=schema,
            errors=errors,
        )

    async def _validate_input(self, data: dict[str, Any]) -> dict[str, Any]:
        session = async_get_clientsession(self.hass)
        api = ShiftStatsAPI(session)

        try:
            await api.authenticate()
        except AuthFailedError:
            raise
        except Exception as err:
            raise CannotConnectError from err

        try:
            divisions = await api.get_season_divisions(str(data[CONF_SEASON_ID]))
        except Exception as err:
            raise CannotConnectError from err

        if not divisions:
            raise CannotConnectError(
                f"No divisions found for season {data[CONF_SEASON_ID]}"
            )

        team_id: int | None = None
        division_id: int | None = None
        team_name: str | None = None

        for division in divisions:
            did = division.get("id")
            if not did:
                continue
            try:
                teams = await api.get_division_teams(did)
            except Exception:
                continue
            for team in teams:
                if _names_match(team.get("name", ""), str(data[CONF_TEAM_NAME])):
                    team_id = team.get("id")
                    division_id = did
                    team_name = team.get("name")
                    break
            if team_id is not None:
                break

        if team_id is None:
            raise TeamNotFoundError(
                f"Team '{data[CONF_TEAM_NAME]}' not found in season {data[CONF_SEASON_ID]}"
            )

        try:
            players = await api.get_team_players(team_id)
        except Exception as err:
            raise CannotConnectError from err

        player_id: int | None = None
        player_name: str | None = None

        for player in players:
            if _names_match(player.get("name", ""), str(data[CONF_PLAYER_NAME])):
                player_id = player.get("id")
                player_name = player.get("name")
                break

        if player_id is None:
            raise PlayerNotFoundError(
                f"Player '{data[CONF_PLAYER_NAME]}' not found on team"
            )

        return {
            CONF_TEAM_ID: team_id,
            CONF_DIVISION_ID: division_id,
            CONF_TEAM_NAME: team_name or str(data[CONF_TEAM_NAME]),
            CONF_PLAYER_ID: player_id,
            CONF_PLAYER_NAME: player_name or str(data[CONF_PLAYER_NAME]),
            CONF_SCAN_INTERVAL: int(data.get(CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL)),
        }
