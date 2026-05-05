from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timedelta
from typing import Any

import aiohttp
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
from homeassistant.util import dt as dt_util

from .const import (
    API_BASE_URL,
    API_REQUESTED_WITH,
    CONF_DIVISION_ID,
    CONF_LEAGUE_ID,
    CONF_PLAYER_ID,
    CONF_PLAYER_NAME,
    CONF_SCAN_INTERVAL,
    CONF_SEASON_ID,
    CONF_SPORT,
    CONF_TEAM_ID,
    CONF_TEAM_NAME,
    DEFAULT_API_KEY,
    DOMAIN,
    LIVE_SCAN_INTERVAL_SECONDS,
    RECENT_RESULTS_DAYS,
    STATUS_FINAL,
    STATUS_FORFEIT,
    STATUS_IN_PROGRESS,
)

_LOGGER = logging.getLogger(__name__)

CONSECUTIVE_FAILURE_THRESHOLD = 5


class AuthFailedError(Exception):
    pass


class ShiftStatsAPI:
    def __init__(
        self, session: aiohttp.ClientSession, api_key: str = DEFAULT_API_KEY
    ) -> None:
        self._session = session
        self._api_key = api_key
        self._ticket_hash: str | None = None

    @property
    def is_authenticated(self) -> bool:
        return self._ticket_hash is not None

    async def authenticate(self) -> None:
        url = f"{API_BASE_URL}/login"
        headers = {
            "Accept": "application/json",
            "Content-Type": "application/json",
            "X-Requested-With": API_REQUESTED_WITH,
        }
        try:
            async with self._session.post(
                url, params={"key": self._api_key}, headers=headers
            ) as resp:
                if resp.status != 200:
                    raise AuthFailedError(f"Login failed: HTTP {resp.status}")
                data = await resp.json(content_type=None)
        except aiohttp.ClientError as err:
            raise AuthFailedError(f"Login request failed: {err}") from err

        ticket = data.get("ticket") or {}
        self._ticket_hash = ticket.get("hash")
        if not self._ticket_hash:
            raise AuthFailedError("No ticket hash in login response")

    async def _request(
        self,
        path: str,
        params: list[tuple[str, str]] | dict[str, Any] | None = None,
        *,
        _retry: bool = True,
    ) -> Any:
        if not self.is_authenticated:
            await self.authenticate()

        url = f"{API_BASE_URL}{path}"
        headers = {
            "Accept": "application/json",
            "Content-Type": "application/json",
            "X-Requested-With": API_REQUESTED_WITH,
            "Authorization": f'StatsAuth ticket="{self._ticket_hash}"',
        }

        try:
            async with self._session.get(
                url, params=params, headers=headers
            ) as resp:
                if resp.status == 401 and _retry:
                    _LOGGER.debug("Got 401, re-authenticating")
                    self._ticket_hash = None
                    await self.authenticate()
                    return await self._request(path, params, _retry=False)
                resp.raise_for_status()
                return await resp.json(content_type=None)
        except aiohttp.ClientResponseError as err:
            if err.status == 401:
                raise AuthFailedError("Authentication failed after retry") from err
            raise

    async def get_season_divisions(self, season_id: str) -> list[dict]:
        data = await self._request(f"/season/{season_id}/divisions")
        if isinstance(data, list):
            return data
        if isinstance(data, dict):
            return data.get("divisions", [])
        return []

    async def get_division_teams(self, division_id: int | str) -> list[dict]:
        data = await self._request(f"/division/{division_id}/teams")
        if isinstance(data, list):
            return data
        if isinstance(data, dict):
            return data.get("teams", [])
        return []

    async def get_division_games(self, division_id: int | str) -> list[dict]:
        data = await self._request(f"/division/{division_id}/games")
        if isinstance(data, list):
            return data
        if isinstance(data, dict):
            return data.get("games", [])
        return []

    async def get_division_standings(self, division_id: int | str) -> dict:
        data = await self._request(
            f"/division/{division_id}/standings",
            params={"type": "Regular Season"},
        )
        return data if isinstance(data, dict) else {}

    async def get_team_games(
        self,
        team_id: int | str,
        *,
        future: bool = False,
        today: bool = False,
        past: bool = False,
    ) -> list[dict]:
        params: list[tuple[str, str]] = []
        if future:
            params.append(("future", "true"))
        if today:
            params.append(("today", "true"))
        if past:
            params.append(("past", "true"))
        data = await self._request(f"/team/{team_id}/games", params=params or None)
        if isinstance(data, list):
            return data
        if isinstance(data, dict):
            return data.get("games", [])
        return []

    async def get_team_players(self, team_id: int | str) -> list[dict]:
        data = await self._request(
            f"/team/{team_id}/players", params={"status": "active"}
        )
        if isinstance(data, list):
            return data
        if isinstance(data, dict):
            return data.get("players", [])
        return []

    async def get_division_leaders(
        self,
        division_id: int | str,
        metrics: list[str],
        limit: int = 500,
    ) -> dict:
        params: list[tuple[str, str]] = [
            ("type", "Regular Season"),
            ("limit", str(limit)),
        ]
        for metric in metrics:
            params.append(("metrics[]", metric))
        data = await self._request(f"/division/{division_id}/leaders", params=params)
        return data if isinstance(data, dict) else {}


