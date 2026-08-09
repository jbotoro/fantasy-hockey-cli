"""Yahoo Fantasy API client."""

import hashlib
import time
from typing import Any, Callable, Dict, List, Optional
from xml.etree import ElementTree as ET

import requests

from fantasy_hockey.api.yahoo.auth import YahooOAuthManager
from fantasy_hockey.api.yahoo.endpoints import YahooEndpoints
from fantasy_hockey.config.constants import CACHE_TTL, RATE_LIMITS
from fantasy_hockey.services.cache_manager import cache_manager
from fantasy_hockey.utils.exceptions import AuthenticationError, RateLimitError, YahooAPIError
from fantasy_hockey.utils.logger import get_logger

logger = get_logger(__name__)


class YahooFantasyClient:
    """Client for interacting with Yahoo Fantasy Sports API."""

    def __init__(self):
        """Initialize Yahoo Fantasy client."""
        self.oauth_manager = YahooOAuthManager()
        self.endpoints = YahooEndpoints()
        self.last_request_time = 0
        self.rate_limit = RATE_LIMITS["yahoo"]
        self.cache = cache_manager

    def _get_headers(self) -> Dict[str, str]:
        """
        Get HTTP headers with OAuth token.

        Returns:
            Headers dictionary with authorization

        Raises:
            AuthenticationError: If not authenticated
        """
        token = self.oauth_manager.get_valid_token()
        if not token:
            raise AuthenticationError("Not authenticated. Please run 'fantasy-hockey auth login'")

        return {
            "Authorization": f"{token['token_type']} {token['access_token']}",
            "Accept": "application/xml",
        }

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

    def _make_request(self, url: str, params: Optional[Dict] = None) -> ET.Element:
        """
        Make an authenticated request to Yahoo Fantasy API.

        Args:
            url: API endpoint URL
            params: Optional query parameters

        Returns:
            Parsed XML response as ElementTree

        Raises:
            YahooAPIError: If request fails
            RateLimitError: If rate limit exceeded
        """
        self._rate_limit()

        try:
            headers = self._get_headers()
            logger.debug(f"GET {url}")

            response = requests.get(url, headers=headers, params=params, timeout=30)

            if response.status_code == 429:
                raise RateLimitError("Yahoo API rate limit exceeded")
            elif response.status_code == 401:
                raise AuthenticationError("Invalid or expired token")
            elif response.status_code != 200:
                raise YahooAPIError(
                    f"Yahoo API request failed: {response.status_code}",
                    status_code=response.status_code,
                    response_data={"text": response.text},
                )

            # Parse XML response
            root = ET.fromstring(response.content)
            return root

        except requests.RequestException as e:
            logger.error(f"Request failed: {e}")
            raise YahooAPIError(f"Request to Yahoo API failed: {e}")

    def _cached_request(
        self,
        cache_key: str,
        cache_type: str,
        request_func: Callable[[], Any],
    ) -> Any:
        """
        Make a cached API request.

        Args:
            cache_key: Unique key for caching this request
            cache_type: Type of cache (used for TTL lookup)
            request_func: Function that makes the actual API request

        Returns:
            Cached data or fresh data from API
        """
        # Check cache first
        cached_data = self.cache.get(cache_key, cache_type=cache_type)
        if cached_data is not None:
            logger.debug(f"Cache hit: {cache_key}")
            return cached_data

        # Cache miss - make API request
        logger.debug(f"Cache miss: {cache_key}")
        data = request_func()

        # Cache the result
        self.cache.set(cache_key, data, cache_type=cache_type)

        return data

    def get_user_leagues(self, season: Optional[str] = None) -> List[Dict[str, Any]]:
        """
        Get user's fantasy hockey leagues.

        Args:
            season: Season year (e.g., '2024'), current season if not specified

        Returns:
            List of league dictionaries
        """
        try:
            cache_key = f"user_leagues_{season or 'current'}"

            def fetch_leagues():
                url = self.endpoints.users_leagues()
                root = self._make_request(url)

                leagues = []
                # Parse XML to extract league data
                # Yahoo API returns nested XML, need to navigate namespaces
                for league in root.findall(".//{http://fantasysports.yahooapis.com/fantasy/v2/base.rng}league"):
                    league_data = self._parse_league(league)
                    if league_data:
                        leagues.append(league_data)

                logger.info(f"Found {len(leagues)} leagues")
                return leagues

            return self._cached_request(cache_key, "user_leagues", fetch_leagues)

        except Exception as e:
            logger.error(f"Failed to get user leagues: {e}")
            raise

    def get_league_settings(self, league_key: str) -> Dict[str, Any]:
        """
        Get league settings including scoring categories and roster positions.

        Args:
            league_key: Yahoo league key

        Returns:
            Dictionary with league settings
        """
        try:
            cache_key = f"league_settings_{league_key}"

            def fetch_settings():
                url = self.endpoints.league_settings(league_key)
                root = self._make_request(url)
                return self._parse_league_settings(root)

            return self._cached_request(cache_key, "league_settings", fetch_settings)

        except Exception as e:
            logger.error(f"Failed to get league settings for {league_key}: {e}")
            raise

    def get_team_metadata(self, team_key: str) -> Dict[str, Any]:
        """
        Get team metadata including roster adds used.

        Args:
            team_key: Yahoo team key

        Returns:
            Dictionary with team metadata
        """
        try:
            # Use "roster" cache type (5 minutes TTL)
            cache_key = f"team_metadata_{team_key}"

            def fetch_metadata():
                url = self.endpoints.team(team_key)
                root = self._make_request(url)
                return self._parse_team_metadata(root)

            return self._cached_request(cache_key, "roster", fetch_metadata)

        except Exception as e:
            logger.error(f"Failed to get team metadata for {team_key}: {e}")
            raise

    def get_week_schedule(self, league_key: str, week: int) -> Dict[str, Any]:
        """
        Get week schedule with start/end dates.

        Args:
            league_key: Yahoo league key
            week: Week number

        Returns:
            Dictionary with week_start and week_end dates
        """
        try:
            cache_key = f"week_schedule_{league_key}_week{week}"

            def fetch_schedule():
                url = self.endpoints.league_scoreboard(league_key, week)
                root = self._make_request(url)
                return self._parse_week_schedule(root)

            return self._cached_request(cache_key, "matchup", fetch_schedule)

        except Exception as e:
            logger.error(f"Failed to get week schedule for {league_key} week {week}: {e}")
            raise

    def get_team_roster(self, team_key: str, week: Optional[int] = None) -> Dict[str, Any]:
        """
        Get team roster for a specific week.

        Args:
            team_key: Yahoo team key
            week: Week number (current week if not specified)

        Returns:
            Dictionary with roster data
        """
        try:
            cache_key = f"roster_{team_key}_week{week or 'current'}"

            def fetch_roster():
                url = self.endpoints.team_roster(team_key, week)
                root = self._make_request(url)
                return self._parse_roster(root)

            return self._cached_request(cache_key, "roster", fetch_roster)

        except Exception as e:
            logger.error(f"Failed to get roster for {team_key}: {e}")
            raise

    def get_free_agents(
        self,
        league_key: str,
        position: Optional[str] = None,
        start: int = 0,
        count: int = 25,
    ) -> List[Dict[str, Any]]:
        """
        Get available free agents in the league.

        Args:
            league_key: Yahoo league key
            position: Position filter (C, LW, RW, D, G)
            start: Start index for pagination
            count: Number of players to return

        Returns:
            List of player dictionaries
        """
        try:
            cache_key = f"free_agents_{league_key}_pos{position or 'all'}_start{start}_count{count}"

            def fetch_free_agents():
                url = self.endpoints.free_agents(league_key, position, start=start, count=count)
                root = self._make_request(url)

                players = []
                for player_elem in root.findall(".//{http://fantasysports.yahooapis.com/fantasy/v2/base.rng}player"):
                    player_data = self._parse_player(player_elem)
                    if player_data:
                        players.append(player_data)

                logger.info(f"Retrieved {len(players)} free agents")
                return players

            return self._cached_request(cache_key, "free_agents", fetch_free_agents)

        except Exception as e:
            logger.error(f"Failed to get free agents: {e}")
            raise

    def get_all_free_agents(
        self,
        league_key: str,
        position: Optional[str] = None,
        max_players: int = 500,
    ) -> List[Dict[str, Any]]:
        """
        Get ALL available free agents using pagination.

        Args:
            league_key: Yahoo league key
            position: Position filter (C, LW, RW, D, G)
            max_players: Maximum players to fetch (safety limit)

        Returns:
            List of all free agent player dictionaries
        """
        all_players = []
        start = 0
        batch_size = 25  # Yahoo's limit per request

        while len(all_players) < max_players:
            batch = self.get_free_agents(
                league_key=league_key,
                position=position,
                start=start,
                count=batch_size,
            )

            if not batch:
                break  # No more players

            all_players.extend(batch)

            if len(batch) < batch_size:
                break  # Last page (got fewer than requested)

            start += batch_size

        logger.info(f"Retrieved total of {len(all_players)} free agents (all pages)")
        return all_players

    def get_waiver_players(self, league_key: str) -> set:
        """
        Get set of player keys currently on waivers.

        Players on waivers cannot be added immediately - they require a waiver claim.

        Args:
            league_key: Yahoo league key

        Returns:
            Set of player_key strings for players on waivers
        """
        try:
            cache_key = f"waiver_players_{league_key}"

            def fetch_waivers():
                # Use status=W to get waiver players
                url = f"{self.endpoints.BASE_URL}/league/{league_key}/players;status=W;start=0;count=50"
                root = self._make_request(url)

                waiver_keys = []
                ns = "{http://fantasysports.yahooapis.com/fantasy/v2/base.rng}"
                for player in root.findall(f".//{ns}player"):
                    player_key = self._get_text(player, f"{ns}player_key")
                    if player_key:
                        waiver_keys.append(player_key)

                logger.info(f"Found {len(waiver_keys)} players on waivers")
                return waiver_keys  # Return list for JSON serialization

            # Cache returns list, convert to set for use
            cached_result = self._cached_request(cache_key, "roster", fetch_waivers)
            return set(cached_result) if cached_result else set()

        except Exception as e:
            logger.warning(f"Failed to get waiver players: {e}")
            return set()

    def get_player_stats(
        self,
        player_key: str,
        week: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Get player statistics.

        Args:
            player_key: Yahoo player key
            week: Week number (season stats if not specified)

        Returns:
            Dictionary with player stats
        """
        try:
            url = self.endpoints.player_stats(player_key, week)
            root = self._make_request(url)
            return self._parse_player_stats(root)

        except Exception as e:
            logger.error(f"Failed to get player stats for {player_key}: {e}")
            raise

    def get_player_multi_week_stats(
        self,
        player_key: str,
        current_week: int,
        num_weeks: int = 3,
    ) -> Dict[int, Dict[str, Any]]:
        """
        Get player statistics for multiple recent weeks.

        Args:
            player_key: Yahoo player key
            current_week: Current week number
            num_weeks: Number of weeks to fetch (default: 3)

        Returns:
            Dictionary mapping week number to stats dict
        """
        weekly_stats = {}

        for i in range(num_weeks):
            week = current_week - i - 1  # Get previous weeks
            if week < 1:
                break

            try:
                cache_key = f"player_stats_{player_key}_week{week}"

                def fetch_stats(w=week):
                    url = self.endpoints.player_stats(player_key, w)
                    root = self._make_request(url)
                    return self._parse_player_stats(root)

                stats = self._cached_request(
                    cache_key, "player_weekly_stats", fetch_stats
                )
                weekly_stats[week] = stats

            except Exception as e:
                logger.debug(f"Failed to get week {week} stats for {player_key}: {e}")
                continue

        return weekly_stats

    def get_matchup(self, team_key: str, week: Optional[int] = None) -> Dict[str, Any]:
        """
        Get team matchup for a specific week.

        Args:
            team_key: Yahoo team key
            week: Week number (current week if not specified)

        Returns:
            Dictionary with matchup data
        """
        try:
            cache_key = f"matchup_{team_key}_week{week or 'current'}"

            def fetch_matchup():
                url = self.endpoints.team_matchup(team_key, week)
                root = self._make_request(url)
                return self._parse_matchup(root)

            return self._cached_request(cache_key, "matchup", fetch_matchup)

        except Exception as e:
            logger.error(f"Failed to get matchup for {team_key}: {e}")
            raise

    def get_league_teams(self, league_key: str) -> List[Dict[str, Any]]:
        """
        Get all teams in a league.

        Args:
            league_key: Yahoo league key

        Returns:
            List of team dictionaries with team_key, team_name, manager_name
        """
        try:
            cache_key = f"league_teams_{league_key}"

            def fetch_teams():
                url = self.endpoints.league_teams(league_key)
                root = self._make_request(url)

                teams = []
                ns = "{http://fantasysports.yahooapis.com/fantasy/v2/base.rng}"
                for team_elem in root.findall(f".//{ns}team"):
                    team_data = self._parse_team(team_elem)
                    if team_data:
                        teams.append(team_data)

                logger.info(f"Found {len(teams)} teams in league")
                return teams

            return self._cached_request(cache_key, "league_teams", fetch_teams)

        except Exception as e:
            logger.error(f"Failed to get teams for {league_key}: {e}")
            raise

    def get_league_transactions(
        self, league_key: str, types: Optional[List[str]] = None
    ) -> List[Dict[str, Any]]:
        """
        Get recent league transactions (adds, drops, trades).

        Args:
            league_key: Yahoo league key
            types: Transaction types to fetch (default: ['add', 'drop', 'trade'])

        Returns:
            List of transaction dictionaries with:
            - transaction_id: Unique ID
            - type: add/drop/trade
            - timestamp: Unix timestamp
            - team_key: Team that made the transaction
            - team_name: Name of team
            - players: List of players involved
        """
        if types is None:
            types = ['add', 'drop', 'trade']

        try:
            cache_key = f"transactions_{league_key}_{'_'.join(types)}"

            def fetch_transactions():
                url = self.endpoints.transactions(league_key, types)
                root = self._make_request(url)
                return self._parse_transactions(root)

            return self._cached_request(cache_key, "transactions", fetch_transactions)

        except Exception as e:
            logger.error(f"Failed to get transactions for {league_key}: {e}")
            return []

    # XML Parsing Helper Methods

    def _parse_league(self, league_elem: ET.Element) -> Dict[str, Any]:
        """Parse league XML element into dictionary."""
        ns = "{http://fantasysports.yahooapis.com/fantasy/v2/base.rng}"

        return {
            "league_key": self._get_text(league_elem, f"{ns}league_key"),
            "league_id": self._get_text(league_elem, f"{ns}league_id"),
            "name": self._get_text(league_elem, f"{ns}name"),
            "season": self._get_text(league_elem, f"{ns}season"),
            "num_teams": self._get_text(league_elem, f"{ns}num_teams", int),
            "current_week": self._get_text(league_elem, f"{ns}current_week", int),
            "scoring_type": self._get_text(league_elem, f"{ns}scoring_type"),
        }

    def _parse_league_settings(self, root: ET.Element) -> Dict[str, Any]:
        """Parse league settings from XML."""
        ns = "{http://fantasysports.yahooapis.com/fantasy/v2/base.rng}"
        settings_elem = root.find(f".//{ns}settings")

        if not settings_elem:
            return {}

        # Extract scoring categories (path: stat_categories/stats/stat)
        stat_categories = []
        stat_cats_elem = settings_elem.find(f"{ns}stat_categories")
        if stat_cats_elem is not None:
            stats_elem = stat_cats_elem.find(f"{ns}stats")
            if stats_elem is not None:
                for stat in stats_elem.findall(f"{ns}stat"):
                    is_display_only = (
                        self._get_text(stat, f"{ns}is_only_display_stat") == "1"
                    )
                    stat_categories.append({
                        "stat_id": self._get_text(stat, f"{ns}stat_id", int),
                        "name": self._get_text(stat, f"{ns}display_name"),
                        "enabled": self._get_text(stat, f"{ns}enabled", int) == 1,
                        "is_only_display_stat": is_display_only,
                    })

        # Extract roster positions
        roster_positions = []
        for position in settings_elem.findall(f".//{ns}roster_position"):
            roster_positions.append({
                "position": self._get_text(position, f"{ns}position"),
                "count": self._get_text(position, f"{ns}count", int),
            })

        # Extract transaction settings (Phase 3 enhancement)
        max_weekly_adds = self._get_text(settings_elem, f"{ns}max_weekly_adds", int)

        return {
            "stat_categories": stat_categories,
            "roster_positions": roster_positions,
            "max_weekly_adds": max_weekly_adds,
        }

    def _parse_roster(self, root: ET.Element) -> Dict[str, Any]:
        """Parse roster XML into dictionary."""
        ns = "{http://fantasysports.yahooapis.com/fantasy/v2/base.rng}"

        players = []
        for player_elem in root.findall(f".//{ns}player"):
            player_data = self._parse_player(player_elem)
            if player_data:
                players.append(player_data)

        return {"players": players}

    def _parse_team_metadata(self, root: ET.Element) -> Dict[str, Any]:
        """Parse team metadata including roster adds."""
        ns = "{http://fantasysports.yahooapis.com/fantasy/v2/base.rng}"
        team_elem = root.find(f".//{ns}team")

        if not team_elem:
            return {}

        # Parse roster_adds element
        roster_adds_elem = team_elem.find(f"{ns}roster_adds")
        roster_adds_data = {}

        if roster_adds_elem is not None:
            coverage_type = self._get_text(roster_adds_elem, f"{ns}coverage_type")
            coverage_value = self._get_text(roster_adds_elem, f"{ns}coverage_value", int)
            value = self._get_text(roster_adds_elem, f"{ns}value", int)

            roster_adds_data = {
                "coverage_type": coverage_type,
                "coverage_value": coverage_value,
                "value": value,
            }

        return {
            "team_key": self._get_text(team_elem, f"{ns}team_key"),
            "team_id": self._get_text(team_elem, f"{ns}team_id", int),
            "name": self._get_text(team_elem, f"{ns}name"),
            "roster_adds": roster_adds_data,
        }

    def _parse_week_schedule(self, root: ET.Element) -> Dict[str, Any]:
        """Parse week schedule from scoreboard XML."""
        ns = "{http://fantasysports.yahooapis.com/fantasy/v2/base.rng}"

        # Look for week_start and week_end in matchups
        matchup_elem = root.find(f".//{ns}matchup")

        if matchup_elem is None:
            return {}

        week = self._get_text(matchup_elem, f"{ns}week", int)
        week_start = self._get_text(matchup_elem, f"{ns}week_start")
        week_end = self._get_text(matchup_elem, f"{ns}week_end")

        return {
            "week": week,
            "week_start": week_start,
            "week_end": week_end,
        }

    def _parse_player(self, player_elem: ET.Element) -> Dict[str, Any]:
        """Parse player XML element into dictionary with stats."""
        ns = "{http://fantasysports.yahooapis.com/fantasy/v2/base.rng}"

        # Get eligible positions
        positions = []
        for pos in player_elem.findall(f".//{ns}eligible_positions/{ns}position"):
            positions.append(pos.text)

        # Parse stats if available
        stats = {}
        # Find player_stats directly within this player element (not globally)
        player_stats_elem = player_elem.find(f"{ns}player_stats")

        if player_stats_elem is not None:
            # Find stats element within player_stats
            stats_list_elem = player_stats_elem.find(f"{ns}stats")
            if stats_list_elem is not None:
                # Find all stat elements
                for stat in stats_list_elem.findall(f"{ns}stat"):
                    stat_id = self._get_text(stat, f"{ns}stat_id", int)
                    value = self._get_text(stat, f"{ns}value", float)
                    if stat_id is not None and value is not None:
                        stats[stat_id] = value

        # Get selected position (where player is currently slotted: IR, C, BN, etc.)
        selected_position = self._get_text(player_elem, f"{ns}selected_position/{ns}position")

        return {
            "player_key": self._get_text(player_elem, f"{ns}player_key"),
            "player_id": self._get_text(player_elem, f"{ns}player_id"),
            "name": self._get_text(player_elem, f"{ns}name/{ns}full"),
            "first_name": self._get_text(player_elem, f"{ns}name/{ns}first"),
            "last_name": self._get_text(player_elem, f"{ns}name/{ns}last"),
            "positions": positions,
            "team": self._get_text(player_elem, f"{ns}editorial_team_abbr"),
            "status": self._get_text(player_elem, f"{ns}status"),
            "selected_position": selected_position,  # IR Enhancement - Phase 1
            "stats": stats,  # NEW: Add stats to player data
        }

    def _parse_player_stats(self, root: ET.Element) -> Dict[str, Any]:
        """Parse player stats XML into dictionary."""
        ns = "{http://fantasysports.yahooapis.com/fantasy/v2/base.rng}"

        stats = {}
        for stat in root.findall(f".//{ns}stats/{ns}stat"):
            stat_id = self._get_text(stat, f"{ns}stat_id", int)
            value = self._get_text(stat, f"{ns}value", float)
            stats[stat_id] = value

        return {"stats": stats}

    def _parse_matchup(self, root: ET.Element) -> Dict[str, Any]:
        """Parse matchup XML into dictionary."""
        ns = "{http://fantasysports.yahooapis.com/fantasy/v2/base.rng}"

        # Find all teams in the matchup
        teams = root.findall(f".//{ns}matchup/{ns}teams/{ns}team")

        if len(teams) < 2:
            logger.warning("Matchup does not have 2 teams")
            return {}

        # Parse both teams
        team1_key = self._get_text(teams[0], f"{ns}team_key")
        team1_name = self._get_text(teams[0], f"{ns}name")
        team2_key = self._get_text(teams[1], f"{ns}team_key")
        team2_name = self._get_text(teams[1], f"{ns}name")

        # Return the opponent's team key and name (the second team)
        return {
            "team_key": team1_key,
            "team_name": team1_name,
            "opponent_team_key": team2_key,
            "opponent_team_name": team2_name,
        }

    def _parse_team(self, team_elem: ET.Element) -> Dict[str, Any]:
        """Parse team XML element into dictionary."""
        ns = "{http://fantasysports.yahooapis.com/fantasy/v2/base.rng}"

        # Get managers
        managers = []
        for manager_elem in team_elem.findall(f".//{ns}manager"):
            manager_name = self._get_text(manager_elem, f"{ns}nickname")
            if manager_name:
                managers.append(manager_name)

        return {
            "team_key": self._get_text(team_elem, f"{ns}team_key"),
            "team_id": self._get_text(team_elem, f"{ns}team_id", int),
            "name": self._get_text(team_elem, f"{ns}name"),
            "managers": managers,
            "manager_name": managers[0] if managers else None,
        }

    def _parse_transactions(self, root: ET.Element) -> List[Dict[str, Any]]:
        """Parse transactions XML into list of dictionaries."""
        ns = "{http://fantasysports.yahooapis.com/fantasy/v2/base.rng}"

        transactions = []
        for trans_elem in root.findall(f".//{ns}transaction"):
            trans_id = self._get_text(trans_elem, f"{ns}transaction_id")
            trans_type = self._get_text(trans_elem, f"{ns}type")
            timestamp = self._get_text(trans_elem, f"{ns}timestamp", int)

            # Parse players involved in transaction
            players = []
            for player_elem in trans_elem.findall(f".//{ns}player"):
                player_name = self._get_text(player_elem, f"{ns}name/{ns}full")
                player_team = self._get_text(player_elem, f"{ns}editorial_team_abbr")

                # Get positions
                positions = []
                for pos in player_elem.findall(f".//{ns}eligible_positions/{ns}position"):
                    if pos.text:
                        positions.append(pos.text)

                # Get transaction data (source/destination team)
                trans_data_elem = player_elem.find(f"{ns}transaction_data")
                source_team_key = None
                dest_team_key = None
                dest_team_name = None
                trans_action = None

                if trans_data_elem is not None:
                    trans_action = self._get_text(trans_data_elem, f"{ns}type")
                    source_team_key = self._get_text(trans_data_elem, f"{ns}source_team_key")
                    dest_team_key = self._get_text(trans_data_elem, f"{ns}destination_team_key")
                    dest_team_name = self._get_text(trans_data_elem, f"{ns}destination_team_name")

                players.append({
                    "name": player_name,
                    "team": player_team,
                    "positions": positions,
                    "action": trans_action,  # 'add' or 'drop'
                    "source_team_key": source_team_key,
                    "dest_team_key": dest_team_key,
                    "dest_team_name": dest_team_name,
                })

            transactions.append({
                "transaction_id": trans_id,
                "type": trans_type,
                "timestamp": timestamp,
                "players": players,
            })

        logger.info(f"Parsed {len(transactions)} transactions")
        return transactions

    def _get_text(self, element: ET.Element, path: str, convert_type=str):
        """
        Safely extract text from XML element.

        Args:
            element: XML element
            path: Element path
            convert_type: Type to convert to (str, int, float)

        Returns:
            Converted value or None
        """
        elem = element.find(path)
        if elem is not None and elem.text:
            try:
                if convert_type == int:
                    return int(elem.text)
                elif convert_type == float:
                    return float(elem.text)
                return elem.text
            except (ValueError, TypeError):
                return None
        return None

    def is_authenticated(self) -> bool:
        """Check if client is authenticated."""
        return self.oauth_manager.is_authenticated()
