from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any

from homeassistant.components.calendar import CalendarEntity, CalendarEvent
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.device_registry import DeviceEntryType, DeviceInfo
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity
from homeassistant.util import dt as dt_util

from .const import DOMAIN, STATUS_FINAL, STATUS_FORFEIT, STATUS_IN_PROGRESS
from .coordinator import ShiftStatsCoordinator

GAME_DURATION = timedelta(hours=2)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    coordinator: ShiftStatsCoordinator = hass.data[DOMAIN][entry.entry_id]
    async_add_entities([ShiftStatsCalendar(coordinator, entry)])


class ShiftStatsCalendar(CoordinatorEntity[ShiftStatsCoordinator], CalendarEntity):
    _attr_has_entity_name = True
    _attr_name = "Schedule"

    def __init__(
        self, coordinator: ShiftStatsCoordinator, entry: ConfigEntry
    ) -> None:
        super().__init__(coordinator)
        self._entry = entry
        self._attr_unique_id = (
            f"{DOMAIN}_{coordinator.season_id}_{coordinator.team_id}_schedule"
        )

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

    def _build_event(self, game: dict) -> CalendarEvent | None:
        start = game.get("start_time")
        if not isinstance(start, datetime):
            return None

        end = start + GAME_DURATION
        is_home = game.get("home_team_id") == self.coordinator.team_id
        opponent = (
            game.get("away_team_name", "Unknown")
            if is_home
            else game.get("home_team_name", "Unknown")
        )
        prefix = "vs" if is_home else "@"
        summary = f"{prefix} {opponent}"

        arena = game.get("arena", "")
        arena_loc = game.get("arena_location", "")
        location = f"{arena}, {arena_loc}".strip(", ") if arena or arena_loc else None

        home_name = game.get("home_team_name", "Home")
        away_name = game.get("away_team_name", "Away")
        description_parts = [f"{home_name} vs {away_name}"]
        if location:
            description_parts.append(f"Location: {location}")
        status = game.get("status", "")
        if status and status not in ("Scheduled",):
            description_parts.append(f"Status: {status}")
        hs = game.get("home_score")
        as_ = game.get("away_score")
        if hs is not None and as_ is not None:
            description_parts.append(f"Score: {home_name} {hs} - {away_name} {as_}")

        return CalendarEvent(
            summary=summary,
            start=start,
            end=end,
            location=location,
            description="\n".join(description_parts),
            uid=str(game.get("id", "")),
        )

    @property
    def event(self) -> CalendarEvent | None:
        data = self.coordinator.data or {}
        for game in data.get("upcoming_games", []):
            if game.get("status") not in (STATUS_FINAL, STATUS_FORFEIT):
                evt = self._build_event(game)
                if evt is not None:
                    return evt
        return None

    async def async_get_events(
        self,
        hass: HomeAssistant,
        start_date: datetime,
        end_date: datetime,
    ) -> list[CalendarEvent]:
        data = self.coordinator.data or {}
        all_games: list[dict] = []

        for game in data.get("upcoming_games", []):
            all_games.append(game)
        for game in data.get("past_games", []):
            all_games.append(game)

        if start_date.tzinfo is None:
            start_date = start_date.replace(tzinfo=dt_util.UTC)
        if end_date.tzinfo is None:
            end_date = end_date.replace(tzinfo=dt_util.UTC)

        events: list[CalendarEvent] = []
        seen: set[Any] = set()

        for game in all_games:
            gid = game.get("id")
            if gid in seen:
                continue
            seen.add(gid)

            start = game.get("start_time")
            if not isinstance(start, datetime):
                continue
            game_end = start + GAME_DURATION

            if game_end < start_date or start > end_date:
                continue

            evt = self._build_event(game)
            if evt is not None:
                events.append(evt)

        events.sort(key=lambda e: e.start)
        return events
