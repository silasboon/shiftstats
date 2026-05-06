from __future__ import annotations

import logging
from typing import Any

import voluptuous as vol
from homeassistant.config_entries import ConfigEntry, ConfigFlow, ConfigFlowResult, OptionsFlow
from homeassistant.core import callback
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers import selector
from homeassistant.util import dt as dt_util

from .const import (
    CONF_DIVISION_ID,
    CONF_LEAGUE_ID,
    CONF_PLAYER_IDS,
    CONF_PLAYER_NAMES,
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
from .coordinator import AuthFailedError, ShiftStatsAPI, _names_match, _parse_game_time

_LOGGER = logging.getLogger(__name__)


def _detect_sport(data: Any) -> str:
    """Sniff a sport string from any API dict and normalise to a known value."""
    if not isinstance(data, dict):
        return ""
    for field in ("sport", "sport_type", "league_type", "type", "name", "title"):
        value = str(data.get(field) or "").lower()
        for sport in SPORTS:
            if sport in value:
                return sport
    return ""


async def _find_active_season_teams(
    api: ShiftStatsAPI, league_id: str
) -> tuple[str, list[dict], str]:
    """Return (season_id, teams_with_division_id, sport) for the season with the soonest upcoming game."""
    # Try to detect sport from the league record first
    detected_sport = ""
    try:
        league_data = await api._request(f"/league/{league_id}")
        detected_sport = _detect_sport(league_data)
    except Exception:
        pass

    seasons_raw = await api._request(f"/league/{league_id}/seasons")
    if not isinstance(seasons_raw, list):
        raise ValueError("Unexpected seasons response")

    now = dt_util.utcnow()
    best_season_id: str | None = None
    best_game_dt = None
    best_teams: list[dict] = []

    for season in seasons_raw:
        sid = str(season.get("id", ""))
        if not sid:
            continue
        try:
            divisions = await api.get_season_divisions(sid)
        except Exception:
            continue

        season_teams: list[dict] = []
        season_earliest = None

        for div in divisions:
            did = div.get("id")
            if not did:
                continue
            try:
                teams = await api.get_division_teams(did)
            except Exception:
                continue
            for team in teams:
                team["division_id"] = did
                season_teams.append(team)

            # Sample one team's upcoming games to check if season is active
            if season_teams and season_earliest is None:
                try:
                    sample_tid = season_teams[-1]["id"]
                    games = await api.get_team_games(sample_tid, future=True, today=True)
                    for g in games:
                        gt = _parse_game_time(g)
                        if gt and gt > now:
                            if season_earliest is None or gt < season_earliest:
                                season_earliest = gt
                except Exception:
                    pass

        if season_earliest is not None:
            if best_game_dt is None or season_earliest < best_game_dt:
                best_game_dt = season_earliest
                best_season_id = sid
                best_teams = season_teams
                # Try to sniff sport from season data if not already found
                if not detected_sport:
                    detected_sport = _detect_sport(season)

    if best_season_id is None or not best_teams:
        raise ValueError("No active seasons found for this league")

    return best_season_id, best_teams, detected_sport


class ShiftStatsConfigFlow(ConfigFlow, domain=DOMAIN):
    VERSION = 1

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> ShiftStatsOptionsFlow:
        return ShiftStatsOptionsFlow(config_entry)

    def __init__(self) -> None:
        self._league_id: str = ""
        self._season_id: str = ""
        self._sport: str = ""
        self._scan_interval: int = DEFAULT_SCAN_INTERVAL
        self._teams: list[dict] = []
        self._players: list[dict] = []
        self._selected_team: dict = {}
        self._api: ShiftStatsAPI | None = None

    # ------------------------------------------------------------------
    # Step 1 — league ID only
    # ------------------------------------------------------------------

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        errors: dict[str, str] = {}

        if user_input is not None:
            self._league_id = str(user_input[CONF_LEAGUE_ID]).strip()
            self._scan_interval = int(user_input.get(CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL))

            try:
                api = await self._get_api()
                season_id, teams, sport = await _find_active_season_teams(api, self._league_id)
            except AuthFailedError:
                errors["base"] = "invalid_auth"
            except Exception:
                _LOGGER.exception("Failed to find active season for league %s", self._league_id)
                errors["base"] = "cannot_connect"
            else:
                if not teams:
                    errors[CONF_LEAGUE_ID] = "no_teams_found"
                else:
                    self._season_id = season_id
                    self._teams = teams
                    self._sport = sport
                    return await self.async_step_team()

        return self.async_show_form(
            step_id="user",
            data_schema=vol.Schema(
                {
                    vol.Required(CONF_LEAGUE_ID): selector.TextSelector(
                        selector.TextSelectorConfig(type=selector.TextSelectorType.TEXT)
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
            ),
            errors=errors,
        )

    # ------------------------------------------------------------------
    # Step 2 — pick team from dropdown
    # ------------------------------------------------------------------

    async def async_step_team(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        errors: dict[str, str] = {}

        if user_input is not None:
            team_id = int(user_input["team_id"])
            team = next((t for t in self._teams if t["id"] == team_id), None)
            if team is None:
                errors["base"] = "unknown"
            else:
                self._selected_team = team
                try:
                    api = await self._get_api()
                    players = await api.get_team_players(team_id)
                except Exception:
                    _LOGGER.exception("Failed to fetch players")
                    errors["base"] = "cannot_connect"
                else:
                    if not players:
                        errors["base"] = "no_players_found"
                    else:
                        self._players = players
                        return await self.async_step_player()

        options = [
            selector.SelectOptionDict(value=str(t["id"]), label=t["name"])
            for t in sorted(self._teams, key=lambda t: t["name"])
        ]

        return self.async_show_form(
            step_id="team",
            data_schema=vol.Schema(
                {
                    vol.Required("team_id"): selector.SelectSelector(
                        selector.SelectSelectorConfig(
                            options=options,
                            mode=selector.SelectSelectorMode.DROPDOWN,
                        )
                    ),
                }
            ),
            errors=errors,
        )

    # ------------------------------------------------------------------
    # Step 3 — pick one or more players
    # ------------------------------------------------------------------

    async def async_step_player(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        errors: dict[str, str] = {}

        if user_input is not None:
            selected_ids = user_input.get("player_ids", [])
            if not selected_ids:
                errors["base"] = "no_players_found"
            else:
                player_ids = [int(pid) for pid in selected_ids]
                selected = [p for p in self._players if p["id"] in player_ids]
                player_names = [
                    f"{p.get('first_name', '')} {p.get('last_name', '')}".strip()
                    for p in selected
                ]
                team = self._selected_team

                data = {
                    CONF_LEAGUE_ID: self._league_id,
                    CONF_SEASON_ID: self._season_id,
                    CONF_SCAN_INTERVAL: self._scan_interval,
                    CONF_TEAM_ID: team["id"],
                    CONF_TEAM_NAME: team["name"],
                    CONF_DIVISION_ID: team["division_id"],
                    CONF_PLAYER_IDS: player_ids,
                    CONF_PLAYER_NAMES: player_names,
                    CONF_SPORT: self._sport,
                }

                await self.async_set_unique_id(f"{self._season_id}_{team['id']}")
                self._abort_if_unique_id_configured()

                return self.async_create_entry(title=team["name"], data=data)

        options = [
            selector.SelectOptionDict(
                value=str(p["id"]),
                label=f"{p.get('first_name', '')} {p.get('last_name', '')}".strip(),
            )
            for p in sorted(
                self._players,
                key=lambda p: (p.get("last_name") or "", p.get("first_name") or ""),
            )
        ]

        return self.async_show_form(
            step_id="player",
            data_schema=vol.Schema(
                {
                    vol.Required("player_ids"): selector.SelectSelector(
                        selector.SelectSelectorConfig(
                            options=options,
                            multiple=True,
                            mode=selector.SelectSelectorMode.DROPDOWN,
                        )
                    ),
                }
            ),
            errors=errors,
        )

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------

    async def _get_api(self) -> ShiftStatsAPI:
        if self._api is None:
            self._api = ShiftStatsAPI(async_get_clientsession(self.hass))
        if not self._api.is_authenticated:
            await self._api.authenticate()
        return self._api


class ShiftStatsOptionsFlow(OptionsFlow):
    def __init__(self, config_entry: ConfigEntry) -> None:
        self._entry = config_entry
        self._new_season_id: str = ""
        self._new_team_id: int = 0
        self._new_division_id: int = 0
        self._new_team_name: str = ""
        self._new_scan_interval: int = DEFAULT_SCAN_INTERVAL
        self._players: list[dict] = []

    # ------------------------------------------------------------------
    # Step 1 — season and update interval
    # ------------------------------------------------------------------

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        errors: dict[str, str] = {}

        if user_input is not None:
            new_season = str(user_input[CONF_SEASON_ID]).strip()
            self._new_scan_interval = int(user_input[CONF_SCAN_INTERVAL])
            current_season = str(self._entry.data[CONF_SEASON_ID])

            if new_season != current_season:
                try:
                    team_info = await self._find_team(new_season)
                except Exception:
                    _LOGGER.exception("Options flow season change failed")
                    errors[CONF_SEASON_ID] = "cannot_connect"
                else:
                    self._new_season_id = new_season
                    self._new_team_id = team_info["team_id"]
                    self._new_division_id = team_info["division_id"]
                    self._new_team_name = team_info["team_name"]
                    self._players = team_info["players"]
                    return await self.async_step_players()
            else:
                self._new_season_id = current_season
                self._new_team_id = self._entry.data[CONF_TEAM_ID]
                self._new_division_id = self._entry.data[CONF_DIVISION_ID]
                self._new_team_name = self._entry.data[CONF_TEAM_NAME]
                try:
                    api = ShiftStatsAPI(async_get_clientsession(self.hass))
                    await api.authenticate()
                    self._players = await api.get_team_players(self._new_team_id)
                except Exception:
                    _LOGGER.exception("Options flow failed to fetch players")
                    errors["base"] = "cannot_connect"
                if not errors:
                    return await self.async_step_players()

        return self.async_show_form(
            step_id="init",
            data_schema=vol.Schema(
                {
                    vol.Required(
                        CONF_SEASON_ID,
                        default=str(self._entry.data.get(CONF_SEASON_ID, "")),
                    ): selector.TextSelector(
                        selector.TextSelectorConfig(type=selector.TextSelectorType.TEXT)
                    ),
                    vol.Optional(
                        CONF_SCAN_INTERVAL,
                        default=self._entry.data.get(CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL),
                    ): selector.NumberSelector(
                        selector.NumberSelectorConfig(
                            min=MIN_SCAN_INTERVAL,
                            max=MAX_SCAN_INTERVAL,
                            step=1,
                            mode=selector.NumberSelectorMode.BOX,
                        )
                    ),
                }
            ),
            description_placeholders={
                "team_name": self._entry.data.get(CONF_TEAM_NAME, ""),
                "current_season": str(self._entry.data.get(CONF_SEASON_ID, "")),
            },
            errors=errors,
        )

    # ------------------------------------------------------------------
    # Step 2 — pick tracked players
    # ------------------------------------------------------------------

    async def async_step_players(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        errors: dict[str, str] = {}

        if user_input is not None:
            selected_ids = user_input.get("player_ids", [])
            if not selected_ids:
                errors["base"] = "no_players_found"
            else:
                player_ids = [int(pid) for pid in selected_ids]
                selected = [p for p in self._players if p["id"] in player_ids]
                player_names = [
                    f"{p.get('first_name', '')} {p.get('last_name', '')}".strip()
                    for p in selected
                ]
                self.hass.config_entries.async_update_entry(
                    self._entry,
                    data={
                        **self._entry.data,
                        CONF_SEASON_ID: self._new_season_id,
                        CONF_TEAM_ID: self._new_team_id,
                        CONF_DIVISION_ID: self._new_division_id,
                        CONF_TEAM_NAME: self._new_team_name,
                        CONF_PLAYER_IDS: player_ids,
                        CONF_PLAYER_NAMES: player_names,
                        CONF_SCAN_INTERVAL: self._new_scan_interval,
                    },
                )
                return self.async_create_entry(title="", data={})

        # Pre-select currently tracked players (match by ID, fall back to name if season changed)
        current_ids: list[int] = self._entry.data.get(CONF_PLAYER_IDS) or []
        if not current_ids:
            old_id = self._entry.data.get("player_id")
            current_ids = [old_id] if old_id else []

        season_changed = self._new_season_id != str(self._entry.data.get(CONF_SEASON_ID, ""))
        if season_changed:
            current_names: list[str] = self._entry.data.get(CONF_PLAYER_NAMES) or []
            if not current_names:
                old_name = self._entry.data.get("player_name", "")
                current_names = [old_name] if old_name else []
            matched_ids = []
            for pname in current_names:
                for p in self._players:
                    fn = p.get("first_name") or ""
                    ln = p.get("last_name") or ""
                    if _names_match(f"{fn} {ln}".strip(), pname):
                        matched_ids.append(p["id"])
                        break
            current_ids = matched_ids

        options = [
            selector.SelectOptionDict(
                value=str(p["id"]),
                label=f"{p.get('first_name', '')} {p.get('last_name', '')}".strip(),
            )
            for p in sorted(
                self._players,
                key=lambda p: (p.get("last_name") or "", p.get("first_name") or ""),
            )
        ]

        return self.async_show_form(
            step_id="players",
            data_schema=vol.Schema(
                {
                    vol.Required(
                        "player_ids",
                        default=[str(pid) for pid in current_ids],
                    ): selector.SelectSelector(
                        selector.SelectSelectorConfig(
                            options=options,
                            multiple=True,
                            mode=selector.SelectSelectorMode.DROPDOWN,
                        )
                    ),
                }
            ),
            errors=errors,
        )

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------

    async def _find_team(self, season_id: str) -> dict:
        api = ShiftStatsAPI(async_get_clientsession(self.hass))
        await api.authenticate()

        team_name: str = self._entry.data[CONF_TEAM_NAME]
        divisions = await api.get_season_divisions(season_id)
        for div in divisions:
            did = div.get("id")
            if not did:
                continue
            teams = await api.get_division_teams(did)
            for team in teams:
                if not _names_match(team.get("name", ""), team_name):
                    continue
                tid = team.get("id")
                players = await api.get_team_players(tid)
                return {
                    "team_id": tid,
                    "division_id": did,
                    "team_name": team.get("name", team_name),
                    "players": players,
                }

        raise ValueError(f"Team '{team_name}' not found in season {season_id}")