def _parse_game_time(game: dict) -> datetime | None:
    for key in ("start_time", "date_time", "date"):
        raw = game.get(key)
        if not raw:
            continue
        try:
            parsed = dt_util.parse_datetime(str(raw))
            if parsed is not None:
                if parsed.tzinfo is None:
                    parsed = parsed.replace(tzinfo=dt_util.UTC)
                return parsed
        except (ValueError, TypeError):
            continue
    return None


def _normalize_game(raw: dict) -> dict:
    home = raw.get("home_team") or {}
    away = raw.get("away_team") or {}
    return {
        "id": raw.get("id"),
        "status": raw.get("status", "Unknown"),
        "start_time": _parse_game_time(raw),
        "home_team_id": home.get("id"),
        "home_team_name": home.get("name") or home.get("location", ""),
        "away_team_id": away.get("id"),
        "away_team_name": away.get("name") or away.get("location", ""),
        "home_score": raw.get("home_score"),
        "away_score": raw.get("away_score"),
        "arena": raw.get("arena") or raw.get("venue") or raw.get("location") or "",
        "arena_location": (
            raw.get("arena_location")
            or raw.get("arena_address")
            or raw.get("arena_city")
            or ""
        ),
        "period": raw.get("period"),
        "time_remaining": raw.get("time_remaining") or raw.get("clock"),
    }


def ordinal(n: int) -> str:
    if 11 <= (n % 100) <= 13:
        suffix = "th"
    else:
        suffix = {1: "st", 2: "nd", 3: "rd"}.get(n % 10, "th")
    return f"{n}{suffix}"


