from __future__ import annotations

from datetime import datetime
from typing import Any

from homeassistant.components.sensor import SensorDeviceClass, SensorEntity, SensorStateClass
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.device_registry import DeviceEntryType, DeviceInfo
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity
from homeassistant.util import dt as dt_util

from .const import (
    ATTR_ASSISTS,
    ATTR_AWAY_SCORE,
    ATTR_AWAY_TEAM,
    ATTR_DATE,
    ATTR_GAME_ID,
    ATTR_GAMES,
    ATTR_GAMES_PLAYED,
    ATTR_GOALS,
    ATTR_HOME_OR_AWAY,
    ATTR_HOME_SCORE,
    ATTR_HOME_TEAM,
    ATTR_LOCATION,
    ATTR_LOSSES,
    ATTR_MAPS_URL,
    ATTR_OPPONENT,
    ATTR_OVERTIME_LOSSES,
    ATTR_PENALTY_MINUTES,
    ATTR_PERIOD,
    ATTR_POINTS,
    ATTR_TIME_REMAINING,
    ATTR_WINS,
    DOMAIN,
    STATUS_FINAL,
    STATUS_FORFEIT,
    STATUS_IN_PROGRESS,
    UPCOMING_GAMES_COUNT,
)
from .coordinator import ShiftStatsCoordinator


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    coordinator: ShiftStatsCoordinator = hass.data[DOMAIN][entry.entry_id]
    entities: list[SensorEntity] = [
        ShiftStatsSeasonSensor(coordinator, entry),
        ShiftStatsNextGameSensor(coordinator, entry),
        ShiftStatsNextGameCountdownSensor(coordinator, entry),
        ShiftStatsLastResultSensor(coordinator, entry),
        ShiftStatsStandingSensor(coordinator, entry),
        ShiftStatsUpcomingScheduleSensor(coordinator, entry),
        ShiftStatsRecentLeagueResultsSensor(coordinator, entry),
        ShiftStatsLeagueLiveGamesSensor(coordinator, entry),
        ShiftStatsLiveScoreSensor(coordinator, entry),
    ]
    for player_id in coordinator.player_ids:
        entities.append(ShiftStatsPlayerStatsSensor(coordinator, entry, player_id))
    async_add_entities(entities)


class ShiftStatsEntity(CoordinatorEntity[ShiftStatsCoordinator], SensorEntity):
    _attr_has_entity_name = True

    def __init__(
        self, coordinator: ShiftStatsCoordinator, entry: ConfigEntry
    ) -> None:
        super().__init__(coordinator)
        self._entry = entry

    @property
    def device_info(self) -> DeviceInfo:
        return DeviceInfo(
            identifiers={
                (DOMAIN, f"{self.coordinator.season_id}_{self.coordinator.team_id}")
            },
            name=self.coordinator.team_name,
            manufacturer="DigitalShift",
            model=f"{self.coordinator.sport.capitalize()}Shift",
            entry_type=DeviceEntryType.SERVICE,
        )

    @property
    def available(self) -> bool:
        return (
            self.coordinator.last_update_success
            and self.coordinator.data is not None
        )

    def _data(self) -> dict:
        return self.coordinator.data or {}


class ShiftStatsSeasonSensor(ShiftStatsEntity):
    _attr_name = "Season"
    _attr_icon = "mdi:calendar-star"

    def __init__(
        self, coordinator: ShiftStatsCoordinator, entry: ConfigEntry
    ) -> None:
        super().__init__(coordinator, entry)
        self._attr_unique_id = (
            f"{DOMAIN}_{coordinator.season_id}_{coordinator.team_id}_season"
        )

    @property
    def native_value(self) -> str:
        return self.coordinator.season_id

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        return {
            "league_id": self.coordinator.league_id,
            "season_id": self.coordinator.season_id,
        }


