# ShiftStats for Home Assistant

[![HACS Badge](https://img.shields.io/badge/HACS-Custom-orange.svg)](https://github.com/hacs/integration)
[![HA Version](https://img.shields.io/badge/Home%20Assistant-2023.1%2B-blue.svg)](https://www.home-assistant.io/)

A Home Assistant custom integration that pulls live and historical data from the **DigitalShift** sports platform — the backend powering **LacrosseShift**, **HockeyShift**, **SoccerShift**, **BasketballShift**, **FootballShift**, and **BaseballShift**.

Track your team's schedule, standings, player stats, and live game scores directly in Home Assistant. Polling automatically accelerates to once per minute whenever any league game is in progress, then reverts to your configured interval when games conclude. The active season is detected automatically — the integration will switch to playoffs or the next season without any manual reconfiguration.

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
- Automatically detects and switches to the active season (regular season → playoffs → new season)

---

## Installation

### Via HACS (Recommended)

1. Open HACS in Home Assistant.
2. Go to **Integrations** → click the three-dot menu → **Custom repositories**.
3. Add `https://github.com/silasboon/shiftstats` as an **Integration**.
4. Search for **ShiftStats** and install it.
5. Restart Home Assistant.

### Manual Installation

1. Download or clone this repository.
2. Copy the `custom_components/shiftstats/` folder into your Home Assistant `custom_components/` directory.
3. Restart Home Assistant.

---

## Finding Your League ID

The League ID is in the URL of your league's stats page. Navigate to the schedule or standings page on your league's DigitalShift-powered stats site. The URL will look like:

```
https://yourleague.example/stats#/1234/schedule
```

The number immediately after `#/` is your League ID (`1234` in this example). The season is detected automatically — you do not need to find or enter a season ID.

---

## Configuration

1. Go to **Settings → Devices & Services → Add Integration**.
2. Search for **ShiftStats**.
3. The setup runs in three steps:

**Step 1 — Connect**

| Field | Description |
|-------|-------------|
| **League ID** | Numeric ID from the stats URL |
| **Update Interval** | How often to refresh data in minutes (default: 30, range: 5–120) |

The integration will automatically find the season with the soonest upcoming games.

**Step 2 — Select Team**

A dropdown is populated from the API. Pick your team.

**Step 3 — Select Player**

A dropdown is populated from the team roster. Pick the player to track individual statistics for.

### Changing Season or Update Interval

Click **Configure** on the ShiftStats card in **Settings → Devices & Services**. You can manually override the season ID (e.g. to force playoffs) or adjust the update interval. The team and player are found automatically by name in the new season.

Season changes also happen **automatically** — when the current season runs out of upcoming games, the integration checks all league seasons every 12 hours and silently switches to whichever one has the soonest upcoming game for your team.

---

## Entities Created

All entities are grouped under a single device named after your team.

### Sensors

| Entity | State | Description |
|--------|-------|-------------|
| `sensor.{team}_season` | Season ID | The currently active season ID. Updates automatically when the season changes. Attributes: `league_id`, `season_id` |
| `sensor.{team}_next_game` | ISO datetime | Date and time of the next scheduled game. Attributes: `opponent`, `location`, `home_or_away`, `game_id` |
| `sensor.{team}_next_game_countdown` | Hours (float) | Hours remaining until the next game starts |
| `sensor.{team}_last_result` | e.g. `W 10-8` | Result of the most recently completed game. Attributes: `opponent`, `date`, `home_or_away`, `game_id` |
| `sensor.{team}_standing` | e.g. `3rd` | Current division standing. Attributes: `wins`, `losses`, `overtime_losses`, `points`, `games_played` |
| `sensor.{team}_player_stats` | Player name | Tracked player's name as state. Attributes: `goals`, `assists`, `points`, `penalty_minutes`, `games_played` |
| `sensor.{team}_upcoming_schedule` | Count (int) | Number of upcoming games. Attributes: `games` — list of next 5 games with `date`, `opponent`, `location`, `home_or_away`, `game_id` |
| `sensor.{team}_recent_league_results` | Count (int) | Number of completed games across the whole league in the last 7 days. Attributes: `games` — list with `home_team`, `away_team`, `home_score`, `away_score`, `date`, `game_id` |
| `sensor.{team}_league_live_games` | Count (int) | Number of games currently in progress across the entire league. State is `0` when nothing is live. Attributes: `games` — list with `home_team`, `away_team`, `home_score`, `away_score`, `period`, `time_remaining`, `game_id` |
| `sensor.{team}_live_score` | e.g. `Home Team 7 - Away Team 5` | Live score of your team's current game, or `No game in progress`. Attributes: `period`, `time_remaining`, `home_team`, `away_team`, `home_score`, `away_score`, `game_id` |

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

## Automatic Season Detection

The integration tracks seasons automatically — you never need to update configuration between regular season, playoffs, and the following year.

**How it works:**
- At setup, the integration queries all seasons for the league and picks the one with the soonest upcoming game
- During normal operation, when the current season has no more upcoming games the integration checks all league seasons every 12 hours
- When a new season is found with upcoming games for your team, it switches silently and persists the new season to the config entry
- The `sensor.{team}_season` entity reflects which season is currently active

**Manual override:**
If the auto-detection picks the wrong season (e.g. you want to follow the playoff bracket instead of a concurrent league season), go to **Settings → Devices & Services → ShiftStats → Configure** and enter the season ID manually.

---

## Dual Polling System

The integration uses a single coordinator that dynamically adjusts its polling interval:

- **Normal mode**: polls every `scan_interval` minutes (default 30)
- **Live mode**: polls every **60 seconds** automatically when any game in the league is detected as "In Progress"
- On startup, checks immediately for live games and sets the correct interval
- When all live games finish, does one final fast update then reverts to normal polling

Multiple simultaneous live games are fully supported — the league-wide sensors show all live games at once, and the team-specific sensors track only your configured team's game.

---

## Example Automations

Replace `{team}` with your actual team's slug (lowercase, underscores for spaces).

### Announce when your team's game starts

```yaml
automation:
  - alias: "Announce game start"
    trigger:
      - platform: state
        entity_id: binary_sensor.{team}_game_live
        to: "on"
    action:
      - service: notify.mobile_app
        data:
          title: "Game time!"
          message: "{{ states('sensor.{team}_live_score') }}"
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
        entity_id: binary_sensor.{team}_game_live
        state: "on"
    action:
      - service: notify.mobile_app
        data:
          title: "Live score update"
          message: >
            {{ states('sensor.{team}_live_score') }}
            — Period: {{ state_attr('sensor.{team}_live_score', 'period') }}
```

### Notify when any league game goes live

```yaml
automation:
  - alias: "League game started"
    trigger:
      - platform: state
        entity_id: binary_sensor.{team}_league_any_game_live
        to: "on"
    action:
      - service: notify.notify
        data:
          message: >
            {{ states('sensor.{team}_league_live_games') }} game(s) in progress right now.
```

### Morning reminder when a game is today

```yaml
automation:
  - alias: "Morning game reminder"
    trigger:
      - platform: time
        at: "08:00:00"
    condition:
      - condition: template
        value_template: "{{ states('sensor.{team}_next_game_countdown') | float(999) < 24 }}"
    action:
      - service: notify.mobile_app
        data:
          title: "Game today!"
          message: >
            {% set home_away = state_attr('sensor.{team}_next_game', 'home_or_away') %}
            {% set opp = state_attr('sensor.{team}_next_game', 'opponent') %}
            {{ 'Home' if home_away == 'home' else 'Away' }} game vs {{ opp }}
            in {{ states('sensor.{team}_next_game_countdown') }} hours.
```

### Trigger when season changes (e.g. playoffs start)

```yaml
automation:
  - alias: "New season detected"
    trigger:
      - platform: state
        entity_id: sensor.{team}_season
    action:
      - service: notify.mobile_app
        data:
          title: "New season!"
          message: "ShiftStats switched to season {{ states('sensor.{team}_season') }}"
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

---

## Troubleshooting

- **Setup fails to find teams**: Check that the League ID is correct. The number comes from immediately after `#/` in the stats page URL.
- **Wrong season selected**: Use **Configure** on the integration card to manually set the season ID.
- **Entities unavailable on startup**: The API was unreachable when HA loaded. The integration retries automatically at the next interval.
- **Stale data during a live game**: Confirm the league has at least one "In Progress" game on the stats site. If the API doesn't mark it as in progress, fast polling won't activate.
- **Player stats show zero**: The player may not have played any games yet this season, or their name may have changed between seasons. Check **Settings → Devices & Services → ShiftStats → Configure** and re-select the player.
