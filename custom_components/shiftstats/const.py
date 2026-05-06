from __future__ import annotations

DOMAIN = "shiftstats"

API_BASE_URL = "https://api.shiftstats.com"
DEFAULT_API_KEY = "YXBpLnNoaWZ0c3RhdHMuY29tLDE5YjhhZGIwNDVjZjAxMzJhM2E5N2VmZDQ1YTRj"
API_REQUESTED_WITH = "com.digitalshift.hockeyshift"

CONF_LEAGUE_ID = "league_id"
CONF_SEASON_ID = "season_id"
CONF_TEAM_NAME = "team_name"
CONF_TEAM_ID = "team_id"
CONF_DIVISION_ID = "division_id"
CONF_PLAYER_NAME = "player_name"
CONF_PLAYER_ID = "player_id"
CONF_PLAYER_IDS = "player_ids"
CONF_PLAYER_NAMES = "player_names"
CONF_SPORT = "sport"
CONF_SCAN_INTERVAL = "scan_interval"

DEFAULT_SCAN_INTERVAL = 30
LIVE_SCAN_INTERVAL_SECONDS = 60
MIN_SCAN_INTERVAL = 5
MAX_SCAN_INTERVAL = 120

SPORTS = [
    "hockey",
    "lacrosse",
    "soccer",
    "basketball",
    "baseball",
    "football",
    "rugby",
    "volleyball",
]

SPORT_ICONS: dict[str, str] = {
    "hockey": "mdi:hockey-sticks",
    "lacrosse": "mdi:hockey-sticks",
    "soccer": "mdi:soccer",
    "basketball": "mdi:basketball",
    "baseball": "mdi:baseball",
    "football": "mdi:football",
    "rugby": "mdi:rugby",
    "volleyball": "mdi:volleyball",
}

STATUS_IN_PROGRESS = "In Progress"
STATUS_FINAL = "Final"
STATUS_FORFEIT = "Forfeit"
STATUS_SCHEDULED = "Not Started"

RECENT_RESULTS_DAYS = 7
UPCOMING_GAMES_COUNT = 5

PLATFORMS = ["sensor", "binary_sensor", "calendar"]

ATTR_OPPONENT = "opponent"
ATTR_LOCATION = "location"
ATTR_HOME_OR_AWAY = "home_or_away"
ATTR_GAME_ID = "game_id"
ATTR_DATE = "date"
ATTR_WINS = "wins"
ATTR_LOSSES = "losses"
ATTR_OVERTIME_LOSSES = "overtime_losses"
ATTR_POINTS = "points"
ATTR_GAMES_PLAYED = "games_played"
ATTR_GOALS = "goals"
ATTR_ASSISTS = "assists"
ATTR_PENALTY_MINUTES = "penalty_minutes"
ATTR_GAMES = "games"
ATTR_HOME_TEAM = "home_team"
ATTR_AWAY_TEAM = "away_team"
ATTR_HOME_SCORE = "home_score"
ATTR_AWAY_SCORE = "away_score"
ATTR_PERIOD = "period"
ATTR_TIME_REMAINING = "time_remaining"
ATTR_MAPS_URL = "maps_url"