class ShiftStatsNextGameSensor(ShiftStatsEntity):
    _attr_device_class = SensorDeviceClass.TIMESTAMP
    _attr_name = "Next Game"

    def __init__(
        self, coordinator: ShiftStatsCoordinator, entry: ConfigEntry
    ) -> None:
        super().__init__(coordinator, entry)
        self._attr_unique_id = (
            f"{DOMAIN}_{coordinator.season_id}_{coordinator.team_id}_next_game"
        )
        self._attr_icon = coordinator.sport_icon

    def _next_scheduled_game(self) -> dict | None:
        for game in self._data().get("upcoming_games", []):
            if game["status"] not in (STATUS_IN_PROGRESS, STATUS_FINAL, STATUS_FORFEIT):
                return game
        return None

    @property
    def native_value(self) -> datetime | None:
        game = self._next_scheduled_game()
        return game["start_time"] if game else None

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        game = self._next_scheduled_game()
        if not game:
            return {}
        is_home = game["home_team_id"] == self.coordinator.team_id
        opponent = game["away_team_name"] if is_home else game["home_team_name"]
        venue = game.get("venue", "")
        venue_city = game.get("venue_city", "")
        location = f"{venue}, {venue_city}".strip(", ") if venue or venue_city else ""
        attrs = {
            ATTR_OPPONENT: opponent,
            ATTR_LOCATION: location,
            ATTR_HOME_OR_AWAY: "home" if is_home else "away",
            ATTR_GAME_ID: game.get("id"),
        }
        if game.get("maps_url"):
            attrs[ATTR_MAPS_URL] = game["maps_url"]
        return attrs


class ShiftStatsNextGameCountdownSensor(ShiftStatsEntity):
    _attr_name = "Next Game Countdown"
    _attr_native_unit_of_measurement = "h"
    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_icon = "mdi:timer-outline"

    def __init__(
        self, coordinator: ShiftStatsCoordinator, entry: ConfigEntry
    ) -> None:
        super().__init__(coordinator, entry)
        self._attr_unique_id = (
            f"{DOMAIN}_{coordinator.season_id}_{coordinator.team_id}_next_game_countdown"
        )

    @property
    def native_value(self) -> float | None:
        for game in self._data().get("upcoming_games", []):
            if game["status"] not in (STATUS_IN_PROGRESS, STATUS_FINAL, STATUS_FORFEIT):
                if game["start_time"] is not None:
                    delta = game["start_time"] - dt_util.utcnow()
                    return round(max(0.0, delta.total_seconds() / 3600), 2)
        return None


class ShiftStatsLastResultSensor(ShiftStatsEntity):
    _attr_name = "Last Result"
    _attr_icon = "mdi:scoreboard-outline"

    def __init__(
        self, coordinator: ShiftStatsCoordinator, entry: ConfigEntry
    ) -> None:
        super().__init__(coordinator, entry)
        self._attr_unique_id = (
            f"{DOMAIN}_{coordinator.season_id}_{coordinator.team_id}_last_result"
        )

    def _last_finished_game(self) -> dict | None:
        for game in self._data().get("past_games", []):
            if game["status"] in (STATUS_FINAL, STATUS_FORFEIT):
                return game
        return None

    @property
    def native_value(self) -> str | None:
        game = self._last_finished_game()
        if not game:
            return None
        is_home = game["home_team_id"] == self.coordinator.team_id
        team_score = game["home_score"] if is_home else game["away_score"]
        opp_score = game["away_score"] if is_home else game["home_score"]
        if team_score is None or opp_score is None:
            return game["status"]
        try:
            ts = int(team_score)
            os_ = int(opp_score)
        except (ValueError, TypeError):
            return f"{team_score}-{opp_score}"
        if ts > os_:
            result = "W"
        elif ts < os_:
            result = "L"
        else:
            result = "T"
        return f"{result} {ts}-{os_}"

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        game = self._last_finished_game()
        if not game:
            return {}
        is_home = game["home_team_id"] == self.coordinator.team_id
        opponent = game["away_team_name"] if is_home else game["home_team_name"]
        date_str = (
            game["start_time"].date().isoformat() if game["start_time"] else None
        )
        return {
            ATTR_OPPONENT: opponent,
            ATTR_DATE: date_str,
            ATTR_GAME_ID: game.get("id"),
            ATTR_HOME_OR_AWAY: "home" if is_home else "away",
        }


