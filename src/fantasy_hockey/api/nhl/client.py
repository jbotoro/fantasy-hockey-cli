"""NHL Stats API client."""

import time
from datetime import date, datetime, timedelta
from typing import Any, Dict, List, Optional

import requests

from fantasy_hockey.api.nhl.models import GameByDate, PlayerSeasonStats
from fantasy_hockey.config.constants import RATE_LIMITS
from fantasy_hockey.config.settings import settings
from fantasy_hockey.utils.exceptions import NHLAPIError
from fantasy_hockey.utils.logger import get_logger

logger = get_logger(__name__)


class NHLAPIClient:
    """Client for interacting with NHL Stats API (v1)."""

    def __init__(self):
        """Initialize NHL API client."""
        self.base_url = settings.nhl_api_base_url
        self.last_request_time = 0
        self.rate_limit = RATE_LIMITS["nhl"]

    def _rate_limit(self) -> None:
        """Enforce rate limiting between requests."""
        current_time = time.time()
        time_since_last_request = current_time - self.last_request_time
        min_interval = 1.0 / self.rate_limit

        if time_since_last_request < min_interval:
            sleep_time = min_interval - time_since_last_request
            logger.debug(f"Rate limiting: sleeping for {sleep_time:.2f}s")
            time.sleep(sleep_time)

        self.last_request_time = time.time()

    def _make_request(self, endpoint: str, params: Optional[Dict] = None) -> Dict:
        """
        Make a request to NHL API.

        Args:
            endpoint: API endpoint path
            params: Optional query parameters

        Returns:
            JSON response as dictionary

        Raises:
            NHLAPIError: If request fails
        """
        self._rate_limit()

        url = f"{self.base_url}{endpoint}"

        try:
            logger.debug(f"GET {url}")
            response = requests.get(url, params=params, timeout=30)

            if response.status_code == 429:
                raise NHLAPIError("NHL API rate limit exceeded", status_code=429)
            elif response.status_code != 200:
                raise NHLAPIError(
                    f"NHL API request failed: {response.status_code}",
                    status_code=response.status_code,
                    response_data={"text": response.text},
                )

            return response.json()

        except requests.RequestException as e:
            logger.error(f"Request failed: {e}")
            raise NHLAPIError(f"Request to NHL API failed: {e}")

    def get_player_stats(self, player_id: int, season: str = None) -> Dict[str, Any]:
        """
        Get player statistics.

        Args:
            player_id: NHL player ID
            season: Season (e.g., "20242025"), current season if not specified

        Returns:
            Player stats dictionary
        """
        try:
            endpoint = f"/player/{player_id}/landing"
            data = self._make_request(endpoint)

            logger.debug(f"Retrieved stats for player {player_id}")
            return data

        except Exception as e:
            logger.error(f"Failed to get player stats for {player_id}: {e}")
            raise

    def get_player_game_log(
        self, player_id: int, season: str, game_type: int = 2
    ) -> List[Dict[str, Any]]:
        """
        Get player game log for a season.

        Args:
            player_id: NHL player ID
            season: Season (e.g., "20242025")
            game_type: Game type (2 = regular season, 3 = playoffs)

        Returns:
            List of game log entries
        """
        try:
            endpoint = f"/player/{player_id}/game-log/{season}/{game_type}"
            data = self._make_request(endpoint)

            game_log = data.get("gameLog", [])
            logger.debug(f"Retrieved {len(game_log)} games for player {player_id}")
            return game_log

        except Exception as e:
            logger.error(f"Failed to get game log for player {player_id}: {e}")
            raise

    def get_schedule(
        self, team_abbrev: str = None, start_date: date = None, end_date: date = None
    ) -> List[GameByDate]:
        """
        Get NHL game schedule.

        Args:
            team_abbrev: Team abbreviation (e.g., "TOR", "BOS"), all teams if None
            start_date: Start date for schedule
            end_date: End date for schedule

        Returns:
            List of GameByDate objects
        """
        try:
            # Default to today if no dates specified
            if not start_date:
                start_date = date.today()
            if not end_date:
                end_date = start_date + timedelta(days=7)

            games = []
            seen_game_ids = set()  # Avoid duplicates

            # NHL API returns ~7 days per call, so we need to iterate through weeks
            # for longer date ranges
            current_date = start_date
            while current_date <= end_date:
                date_str = current_date.strftime("%Y-%m-%d")
                endpoint = f"/schedule/{date_str}"

                data = self._make_request(endpoint)
                game_week = data.get("gameWeek", [])

                if not game_week:
                    # No more data, move forward
                    current_date += timedelta(days=7)
                    continue

                last_day_in_week = None
                for day in game_week:
                    day_date = day.get("date")
                    last_day_in_week = day_date

                    for game in day.get("games", []):
                        game_id = game.get("id")
                        if game_id in seen_game_ids:
                            continue
                        seen_game_ids.add(game_id)

                        # Filter by team if specified
                        if team_abbrev:
                            home_abbrev = game.get("homeTeam", {}).get("abbrev")
                            away_abbrev = game.get("awayTeam", {}).get("abbrev")
                            if team_abbrev not in [home_abbrev, away_abbrev]:
                                continue

                        # Only include games within date range
                        game_date = datetime.strptime(day_date, "%Y-%m-%d").date()
                        if start_date <= game_date <= end_date:
                            try:
                                # Add gameDate to the game dict (NHL API doesn't include it)
                                game_with_date = {**game, "gameDate": day_date}
                                games.append(GameByDate(**game_with_date))
                            except Exception as e:
                                logger.warning(f"Failed to parse game: {e}")
                                continue

                # Move to next week (day after last day in current week)
                if last_day_in_week:
                    current_date = datetime.strptime(last_day_in_week, "%Y-%m-%d").date() + timedelta(days=1)
                else:
                    current_date += timedelta(days=7)

            logger.info(f"Retrieved {len(games)} scheduled games")
            return games

        except Exception as e:
            logger.error(f"Failed to get schedule: {e}")
            raise

    def get_team_schedule(
        self, team_abbrev: str, season: str = None
    ) -> List[Dict[str, Any]]:
        """
        Get team's full season schedule.

        Args:
            team_abbrev: Team abbreviation (e.g., "TOR")
            season: Season (e.g., "20242025"), current season if not specified

        Returns:
            List of games
        """
        try:
            # Get current season if not specified
            if not season:
                current_year = datetime.now().year
                current_month = datetime.now().month
                if current_month >= 9:  # NHL season starts in September
                    season = f"{current_year}{current_year + 1}"
                else:
                    season = f"{current_year - 1}{current_year}"

            endpoint = f"/club-schedule-season/{team_abbrev}/{season}"
            data = self._make_request(endpoint)

            games = data.get("games", [])
            logger.info(f"Retrieved {len(games)} games for {team_abbrev}")
            return games

        except Exception as e:
            logger.error(f"Failed to get team schedule for {team_abbrev}: {e}")
            raise

    def get_standings(self, date_str: str = None) -> Dict[str, Any]:
        """
        Get NHL standings.

        Args:
            date_str: Date in YYYY-MM-DD format, today if not specified

        Returns:
            Standings data
        """
        try:
            if not date_str:
                date_str = date.today().strftime("%Y-%m-%d")

            endpoint = f"/standings/{date_str}"
            data = self._make_request(endpoint)

            logger.info(f"Retrieved standings for {date_str}")
            return data

        except Exception as e:
            logger.error(f"Failed to get standings: {e}")
            raise

    def search_player(self, query: str) -> List[Dict[str, Any]]:
        """
        Search for players by name.

        Args:
            query: Search query (player name)

        Returns:
            List of matching players
        """
        try:
            # NHL moved search to a different domain (search.d3.nhle.com)
            search_url = "https://search.d3.nhle.com/api/v1/search/player"
            params = {"culture": "en-us", "limit": 20, "q": query}

            self._rate_limit()
            response = requests.get(search_url, params=params, timeout=30)

            if response.status_code != 200:
                raise NHLAPIError(
                    f"NHL search failed: {response.status_code}",
                    status_code=response.status_code,
                )

            # Response is a direct list, not wrapped in "players" key
            players = response.json()
            logger.debug(f"Found {len(players)} players matching '{query}'")
            return players

        except requests.RequestException as e:
            logger.debug(f"Player search failed for '{query}': {e}")
            raise NHLAPIError(f"Player search failed: {e}")

    def get_current_season(self) -> str:
        """
        Get current NHL season string.

        Returns:
            Season string (e.g., "20242025")
        """
        current_year = datetime.now().year
        current_month = datetime.now().month

        if current_month >= 9:  # NHL season starts in September
            return f"{current_year}{current_year + 1}"
        else:
            return f"{current_year - 1}{current_year}"