class ShiftStatsCoordinator(DataUpdateCoordinator):
    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        self.league_id: str = entry.data[CONF_LEAGUE_ID]
        self.season_id: str = entry.data[CONF_SEASON_ID]
        self.team_id: int = entry.data[CONF_TEAM_ID]
        self.team_name: str = entry.data[CONF_TEAM_NAME]
        self.division_id: int = entry.data[CONF_DIVISION_ID]
        self.player_id: int = entry.data[CONF_PLAYER_ID]
        self.player_name: str = entry.data[CONF_PLAYER_NAME]
        self.sport: str = entry.data.get(CONF_SPORT, "hockey")

        self._normal_interval = timedelta(minutes=entry.data[CONF_SCAN_INTERVAL])
        self._live_interval = timedelta(seconds=LIVE_SCAN_INTERVAL_SECONDS)
        self._was_live = False
        self._consecutive_failures = 0
        self._last_known_data: dict | None = None
        self._api = ShiftStatsAPI(async_get_clientsession(hass))

        super().__init__(
            hass,
            _LOGGER,
            name=f"{DOMAIN}_{self.season_id}_{self.team_id}",
            update_interval=self._normal_interval,
        )

    async def _async_update_data(self) -> dict:
        try:
            data = await self._fetch_all_data()
            self._consecutive_failures = 0
            self._last_known_data = data
            return data
        except ConfigEntryAuthFailed:
            raise
        except AuthFailedError as err:
            raise ConfigEntryAuthFailed(str(err)) from err
        except Exception as err:
            self._consecutive_failures += 1
            if self._consecutive_failures >= CONSECUTIVE_FAILURE_THRESHOLD:
                _LOGGER.error(
                    "ShiftStats repeated failures (%d) for %s: %s",
                    self._consecutive_failures,
                    self.team_name,
                    err,
                )
            else:
                _LOGGER.warning(
                    "ShiftStats update failed for %s: %s",
                    self.team_name,
                    err,
                )
            if self._last_known_data is not None:
                return self._last_known_data
            raise UpdateFailed(f"Initial data fetch failed: {err}") from err

    async def _fetch_all_data(self) -> dict:
        if not self._api.is_authenticated:
            await self._api.authenticate()

        divisions = await self._api.get_season_divisions(self.season_id)
        division_ids = [d.get("id") for d in divisions if d.get("id")]

        division_game_results = await asyncio.gather(
            *[self._api.get_division_games(did) for did in division_ids],
            return_exceptions=True,
        )

        all_league_raw: list[dict] = []
        for result in division_game_results:
            if isinstance(result, Exception):
                _LOGGER.debug("Failed to fetch division games: %s", result)
                continue
            all_league_raw.extend(result)  # type: ignore[arg-type]

        all_league_games = [_normalize_game(g) for g in all_league_raw]

        live_league_games = [
            g for g in all_league_games if g["status"] == STATUS_IN_PROGRESS
        ]

        cutoff = dt_util.utcnow() - timedelta(days=RECENT_RESULTS_DAYS)
        recent_league_results = sorted(
            [
                g
                for g in all_league_games
                if g["status"] in (STATUS_FINAL, STATUS_FORFEIT)
                and g["start_time"] is not None
                and g["start_time"] >= cutoff
            ],
            key=lambda g: g["start_time"],  # type: ignore[return-value]
            reverse=True,
        )

        any_live = len(live_league_games) > 0
        if any_live and not self._was_live:
            self.update_interval = self._live_interval
            self._was_live = True
            _LOGGER.debug(
                "Live games detected — switching to 60s polling for %s", self.team_name
            )
        elif not any_live and self._was_live:
            self.update_interval = self._normal_interval
            self._was_live = False
            _LOGGER.debug(
                "No live games — reverting to normal polling for %s", self.team_name
            )

        (
            upcoming_raw,
            past_raw,
            standings_raw,
            _players_raw,
            leaders_raw,
        ) = await asyncio.gather(
            self._api.get_team_games(self.team_id, future=True, today=True),
            self._api.get_team_games(self.team_id, past=True),
            self._api.get_division_standings(self.division_id),
            self._api.get_team_players(self.team_id),
            self._api.get_division_leaders(
                self.division_id,
                ["goals", "assists", "points", "penalty_minutes"],
            ),
        )

        _sentinel = datetime.max.replace(tzinfo=dt_util.UTC)
        _sentinel_min = datetime.min.replace(tzinfo=dt_util.UTC)

        upcoming_games = sorted(
            [_normalize_game(g) for g in upcoming_raw],
            key=lambda g: g["start_time"] or _sentinel,
        )
        past_games = sorted(
            [_normalize_game(g) for g in past_raw],
            key=lambda g: g["start_time"] or _sentinel_min,
            reverse=True,
        )

        live_game = next(
            (
                g
                for g in live_league_games
                if g["home_team_id"] == self.team_id
                or g["away_team_id"] == self.team_id
            ),
            None,
        )
        if live_game is None:
            live_game = next(
                (g for g in upcoming_games if g["status"] == STATUS_IN_PROGRESS),
                None,
            )

        standings = self._parse_standings(standings_raw)
        player_stats = self._parse_player_stats(leaders_raw)

        return {
            "upcoming_games": upcoming_games[:20],
            "live_game": live_game,
            "past_games": past_games[:10],
            "standings": standings,
            "player_stats": player_stats,
            "live_league_games": live_league_games,
            "recent_league_results": recent_league_results,
        }

    def _parse_standings(self, raw: dict) -> dict | None:
        teams = raw.get("teams") or raw.get("standings") or []
        if not teams:
            return None
        for entry in teams:
            team = entry.get("team") or {}
            if team.get("id") == self.team_id:
                rank = entry.get("rank", 0) or 0
                return {
                    "rank": rank,
                    "rank_display": ordinal(rank) if rank else "—",
                    "wins": entry.get("wins", 0) or 0,
                    "losses": entry.get("losses", 0) or 0,
                    "overtime_losses": entry.get("overtime_losses")
                    or entry.get("ot_losses", 0)
                    or 0,
                    "ties": entry.get("ties", 0) or 0,
                    "points": entry.get("points", 0) or 0,
                    "games_played": entry.get("games_played", 0) or 0,
                    "team_name": team.get("name", self.team_name),
                }
        return None

    def _parse_player_stats(self, raw: dict) -> dict:
        stats: dict[str, Any] = {
            "player_name": self.player_name,
            "goals": 0,
            "assists": 0,
            "points": 0,
            "penalty_minutes": 0,
            "games_played": 0,
        }
        for metric in ("goals", "assists", "points", "penalty_minutes"):
            entries = raw.get(metric) or []
            for entry in entries:
                player = entry.get("player") or {}
                if player.get("id") == self.player_id:
                    stats[metric] = entry.get("total", 0) or 0
                    if not stats["games_played"] and entry.get("games_played"):
                        stats["games_played"] = entry.get("games_played", 0) or 0
                    break
        return stats