class ShiftStatsStandingSensor(ShiftStatsEntity):
    _attr_name = "Standing"
    _attr_icon = "mdi:trophy-outline"

    def __init__(
        self, coordinator: ShiftStatsCoordinator, entry: ConfigEntry
    ) -> None:
        super().__init__(coordinator, entry)
        self._attr_unique_id = (
            f"{DOMAIN}_{coordinator.season_id}_{coordinator.team_id}_standing"
        )

    @property
    def native_value(self) -> str | None:
        standings = self._data().get("standings")
        if not standings:
            return None
        return standings.get("rank_display", "—")

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        standings = self._data().get("standings")
        if not standings:
            return {}
        return {
            ATTR_WINS: standings.get("wins", 0),
            ATTR_LOSSES: standings.get("losses", 0),
            ATTR_OVERTIME_LOSSES: standings.get("overtime_losses", 0),
            ATTR_POINTS: standings.get("points", 0),
            ATTR_GAMES_PLAYED: standings.get("games_played", 0),
        }


class ShiftStatsPlayerStatsSensor(ShiftStatsEntity):
    _attr_icon = "mdi:account-star-outline"

    def __init__(
        self, coordinator: ShiftStatsCoordinator, entry: ConfigEntry, player_id: int
    ) -> None:
        super().__init__(coordinator, entry)
        self._player_id = player_id
        try:
            idx = coordinator.player_ids.index(player_id)
            pname = coordinator.player_names[idx]
        except (ValueError, IndexError):
            pname = str(player_id)
        self._attr_name = f"Player Stats {pname}"
        self._attr_unique_id = (
            f"{DOMAIN}_{coordinator.season_id}_{coordinator.team_id}_player_stats_{player_id}"
        )
        self._attr_icon = coordinator.sport_icon

    def _player_stats(self) -> dict:
        return (self._data().get("player_stats") or {}).get(self._player_id, {})

    @property
    def native_value(self) -> str:
        stats = self._player_stats()
        return stats.get("player_name", str(self._player_id))

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        stats = self._player_stats()
        return {
            ATTR_GOALS: stats.get("goals", 0),
            ATTR_ASSISTS: stats.get("assists", 0),
            ATTR_POINTS: stats.get("points", 0),
            ATTR_PENALTY_MINUTES: stats.get("penalty_minutes", 0),
            ATTR_GAMES_PLAYED: stats.get("games_played", 0),
        }


class ShiftStatsUpcomingScheduleSensor(ShiftStatsEntity):
    _attr_name = "Upcoming Schedule"
    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_icon = "mdi:calendar-clock"

    def __init__(
        self, coordinator: ShiftStatsCoordinator, entry: ConfigEntry
    ) -> None:
        super().__init__(coordinator, entry)
        self._attr_unique_id = (
            f"{DOMAIN}_{coordinator.season_id}_{coordinator.team_id}_upcoming_schedule"
        )

    def _scheduled_games(self) -> list[dict]:
        return [
            g
            for g in self._data().get("upcoming_games", [])
            if g["status"] not in (STATUS_FINAL, STATUS_FORFEIT)
        ]

    @property
    def native_value(self) -> int:
        return len(self._scheduled_games())

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        games = self._scheduled_games()[:UPCOMING_GAMES_COUNT]
        result = []
        for game in games:
            is_home = game["home_team_id"] == self.coordinator.team_id
            opponent = game["away_team_name"] if is_home else game["home_team_name"]
            arena = game.get("arena", "")
            arena_loc = game.get("arena_location", "")
            location = f"{arena}, {arena_loc}".strip(", ") if arena or arena_loc else ""
            date_str = (
                game["start_time"].isoformat() if game["start_time"] else None
            )
            game_attrs: dict = {
                ATTR_DATE: date_str,
                ATTR_OPPONENT: opponent,
                ATTR_LOCATION: location,
                ATTR_HOME_OR_AWAY: "home" if is_home else "away",
                ATTR_GAME_ID: game.get("id"),
            }
            if game.get("maps_url"):
                game_attrs[ATTR_MAPS_URL] = game["maps_url"]
            result.append(game_attrs)
        return {ATTR_GAMES: result}


