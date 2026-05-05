from __future__ import annotations

from homeassistant.components.binary_sensor import (
    BinarySensorDeviceClass,
    BinarySensorEntity,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.device_registry import DeviceEntryType, DeviceInfo
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN, STATUS_IN_PROGRESS
from .coordinator import ShiftStatsCoordinator


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    coordinator: ShiftStatsCoordinator = hass.data[DOMAIN][entry.entry_id]
    async_add_entities(
        [
            ShiftStatsGameLiveSensor(coordinator, entry),
            ShiftStatsLeagueAnyGameLiveSensor(coordinator, entry),
        ]
    )


class ShiftStatsBinarySensorBase(
    CoordinatorEntity[ShiftStatsCoordinator], BinarySensorEntity
):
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


class ShiftStatsGameLiveSensor(ShiftStatsBinarySensorBase):
    _attr_device_class = BinarySensorDeviceClass.RUNNING
    _attr_name = "Game Live"
    _attr_icon = "mdi:hockey-puck"

    def __init__(
        self, coordinator: ShiftStatsCoordinator, entry: ConfigEntry
    ) -> None:
        super().__init__(coordinator, entry)
        self._attr_unique_id = (
            f"{DOMAIN}_{coordinator.season_id}_{coordinator.team_id}_game_live"
        )

    @property
    def is_on(self) -> bool:
        live_game = self._data().get("live_game")
        return live_game is not None and live_game.get("status") == STATUS_IN_PROGRESS


class ShiftStatsLeagueAnyGameLiveSensor(ShiftStatsBinarySensorBase):
    _attr_device_class = BinarySensorDeviceClass.RUNNING
    _attr_name = "League Any Game Live"
    _attr_icon = "mdi:broadcast"

    def __init__(
        self, coordinator: ShiftStatsCoordinator, entry: ConfigEntry
    ) -> None:
        super().__init__(coordinator, entry)
        self._attr_unique_id = (
            f"{DOMAIN}_{coordinator.season_id}_{coordinator.team_id}_league_any_game_live"
        )

    @property
    def is_on(self) -> bool:
        return len(self._data().get("live_league_games", [])) > 0
