from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timedelta
from typing import Any
from urllib.parse import quote_plus

SEASON_CHECK_INTERVAL = timedelta(hours=12)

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
    CONF_PLAYER_IDS,
    CONF_PLAYER_NAME,
    CONF_PLAYER_NAMES,
    CONF_SCAN_INTERVAL,
    CONF_SEASON_ID,
    CONF_SPORT,
    CONF_TEAM_ID,
    CONF_TEAM_NAME,
    DEFAULT_API_KEY,
    DOMAIN,
    LIVE_SCAN_INTERVAL_SECONDS,
    RECENT_RESULTS_DAYS,
    SPORT_ICONS,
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
            "X-Requested-With": API_REQUESTED_WITH,
        }
        try:
            async with self._session.get(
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

def _parse_game_time(game: dict) -> datetime | None:
    for key in ("datetime_tz", "datetime", "date"):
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


def _normalize_game(raw: dict, team_names: dict[int, str] | None = None) -> dict:
    team_names = team_names or {}
    stats = raw.get("stats") or {}
    clock = raw.get("clock") or {}

    home_id: int | None = raw.get("home_team_id")
    away_id: int | None = raw.get("away_team_id")

    # Scores live in stats sub-object for completed games
    home_score = stats.get("home_score") if stats.get("home_score") else raw.get("home_score")
    away_score = stats.get("away_score") if stats.get("away_score") else raw.get("away_score")

    # Format clock seconds as M:SS
    time_remaining: str | None = None
    clock_secs = clock.get("time")
    if clock_secs is not None:
        try:
            secs = int(clock_secs)
            time_remaining = f"{secs // 60}:{secs % 60:02d}"
        except (ValueError, TypeError):
            pass

    arena = (
        raw.get("arena")
        or raw.get("arena_name")
        or raw.get("facility")
        or raw.get("venue")
        or ""
    )
    arena_location = (
        raw.get("arena_location")
        or raw.get("arena_city")
        or raw.get("city")
        or raw.get("location")
        or ""
    )
    query_parts = [p for p in [arena, arena_location] if p]
    maps_url = (
        f"https://www.google.com/maps/search/?api=1&query={quote_plus(', '.join(query_parts))}"
        if query_parts
        else ""
    )

    return {
        "id": raw.get("id"),
        "status": raw.get("status", "Unknown"),
        "start_time": _parse_game_time(raw),
        "home_team_id": home_id,
        "home_team_name": team_names.get(home_id, f"Team {home_id}") if home_id else "",
        "away_team_id": away_id,
        "away_team_name": team_names.get(away_id, f"Team {away_id}") if away_id else "",
        "home_score": home_score,
        "away_score": away_score,
        "venue": arena,
        "venue_city": arena_location,
        "maps_url": maps_url,
        "period": clock.get("period"),
        "time_remaining": time_remaining,
    }


def ordinal(n: int) -> str:
    if 11 <= (n % 100) <= 13:
        suffix = "th"
    else:
        suffix = {1: "st", 2: "nd", 3: "rd"}.get(n % 10, "th")
    return f"{n}{suffix}"


def _names_match(api_name: str, user_name: str) -> bool:
    a = api_name.lower().strip()
    b = user_name.lower().strip()
    return a == b or b in a or a in b


class ShiftStatsCoordinator(DataUpdateCoordinator):
    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        self.league_id: str = entry.data[CONF_LEAGUE_ID]
        self.season_id: str = entry.data[CONF_SEASON_ID]
        self.team_id: int = entry.data[CONF_TEAM_ID]
        self.team_name: str = entry.data[CONF_TEAM_NAME]
        self.division_id: int = entry.data[CONF_DIVISION_ID]
        # Support both new multi-player format and old single-player installs
        _player_ids = entry.data.get(CONF_PLAYER_IDS)
        if _player_ids is None:
            _old_id = entry.data.get(CONF_PLAYER_ID)
            _player_ids = [_old_id] if _old_id else []
        _player_names = entry.data.get(CONF_PLAYER_NAMES)
        if _player_names is None:
            _old_name = entry.data.get(CONF_PLAYER_NAME, "")
            _player_names = [_old_name] if _old_name else []
        self.player_ids: list[int] = _player_ids
        self.player_names: list[str] = _player_names
        self.sport: str = entry.data.get(CONF_SPORT, "hockey")

        self._normal_interval = timedelta(minutes=entry.data[CONF_SCAN_INTERVAL])
        self._live_interval = timedelta(seconds=LIVE_SCAN_INTERVAL_SECONDS)
        self._was_live = False
        self._consecutive_failures = 0
        self._last_known_data: dict | None = None
        self._last_season_check: datetime | None = None
        self._entry = entry
        self._api = ShiftStatsAPI(async_get_clientsession(hass))

        super().__init__(
            hass,
            _LOGGER,
            name=f"{DOMAIN}_{self.season_id}_{self.team_id}",
            update_interval=self._normal_interval,
        )

    @property
    def sport_icon(self) -> str:
        return SPORT_ICONS.get(self.sport, "mdi:trophy-outline")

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

        # Fetch division teams and games concurrently — teams needed for name lookup
        division_team_results, division_game_results = await asyncio.gather(
            asyncio.gather(
                *[self._api.get_division_teams(did) for did in division_ids],
                return_exceptions=True,
            ),
            asyncio.gather(
                *[self._api.get_division_games(did) for did in division_ids],
                return_exceptions=True,
            ),
        )

        team_names: dict[int, str] = {}
        for result in division_team_results:
            if isinstance(result, Exception):
                continue
            for team in result:  # type: ignore[union-attr]
                tid = team.get("id")
                tname = team.get("name") or team.get("display_name") or ""
                if tid and tname:
                    team_names[tid] = tname

        all_league_raw: list[dict] = []
        for result in division_game_results:
            if isinstance(result, Exception):
                _LOGGER.debug("Failed to fetch division games: %s", result)
                continue
            all_league_raw.extend(result)  # type: ignore[arg-type]

        all_league_games = [
            _normalize_game(g, team_names) for g in all_league_raw
        ]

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
            players_raw,
        ) = await asyncio.gather(
            self._api.get_team_games(self.team_id, future=True, today=True),
            self._api.get_team_games(self.team_id, past=True),
            self._api.get_division_standings(self.division_id),
            self._api.get_team_players(self.team_id),
        )

        _sentinel = datetime.max.replace(tzinfo=dt_util.UTC)
        _sentinel_min = datetime.min.replace(tzinfo=dt_util.UTC)

        upcoming_games = sorted(
            [_normalize_game(g, team_names) for g in upcoming_raw],
            key=lambda g: g["start_time"] or _sentinel,
        )
        past_games = sorted(
            [_normalize_game(g, team_names) for g in past_raw],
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
        player_stats = self._parse_player_stats(players_raw)

        # Auto-detect season transition when no upcoming games remain
        if not upcoming_games and live_game is None:
            now = dt_util.utcnow()
            if (
                self._last_season_check is None
                or now - self._last_season_check > SEASON_CHECK_INTERVAL
            ):
                self._last_season_check = now
                switched = await self._try_switch_season()
                if switched:
                    return await self._fetch_all_data()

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
        # API returns teams array ordered by rank, each team has stats embedded
        teams = raw.get("teams") or []
        if not teams:
            return None
        for rank, team in enumerate(teams, start=1):
            if team.get("id") == self.team_id:
                s = (team.get("stats") or {}).get("Regular Season") or {}
                return {
                    "rank": rank,
                    "rank_display": ordinal(rank),
                    "wins": s.get("regulation_wins", 0) or 0,
                    "losses": s.get("regulation_losses", 0) or 0,
                    "overtime_losses": s.get("overtime_losses", 0) or 0,
                    "ties": s.get("ties", 0) or 0,
                    "points": s.get("points", 0) or 0,
                    "games_played": s.get("games_played", 0) or 0,
                    "team_name": team.get("name", self.team_name),
                }
        return None

    def _parse_player_stats(self, players_raw: list[dict]) -> dict[int, dict]:
        # Returns a dict keyed by player_id; stats embedded under stats["Regular Season"]
        result: dict[int, dict] = {}
        player_ids_set = set(self.player_ids)
        for player in players_raw:
            pid = player.get("id")
            if pid not in player_ids_set:
                continue
            first = player.get("first_name") or ""
            last = player.get("last_name") or ""
            full_name = f"{first} {last}".strip()
            s = (player.get("stats") or {}).get("Regular Season") or {}
            result[pid] = {
                "player_name": full_name,
                "goals": s.get("goals", 0) or 0,
                "assists": s.get("assists", 0) or 0,
                "points": s.get("points", 0) or 0,
                "penalty_minutes": s.get("penalty_minutes", 0) or 0,
                "games_played": s.get("games_played", 0) or 0,
            }
        # Fill zeroes for any tracked player not found in the roster response
        for pid, pname in zip(self.player_ids, self.player_names):
            if pid not in result:
                result[pid] = {
                    "player_name": pname,
                    "goals": 0,
                    "assists": 0,
                    "points": 0,
                    "penalty_minutes": 0,
                    "games_played": 0,
                }
        return result

    async def _try_switch_season(self) -> bool:
        """Find the season with the soonest upcoming game for this team and switch to it.

        Returns True if a different season was found and applied.
        """
        try:
            seasons_raw = await self._api._request(f"/league/{self.league_id}/seasons")
        except Exception as err:
            _LOGGER.debug("Season check failed: %s", err)
            return False

        if not isinstance(seasons_raw, list):
            return False

        now = dt_util.utcnow()
        best: tuple[datetime, str, int, int] | None = None
        # (soonest_game_dt, season_id, team_id, division_id)

        for season in seasons_raw:
            sid = str(season.get("id", ""))
            if not sid or sid == str(self.season_id):
                continue
            try:
                divisions = await self._api.get_season_divisions(sid)
            except Exception:
                continue

            for div in divisions:
                did = div.get("id")
                if not did:
                    continue
                try:
                    teams = await self._api.get_division_teams(did)
                except Exception:
                    continue

                for team in teams:
                    if not _names_match(team.get("name", ""), self.team_name):
                        continue

                    tid = team.get("id")
                    try:
                        upcoming = await self._api.get_team_games(
                            tid, future=True, today=True
                        )
                    except Exception:
                        continue

                    for game in upcoming:
                        gt = _parse_game_time(game)
                        if gt and gt > now:
                            if best is None or gt < best[0]:
                                best = (gt, sid, tid, did)
                        break  # found the team in this division, move to next season

        if best is None:
            return False

        _, new_season, new_team, new_div = best
        _LOGGER.info(
            "Auto-switching %s from season %s to %s",
            self.team_name,
            self.season_id,
            new_season,
        )

        # Re-match all tracked players by name in the new season
        new_player_ids: list[int] = []
        new_player_names: list[str] = []
        try:
            players = await self._api.get_team_players(new_team)
            for old_id, old_name in zip(self.player_ids, self.player_names):
                matched_id = old_id
                matched_name = old_name
                for p in players:
                    fn = p.get("first_name") or ""
                    ln = p.get("last_name") or ""
                    full = f"{fn} {ln}".strip()
                    if _names_match(full, old_name):
                        matched_id = p.get("id", old_id)
                        matched_name = full
                        break
                new_player_ids.append(matched_id)
                new_player_names.append(matched_name)
        except Exception:
            new_player_ids = list(self.player_ids)
            new_player_names = list(self.player_names)

        self.season_id = new_season
        self.team_id = new_team
        self.division_id = new_div
        self.player_ids = new_player_ids
        self.player_names = new_player_names

        self.hass.config_entries.async_update_entry(
            self._entry,
            data={
                **self._entry.data,
                CONF_SEASON_ID: new_season,
                CONF_TEAM_ID: new_team,
                CONF_DIVISION_ID: new_div,
                CONF_PLAYER_IDS: new_player_ids,
                CONF_PLAYER_NAMES: new_player_names,
            },
        )
        return True