class ShiftStatsRecentLeagueResultsSensor(ShiftStatsEntity):
    _attr_name = "Recent League Results"
    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_icon = "mdi:scoreboard"

    def __init__(
        self, coordinator: ShiftStatsCoordinator, entry: ConfigEntry
    ) -> None:
        super().__init__(coordinator, entry)
        self._attr_unique_id = (
            f"{DOMAIN}_{coordinator.season_id}_{coordinator.team_id}_recent_league_results"
        )

    @property
    def native_value(self) -> int:
        return len(self._data().get("recent_league_results", []))

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        games = self._data().get("recent_league_results", [])
        result = []
        for game in games:
            date_str = (
                game["start_time"].date().isoformat() if game["start_time"] else None
            )
            result.append(
                {
                    ATTR_HOME_TEAM: game.get("home_team_name", ""),
                    ATTR_AWAY_TEAM: game.get("away_team_name", ""),
                    ATTR_HOME_SCORE: game.get("home_score"),
                    ATTR_AWAY_SCORE: game.get("away_score"),
                    ATTR_DATE: date_str,
                    ATTR_GAME_ID: game.get("id"),
                }
            )
        return {ATTR_GAMES: result}


class ShiftStatsLeagueLiveGamesSensor(ShiftStatsEntity):
    _attr_name = "League Live Games"
    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_icon = "mdi:broadcast"

    def __init__(
        self, coordinator: ShiftStatsCoordinator, entry: ConfigEntry
    ) -> None:
        super().__init__(coordinator, entry)
        self._attr_unique_id = (
            f"{DOMAIN}_{coordinator.season_id}_{coordinator.team_id}_league_live_games"
        )

    @property
    def native_value(self) -> int:
        return len(self._data().get("live_league_games", []))

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        games = self._data().get("live_league_games", [])
        result = []
        for game in games:
            result.append(
                {
                    ATTR_HOME_TEAM: game.get("home_team_name", ""),
                    ATTR_AWAY_TEAM: game.get("away_team_name", ""),
                    ATTR_HOME_SCORE: game.get("home_score"),
                    ATTR_AWAY_SCORE: game.get("away_score"),
                    ATTR_PERIOD: game.get("period"),
                    ATTR_TIME_REMAINING: game.get("time_remaining"),
                    ATTR_GAME_ID: game.get("id"),
                }
            )
        return {ATTR_GAMES: result}


class ShiftStatsLiveScoreSensor(ShiftStatsEntity):
    _attr_name = "Live Score"

    def __init__(
        self, coordinator: ShiftStatsCoordinator, entry: ConfigEntry
    ) -> None:
        super().__init__(coordinator, entry)
        self._attr_unique_id = (
            f"{DOMAIN}_{coordinator.season_id}_{coordinator.team_id}_live_score"
        )
        self._attr_icon = coordinator.sport_icon

    @property
    def native_value(self) -> str:
        game = self._data().get("live_game")
        if not game or game.get("status") != STATUS_IN_PROGRESS:
            return "No game in progress"
        home = game.get("home_team_name", "Home")
        away = game.get("away_team_name", "Away")
        hs = game.get("home_score", 0) or 0
        as_ = game.get("away_score", 0) or 0
        return f"{home} {hs} - {away} {as_}"

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        game = self._data().get("live_game")
        if not game:
            return {}
        return {
            ATTR_PERIOD: game.get("period"),
            ATTR_TIME_REMAINING: game.get("time_remaining"),
            ATTR_HOME_TEAM: game.get("home_team_name", ""),
            ATTR_AWAY_TEAM: game.get("away_team_name", ""),
            ATTR_HOME_SCORE: game.get("home_score"),
            ATTR_AWAY_SCORE: game.get("away_score"),
            ATTR_GAME_ID: game.get("id"),
        }
