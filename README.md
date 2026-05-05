# ShiftStats for Home Assistant

[![HACS Badge](https://img.shields.io/badge/HACS-Custom-orange.svg)](https://github.com/hacs/integration)
[![HA Version](https://img.shields.io/badge/Home%20Assistant-2023.1%2B-blue.svg)](https://www.home-assistant.io/)

A Home Assistant custom integration that pulls live and historical data from the **DigitalShift** sports platform — the backend powering **LacrosseShift**, **HockeyShift**, **SoccerShift**, **BasketballShift**, **FootballShift**, and **BaseballShift**.

Track your team's schedule, standings, player stats, and live game scores directly in Home Assistant. Polling automatically accelerates to once per minute whenever any league game is in progress, then reverts to your configured interval when games conclude.

---

## What It Does

- Shows your team's next game date/time and countdown
- Displays the most recent result (e.g. "W 10-8")
- Reports current division standings (e.g. "3rd")
- Tracks individual player season statistics
- Lists the upcoming schedule as a calendar and sensor
- Aggregates recent league-wide results and live games
- Exposes binary sensors for game-live state to trigger automations
- Adds a native Home Assistant calendar entity for the team schedule

---

## Installation

### Via HACS (Recommended)

1. Open HACS in Home Assistant.
2. Go to **Integrations** → click the three-dot menu → **Custom repositories**.
3. Add `https://github.com/DigitalShiftHA/shiftstats` as an **Integration**.
4. Search for **ShiftStats** and install it.
5. Restart Home Assistant.

### Manual Installation

1. Download or clone this repository.
2. Copy the `custom_components/shiftstats/` folder into your Home Assistant `custom_components/` directory.
3. Restart Home Assistant.

---

## Finding Your League ID and Season ID

The League ID and Season ID are embedded in the URL of your league's stats page.

For example, the URL:

```
https://vancouverislandlacrosseleague.ca/stats#/2096/schedule?season_id=10359
```

breaks down as:

| Value | Example |
|-------|---------|
| **League ID** | `2096` (the number after `#/`) |
| **Season ID** | `10359` (the value of `season_id=`) |

Navigate to the schedule or standings page of your league on its DigitalShift-powered stats site and extract both values from the URL before configuring the integration.

---

## Configuration

1. Go to **Settings → Devices & Services → Add Integration**.
2. Search for **ShiftStats**.
3. Fill in the configuration form:

| Field | Description |
|-------|-------------|
| **League ID** | Numeric ID from the stats URL (e.g. `2096`) |
| **Season ID** | Season ID from the stats URL (e.g. `10359`) |
| **Team Name** | Your team's name as it appears on the stats site |
| **Player Name** | Player name to track individual statistics for |
| **Sport** | Select your sport (lacrosse, hockey, soccer, basketball, baseball, football) |
| **Update Interval** | How often to refresh data in minutes (default: 30, range: 5–120) |

The integration will search for your team within the season's divisions and look up the player on the team roster. If either is not found, a descriptive error is shown so you can correct the name.

---

## Entities Created

All entities are grouped under a single device named after your team.

### Sensors

| Entity | State | Description |
|--------|-------|-------------|
| `sensor.{team}_next_game` | ISO datetime | Date and time of the next scheduled game. Attributes: `opponent`, `location`, `home_or_away`, `game_id` |
| `sensor.{team}_next_game_countdown` | Hours (float) | Hours remaining until the next game starts |
| `sensor.{team}_last_result` | e.g. `W 10-8` | Result of the most recently completed game. Attributes: `opponent`, `date`, `home_or_away`, `game_id` |
| `sensor.{team}_standing` | e.g. `3rd` | Current division standing. Attributes: `wins`, `losses`, `overtime_losses`, `points`, `games_played` |
| `sensor.{team}_player_stats` | Player name | Tracked player's name as state. Attributes: `goals`, `assists`, `points`, `penalty_minutes`, `games_played` |
| `sensor.{team}_upcoming_schedule` | Count (int) | Number of upcoming games. Attributes: `games` — list of next 5 games with `date`, `opponent`, `location`, `home_or_away`, `game_id` |
| `sensor.{team}_recent_league_results` | Count (int) | Number of completed games in the last 7 days across the whole league. Attributes: `games` — list with `home_team`, `away_team`, `home_score`, `away_score`, `date`, `game_id` |
| `sensor.{team}_league_live_games` | Count (int) | Number of games currently in progress across the entire league. Attributes: `games` — list with `home_team`, `away_team`, `home_score`, `away_score`, `period`, `time_remaining`, `game_id`. State is `0` and list is empty when nothing is live |
| `sensor.{team}_live_score` | e.g. `Sun Devils 7 - Jokers 5` | Live score of your team's current game, or `No game in progress`. Attributes: `period`, `time_remaining`, `home_team`, `away_team`, `home_score`, `away_score`, `game_id` |

### Binary Sensors

| Entity | State | Description |
|--------|-------|-------------|
| `binary_sensor.{team}_game_live` | `on` / `off` | `on` when your configured team's game is currently **In Progress** |
| `binary_sensor.{team}_league_any_game_live` | `on` / `off` | `on` when **any** game in the league is currently **In Progress** |

### Calendar

| Entity | Description |
|--------|-------------|
| `calendar.{team}_schedule` | Native HA calendar populated with all upcoming (and recent) team games. Title format: `vs Opponent` for home games, `@ Opponent` for away games. Integrates with the HA Calendar dashboard and can trigger time-based automations |

---

## Dual Polling System

The integration uses a single `DataUpdateCoordinator` that dynamically adjusts its polling interval:

- **Normal mode**: polls every `scan_interval` minutes (default 30). Used for schedules, standings, and player stats when no live games are detected.
- **Live mode**: polls every **60 seconds** automatically when any game in the league is detected as "In Progress".
- On startup, the coordinator immediately checks for live games and sets the correct interval.
- When all live games transition to "Final", the coordinator does one final fast update to capture end-of-game scores, then reverts to normal polling.

You do not need to configure this — it happens automatically.

---

## Example Automations

### Announce when your team's game starts

```yaml
automation:
  - alias: "Announce game start"
    trigger:
      - platform: state
        entity_id: binary_sensor.sun_devils_game_live
        to: "on"
    action:
      - service: notify.mobile_app
        data:
          title: "Game time!"
          message: >
            {{ states('sensor.sun_devils_live_score') }}
```

### Send live score updates every 10 minutes during a game

```yaml
automation:
  - alias: "Live score updates"
    trigger:
      - platform: time_pattern
        minutes: "/10"
    condition:
      - condition: state
        entity_id: binary_sensor.sun_devils_game_live
        state: "on"
    action:
      - service: notify.mobile_app
        data:
          title: "Live score update"
          message: >
            {{ states('sensor.sun_devils_live_score') }}
            — Period: {{ state_attr('sensor.sun_devils_live_score', 'period') }}
```

### Notify when any league game goes live (use for TV display, etc.)

```yaml
automation:
  - alias: "League game started"
    trigger:
      - platform: state
        entity_id: binary_sensor.sun_devils_league_any_game_live
        to: "on"
    action:
      - service: notify.tv
        data:
          message: >
            {{ states('sensor.sun_devils_league_live_games') }} game(s) in progress right now.
```

### Announce the next game each morning

```yaml
automation:
  - alias: "Morning game reminder"
    trigger:
      - platform: time
        at: "08:00:00"
    condition:
      - condition: template
        value_template: "{{ states('sensor.sun_devils_next_game_countdown') | float(999) < 24 }}"
    action:
      - service: notify.mobile_app
        data:
          title: "Game today!"
          message: >
            {% set attrs = state_attr('sensor.sun_devils_next_game', 'home_or_away') %}
            {% set opp = state_attr('sensor.sun_devils_next_game', 'opponent') %}
            {{ 'Home' if attrs == 'home' else 'Away' }} game vs {{ opp }}
            in {{ states('sensor.sun_devils_next_game_countdown') }} hours.
```

---

## Supported Platforms

This integration works with any league running on the DigitalShift platform:

- **LacrosseShift** — box and field lacrosse leagues
- **HockeyShift** — hockey leagues
- **SoccerShift** — soccer/football leagues
- **BasketballShift** — basketball leagues
- **FootballShift** — football leagues
- **BaseballShift** — baseball/softball leagues

If your league has a stats page powered by DigitalShift, this integration will work for it regardless of which sport-specific branded site is used.

---

## Troubleshooting

- **Team not found**: Check that the team name exactly matches what appears on the stats site. The search is case-insensitive and will also match if your input is a substring of the full name.
- **Player not found**: Same approach — match the name as shown on the roster page.
- **Entities unavailable on startup**: The API was unreachable when HA loaded. The integration will retry automatically at the configured interval.
- **Stale data during a live game**: Confirm the league has at least one "In Progress" game on the stats site. If the API doesn't expose it, the coordinator won't switch to fast polling.
