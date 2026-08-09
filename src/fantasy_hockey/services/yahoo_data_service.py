"""Service for fetching Yahoo Fantasy data for CLI commands."""

from datetime import datetime
from typing import Dict, List, Optional, Tuple

from fantasy_hockey.api.yahoo.client import YahooFantasyClient
from fantasy_hockey.config.settings import settings
from fantasy_hockey.core.identity import normalize_team_abbreviation, stable_numeric_player_id
from fantasy_hockey.core.models import PlayerStats
from fantasy_hockey.services.games_played_service import GamesPlayedService
from fantasy_hockey.utils.logger import get_logger
from fantasy_hockey.utils.stat_validators import (
    validate_save_percentage,
    validate_gaa,
    validate_plus_minus,
)

logger = get_logger(__name__)


class YahooDataService:
    """Service to fetch and format Yahoo Fantasy data for analyzers."""

    def __init__(self):
        """Initialize Yahoo data service."""
        self.client = YahooFantasyClient()
        self.games_played_service = GamesPlayedService()

    def _normalize_stats_dict(self, stats: Dict) -> Dict[int, float]:
        """
        Normalize stats dict to use integer keys.

        Handles both fresh API responses (int keys) and cached responses
        (string keys from JSON serialization). JSON converts integer dict
        keys to strings, so we need to normalize them back to ints.

        Args:
            stats: Stats dictionary with either int or string keys

        Returns:
            Stats dictionary with integer keys
        """
        normalized = {}
        for key, value in stats.items():
            try:
                normalized[int(key)] = float(value)
            except (ValueError, TypeError):
                logger.warning(f"Failed to normalize stat key: {key}")
                continue
        return normalized

    def is_authenticated(self) -> bool:
        """Check if user is authenticated with Yahoo."""
        return self.client.is_authenticated()

    def get_user_team(self, team_name: Optional[str] = None) -> Optional[Dict]:
        """
        Get the user's team from their first league.

        Args:
            team_name: Optional team name to search for. If provided, will find this team.
                      If not provided, defaults to "Toskala My Salad".

        Returns:
            Dictionary with team info or None if not found
        """
        try:
            leagues = self.client.get_user_leagues()
            if not leagues:
                logger.warning("No leagues found")
                return None

            league = leagues[0]
            league_key = league.get('league_key')

            # Get all teams in the league
            teams = self.client.get_league_teams(league_key)

            # Use configured team name from settings (env: FANTASY_TEAM_NAME)
            if team_name is None:
                team_name = settings.team_name

            # Find the user's team by name
            user_team = None
            for team in teams:
                if team.get('name') == team_name:
                    user_team = team
                    break

            if not user_team:
                logger.warning(f"Team '{team_name}' not found. Available teams: {[t.get('name') for t in teams]}")
                # Fall back to first team if not found
                user_team = teams[0] if teams else None

            if not user_team:
                return None

            return {
                'league': league,
                'league_key': league_key,
                'team_key': user_team.get('team_key'),
                'team_id': user_team.get('team_id'),
                'team_name': user_team.get('name'),
                'league_name': league.get('name'),
                'current_week': league.get('current_week'),
            }

        except Exception as e:
            logger.error(f"Failed to get user team: {e}")
            return None

    def get_roster(self, team_key: Optional[str] = None, week: Optional[int] = None) -> List[PlayerStats]:
        """
        Get team roster as PlayerStats objects.

        Args:
            team_key: Yahoo team key (will auto-detect if not provided)
            week: Week number (season stats if not provided)

        Returns:
            List of PlayerStats objects
        """
        try:
            if not team_key:
                team_info = self.get_user_team()
                if not team_info:
                    return []
                team_key = team_info['team_key']

            roster_data = self.client.get_team_roster(team_key, week=week)

            if not roster_data or 'players' not in roster_data:
                logger.warning("No roster data found")
                return []

            players = []
            for player in roster_data['players']:
                # Get stats dict from player data and normalize keys
                # (handles both fresh API int keys and cached JSON string keys)
                yahoo_stats = self._normalize_stats_dict(player.get('stats', {}))

                # Map Yahoo stat IDs to our fields
                # OFFICIAL STAT IDs from league settings (confirmed):
                # SKATER: 1: G, 2: A, 3: P, 5: PIM
                #         6: PPG, 7: PPA, 8: PPP
                #         14: SOG, 16: FW, 31: HIT, 32: BLK
                # GOALIE: 19: W, 24: SA (Shots Against), 25: SV, 26: SV%, 27: SHO

                goals = int(yahoo_stats.get(1, 0))
                assists = int(yahoo_stats.get(2, 0))

                # Get actual games played from NHL API (with fallback estimation)
                player_name = player.get('name', 'Unknown')
                team_abbrev = normalize_team_abbreviation(player.get('team', 'N/A')) or 'N/A'

                # Create stats dict for fallback estimation
                stats_for_fallback = {
                    'goals': goals,
                    'assists': assists,
                    'points': int(yahoo_stats.get(3, goals + assists)),
                    'shots': int(yahoo_stats.get(14, 0)),
                    'hits': int(yahoo_stats.get(31, 0)),
                    'blocks': int(yahoo_stats.get(32, 0)),
                }

                games_played = self.games_played_service.get_games_played_with_fallback(
                    player_name=player_name,
                    team_abbrev=team_abbrev if team_abbrev != 'N/A' else None,
                    stats=stats_for_fallback
                )

                ppg = int(yahoo_stats.get(6, 0))  # Stat ID 6: PPG
                ppa = int(yahoo_stats.get(7, 0))  # Stat ID 7: PPA

                # Skater stats (official IDs)
                plus_minus = int(yahoo_stats.get(4, 0))     # Stat ID 4: +/-
                shots = int(yahoo_stats.get(14, 0))        # Stat ID 14: SOG
                faceoff_wins = int(yahoo_stats.get(16, 0))  # Stat ID 16: FW
                hits = int(yahoo_stats.get(31, 0))          # Stat ID 31: HIT
                blocks = int(yahoo_stats.get(32, 0))        # Stat ID 32: BLK

                # Goalie stats (official IDs)
                wins = int(yahoo_stats.get(19, 0))              # Stat ID 19: W
                shots_against = int(yahoo_stats.get(24, 0))     # Stat ID 24: SA
                saves = int(yahoo_stats.get(25, 0))             # Stat ID 25: SV
                save_pct = float(yahoo_stats.get(26, 0)) if yahoo_stats.get(26) else None  # Stat ID 26: SV%
                shutouts = int(yahoo_stats.get(27, 0))          # Stat ID 27: SHO

                # Calculate GAA from SA and SV if not provided
                goals_against = shots_against - saves if shots_against >= saves else 0
                gaa = None
                if games_played > 0 and goals_against > 0:
                    gaa = (goals_against * 60) / (games_played * 60)  # Simplified GAA

                # Validate and normalize rate stats
                plus_minus = validate_plus_minus(plus_minus, player_name)
                save_pct = validate_save_percentage(save_pct, player_name)
                gaa = validate_gaa(gaa, player_name)

                # IR Enhancement - Phase 1: Capture injury and roster status
                # Status from Yahoo: IR, IR+, DTD, O, SUSP, or NA
                # NOTE: Yahoo returns 'NA' for most free agents (means "not on a roster"),
                # NOT just suspended/unavailable players. Cannot filter on 'NA' alone.
                status = player.get('status', 'NA') or 'NA'
                is_injured = status in ['IR', 'IR+', 'DTD', 'O', 'SUSP']
                selected_position = player.get('selected_position')  # IR, C, LW, RW, D, G, BN, etc.

                stats = PlayerStats(
                    player_id=stable_numeric_player_id(
                        player_key=player.get('player_key'),
                        yahoo_player_id=player.get('player_id'),
                        name=player.get('name'),
                        team=team_abbrev,
                    ),
                    player_key=player.get('player_key'),
                    player_name=player.get('name', 'Unknown'),
                    team=team_abbrev,
                    position=','.join(player.get('positions', [])) or 'N/A',
                    games_played=games_played,
                    goals=goals,                                     # Stat ID 1: G
                    assists=assists,                                 # Stat ID 2: A
                    points=int(yahoo_stats.get(3, goals + assists)), # Stat ID 3: PTS
                    plus_minus=plus_minus,                          # Stat ID 4: +/- (validated)
                    pim=int(yahoo_stats.get(5, 0)),                 # Stat ID 5: PIM
                    ppg=ppg,                                         # Stat ID 6: PPG (weekly)
                    ppa=ppa,                                         # Stat ID 7: PPA (weekly)
                    shg=0,                                           # Not in standard stats
                    sha=0,                                           # Not in standard stats
                    shots=shots,                                     # Stat ID 14 (weekly) or 8 (season)
                    faceoff_wins=faceoff_wins,                       # Stat ID 16 (weekly) or 14 (season)
                    hits=hits,                                       # Stat ID 32 (weekly) or 16 (season)
                    blocks=blocks,                                   # Stat ID 17 (season only)
                    wins=wins,                                       # Stat ID 19: W
                    saves=saves,                                     # Stat ID 25: SV
                    goals_against=goals_against,                    # Stat ID 24: GA
                    gaa=gaa,                                         # Stat ID 26: GAA
                    shutouts=shutouts,                              # Stat ID 27: SHO
                    save_percentage=save_pct,                       # Calculated from SV/(SV+GA)
                    # IR Enhancement - Phase 1
                    status=status,
                    is_injured=is_injured,
                    selected_position=selected_position,
                )
                players.append(stats)

            logger.info(f"Loaded {len(players)} players from roster")
            return players

        except Exception as e:
            logger.error(f"Failed to get roster: {e}")
            return []

    # Yahoo stat ID → category abbreviation mapping
    # Based on stat IDs used in player stats parsing
    YAHOO_STAT_ID_TO_CATEGORY = {
        1: "G", 2: "A", 3: "PTS", 4: "+/-", 5: "PIM",
        6: "PPG", 7: "PPA", 8: "PPP",
        14: "SOG", 16: "FW",
        19: "W", 25: "SV", 26: "SV%", 27: "SHO",
        31: "HIT", 32: "BLK",
    }

    def get_league_settings(self, league_key: Optional[str] = None) -> Dict:
        """
        Get league settings including categories and roster positions.

        Args:
            league_key: Yahoo league key (will auto-detect if not provided)

        Returns:
            Dictionary with league settings
        """
        try:
            if not league_key:
                team_info = self.get_user_team()
                if not team_info:
                    return {}
                league_key = team_info['league_key']

            settings = self.client.get_league_settings(league_key)
            return settings

        except Exception as e:
            logger.error(f"Failed to get league settings: {e}")
            return {}

    def get_league_categories(self) -> List[str]:
        """Get the league's enabled scoring categories as abbreviations.

        Returns:
            List of category abbreviations (e.g., ["G", "A", "PTS", ...]).
            Falls back to default 15-category list on error.
        """
        default_cats = [
            "G", "A", "PTS", "PIM", "PPG", "PPA", "PPP", "SOG", "FW",
            "HIT", "BLK", "W", "SV", "SV%", "SHO",
        ]
        try:
            settings = self.get_league_settings()
            stat_categories = settings.get("stat_categories", [])
            if not stat_categories:
                return default_cats

            categories = []
            for stat in stat_categories:
                if not stat.get("enabled", False):
                    continue
                if stat.get("is_only_display_stat", False):
                    continue
                stat_id = stat.get("stat_id")
                abbrev = self.YAHOO_STAT_ID_TO_CATEGORY.get(stat_id)
                if abbrev:
                    categories.append(abbrev)
                else:
                    # Use display_name as fallback for unknown stat IDs
                    display = stat.get("name", "")
                    if display:
                        logger.debug(
                            f"Unknown stat_id {stat_id} ('{display}'), skipping"
                        )

            return categories if categories else default_cats

        except Exception as e:
            logger.debug(f"Could not fetch league categories: {e}")
            return default_cats

    def get_adds_remaining(self, team_key: Optional[str] = None, week: Optional[int] = None) -> Dict:
        """
        Get adds remaining for the current week.

        Args:
            team_key: Yahoo team key (will auto-detect if not provided)
            week: Week number (current week if not provided)

        Returns:
            Dictionary with:
                - max_adds_per_week: Maximum adds allowed per week
                - adds_used: Adds used this week
                - adds_remaining: Adds remaining this week
                - week: Week number
        """
        try:
            if not team_key:
                team_info = self.get_user_team()
                if not team_info:
                    return {}
                team_key = team_info['team_key']
                league_key = team_info['league_key']
                if not week:
                    week = team_info['current_week']
            else:
                # Extract league_key from team_key
                parts = team_key.split('.')
                league_key = f"{parts[0]}.l.{parts[2]}"
                if not week:
                    team_info = self.get_user_team()
                    week = team_info.get('current_week', 1) if team_info else 1

            # Get max weekly adds from league settings
            settings = self.client.get_league_settings(league_key)
            max_adds = settings.get('max_weekly_adds') or 0

            # Get adds used from team metadata
            team_meta = self.client.get_team_metadata(team_key)
            roster_adds = team_meta.get('roster_adds', {})
            adds_used = roster_adds.get('value', 0)

            # max_adds=0 or None means unlimited adds in Yahoo
            if max_adds == 0:
                adds_remaining = 99
            else:
                adds_remaining = max(0, max_adds - adds_used)

            return {
                'max_adds_per_week': max_adds,
                'adds_used': adds_used,
                'adds_remaining': adds_remaining,
                'week': week,
            }

        except Exception as e:
            logger.error(f"Failed to get adds remaining: {e}")
            return {}

    def get_week_schedule(self, league_key: Optional[str] = None, week: Optional[int] = None) -> Dict:
        """
        Get week schedule with start/end dates.

        Args:
            league_key: Yahoo league key (will auto-detect if not provided)
            week: Week number (current week if not provided)

        Returns:
            Dictionary with week_start and week_end dates
        """
        try:
            if not league_key or not week:
                team_info = self.get_user_team()
                if not team_info:
                    return {}
                league_key = league_key or team_info['league_key']
                week = week or team_info['current_week']

            return self.client.get_week_schedule(league_key, week)

        except Exception as e:
            logger.error(f"Failed to get week schedule: {e}")
            return {}

    def is_last_day_of_week(self, league_key: Optional[str] = None, week: Optional[int] = None) -> bool:
        """
        Check if today is the last day of the matchup week.

        Args:
            league_key: Yahoo league key (will auto-detect if not provided)
            week: Week number (current week if not provided)

        Returns:
            True if today is the last day of the week
        """
        try:
            schedule = self.get_week_schedule(league_key, week)
            if not schedule or 'week_end' not in schedule:
                return False

            week_end_str = schedule['week_end']
            week_end = datetime.strptime(week_end_str, '%Y-%m-%d').date()
            today = datetime.now().date()

            return today == week_end

        except Exception as e:
            logger.error(f"Failed to check if last day of week: {e}")
            return False

    def get_free_agents(
        self,
        league_key: Optional[str] = None,
        position: Optional[str] = None,
        count: int = 25,
        fetch_all: bool = False
    ) -> List[PlayerStats]:
        """
        Get available free agents as PlayerStats objects.

        Args:
            league_key: Yahoo league key
            position: Filter by position (C, LW, RW, D, G)
            count: Number of players to fetch (ignored if fetch_all=True)
            fetch_all: If True, fetch ALL free agents using pagination

        Returns:
            List of PlayerStats objects for free agents
        """
        try:
            if not league_key:
                team_info = self.get_user_team()
                if not team_info:
                    return []
                league_key = team_info['league_key']

            # Fetch using pagination if requested
            if fetch_all:
                fa_data = self.client.get_all_free_agents(
                    league_key=league_key,
                    position=position,
                )
            else:
                fa_data = self.client.get_free_agents(
                    league_key=league_key,
                    position=position,
                    count=count
                )

            if not fa_data:
                logger.warning("No free agents found")
                return []

            players = []
            for player in fa_data:
                # Get stats dict from player data and normalize keys
                # (handles both fresh API int keys and cached JSON string keys)
                yahoo_stats = self._normalize_stats_dict(player.get('stats', {}))

                # Map Yahoo stat IDs (same as roster, using official IDs)
                goals = int(yahoo_stats.get(1, 0))
                assists = int(yahoo_stats.get(2, 0))

                # Get actual games played from NHL API (with fallback estimation)
                player_name = player.get('name', 'Unknown')
                team_abbrev = normalize_team_abbreviation(player.get('team', 'N/A')) or 'N/A'

                # Create stats dict for fallback estimation
                stats_for_fallback = {
                    'goals': goals,
                    'assists': assists,
                    'points': int(yahoo_stats.get(3, goals + assists)),
                    'shots': int(yahoo_stats.get(14, 0)),
                    'hits': int(yahoo_stats.get(31, 0)),
                    'blocks': int(yahoo_stats.get(32, 0)),
                }

                games_played = self.games_played_service.get_games_played_with_fallback(
                    player_name=player_name,
                    team_abbrev=team_abbrev if team_abbrev != 'N/A' else None,
                    stats=stats_for_fallback
                )

                ppg = int(yahoo_stats.get(6, 0))  # Stat ID 6: PPG
                ppa = int(yahoo_stats.get(7, 0))  # Stat ID 7: PPA

                # Skater stats (official IDs)
                plus_minus = int(yahoo_stats.get(4, 0))     # Stat ID 4: +/-
                shots = int(yahoo_stats.get(14, 0))
                faceoff_wins = int(yahoo_stats.get(16, 0))
                hits = int(yahoo_stats.get(31, 0))
                blocks = int(yahoo_stats.get(32, 0))

                # Goalie stats (official IDs)
                wins = int(yahoo_stats.get(19, 0))
                shots_against = int(yahoo_stats.get(24, 0))
                saves = int(yahoo_stats.get(25, 0))
                save_pct = float(yahoo_stats.get(26, 0)) if yahoo_stats.get(26) else None
                shutouts = int(yahoo_stats.get(27, 0))

                # Calculate GAA
                goals_against = shots_against - saves if shots_against >= saves else 0
                gaa = None
                if games_played > 0 and goals_against > 0:
                    gaa = (goals_against * 60) / (games_played * 60)

                # Validate and normalize rate stats
                plus_minus = validate_plus_minus(plus_minus, player_name)
                save_pct = validate_save_percentage(save_pct, player_name)
                gaa = validate_gaa(gaa, player_name)

                stats = PlayerStats(
                    player_id=stable_numeric_player_id(
                        player_key=player.get('player_key'),
                        yahoo_player_id=player.get('player_id'),
                        name=player.get('name'),
                        team=team_abbrev,
                    ),
                    player_name=player.get('name', 'Unknown'),
                    team=team_abbrev,
                    position=','.join(player.get('positions', [])) or 'N/A',
                    games_played=games_played,
                    player_key=player.get('player_key'),            # Yahoo player key for API calls
                    goals=goals,                                     # Stat ID 1: G
                    assists=assists,                                 # Stat ID 2: A
                    points=int(yahoo_stats.get(3, goals + assists)), # Stat ID 3: PTS
                    plus_minus=plus_minus,                          # Stat ID 4: +/- (validated)
                    pim=int(yahoo_stats.get(5, 0)),                 # Stat ID 5: PIM
                    ppg=ppg,                                         # Stat ID 6: PPG (weekly)
                    ppa=ppa,                                         # Stat ID 7: PPA (weekly)
                    shg=0,                                           # Not in standard stats
                    sha=0,                                           # Not in standard stats
                    shots=shots,                                     # Stat ID 14 (weekly) or 8 (season)
                    faceoff_wins=faceoff_wins,                       # Stat ID 16 (weekly) or 14 (season)
                    hits=hits,                                       # Stat ID 32 (weekly) or 16 (season)
                    blocks=blocks,                                   # Stat ID 17 (season only)
                    wins=wins,                                       # Stat ID 19: W
                    saves=saves,                                     # Stat ID 25: SV
                    goals_against=goals_against,                    # Stat ID 24: GA
                    gaa=gaa,                                         # Stat ID 26: GAA
                    shutouts=shutouts,                              # Stat ID 27: SHO
                    save_percentage=save_pct,                       # Calculated
                    status=player.get('status', 'NA') or 'NA',
                    is_injured=(player.get('status', 'NA') or 'NA') in ['IR', 'IR+', 'DTD', 'O', 'Out'],
                    selected_position=player.get('selected_position'),
                )
                players.append(stats)

            logger.info(f"Loaded {len(players)} free agents")
            return players

        except Exception as e:
            logger.error(f"Failed to get free agents: {e}")
            return []

    def get_matchup_data(
        self,
        team_key: Optional[str] = None,
        week: Optional[int] = None
    ) -> Tuple[List[PlayerStats], List[PlayerStats], Optional[str]]:
        """
        Get roster data for user and opponent for matchup analysis.

        IMPORTANT: This returns SEASON stats (cumulative), not weekly stats!
        For recent performance, use get_matchup_recent_performance().

        Args:
            team_key: Yahoo team key
            week: Week number (only used to determine opponent, NOT for stats)

        Returns:
            Tuple of (user_roster, opponent_roster, opponent_name)
        """
        try:
            if not team_key:
                team_info = self.get_user_team()
                if not team_info:
                    return [], [], None
                team_key = team_info['team_key']

            # Get user roster with SEASON stats (week=None means season totals)
            user_roster = self.get_roster(team_key, week=None)

            # Get matchup to find opponent
            matchup = self.client.get_matchup(team_key, week)

            opponent_roster = []
            opponent_name = None
            if matchup and 'opponent_team_key' in matchup:
                opponent_team_key = matchup['opponent_team_key']
                opponent_name = matchup.get('opponent_team_name', 'Opponent')
                # Get opponent roster with SEASON stats
                opponent_roster = self.get_roster(opponent_team_key, week=None)

            return user_roster, opponent_roster, opponent_name

        except Exception as e:
            logger.error(f"Failed to get matchup data: {e}")
            return [], [], None

    def get_matchup_data_with_weekly(
        self,
        team_key: Optional[str] = None,
        week: Optional[int] = None
    ) -> Dict[str, any]:
        """
        Get roster data for matchup analysis with both season and weekly stats.

        Bug #1 Fix: Returns both season stats (for per-game averages) and
        current week stats (actual stats earned this week).

        Args:
            team_key: Yahoo team key
            week: Week number for matchup and weekly stats

        Returns:
            Dictionary with:
            - user_season: List[PlayerStats] with season totals
            - user_weekly: List[PlayerStats] with current week stats
            - opponent_season: List[PlayerStats] with season totals
            - opponent_weekly: List[PlayerStats] with current week stats
            - opponent_name: str
        """
        result = {
            'user_season': [],
            'user_weekly': [],
            'opponent_season': [],
            'opponent_weekly': [],
            'opponent_name': None,
            'opponent_team_key': None,  # Added for opponent intelligence feature
        }

        try:
            if not team_key:
                team_info = self.get_user_team()
                if not team_info:
                    return result
                team_key = team_info['team_key']

            # Get user roster with SEASON stats (for per-game averages)
            result['user_season'] = self.get_roster(team_key, week=None)

            # Get user roster with WEEKLY stats (actual stats this week)
            if week:
                result['user_weekly'] = self.get_roster(team_key, week=week)
            else:
                result['user_weekly'] = []

            # Get matchup to find opponent
            matchup = self.client.get_matchup(team_key, week)

            if matchup and 'opponent_team_key' in matchup:
                opponent_team_key = matchup['opponent_team_key']
                result['opponent_name'] = matchup.get('opponent_team_name', 'Opponent')
                result['opponent_team_key'] = opponent_team_key  # For opponent intelligence

                # Get opponent roster with SEASON stats
                result['opponent_season'] = self.get_roster(opponent_team_key, week=None)

                # Get opponent roster with WEEKLY stats
                if week:
                    result['opponent_weekly'] = self.get_roster(opponent_team_key, week=week)

            return result

        except Exception as e:
            logger.error(f"Failed to get matchup data with weekly: {e}")
            return result

    def get_free_agent_recent_stats(
        self,
        players: List[PlayerStats],
        current_week: int,
        num_weeks: int = 3,
        progress_callback: Optional[callable] = None
    ) -> Dict[int, List[PlayerStats]]:
        """
        Get recent weekly performance for free agents.

        This fetches individual player stats from Yahoo API for each player,
        which requires one API call per player per week. Use sparingly with
        a limited set of top candidates.

        Args:
            players: List of PlayerStats with player_key set
            current_week: Current week number
            num_weeks: Number of recent weeks to fetch (default: 3)
            progress_callback: Optional callback(current, total) for progress updates

        Returns:
            Dictionary mapping player_id to list of weekly PlayerStats
            Format: {player_id: [week1_stats, week2_stats, week3_stats]}
        """
        recent_performance = {}
        total_players = len(players)

        for idx, player in enumerate(players):
            if progress_callback:
                progress_callback(idx + 1, total_players)

            if not player.player_key:
                logger.debug(f"No player_key for {player.player_name}, skipping")
                continue

            try:
                # Get multi-week stats from Yahoo API
                weekly_stats = self.client.get_player_multi_week_stats(
                    player_key=player.player_key,
                    current_week=current_week,
                    num_weeks=num_weeks
                )

                if not weekly_stats:
                    continue

                # Convert raw stats to PlayerStats objects
                weekly_player_stats = []
                for week, stats_data in sorted(weekly_stats.items(), reverse=True):
                    raw_stats = stats_data.get('stats', {})
                    normalized = self._normalize_stats_dict(raw_stats)

                    # Calculate games played for the week (estimate from stats)
                    # For weekly stats, we estimate GP based on activity
                    goals = int(normalized.get(1, 0))
                    assists = int(normalized.get(2, 0))
                    shots = int(normalized.get(14, 0))
                    hits = int(normalized.get(31, 0))
                    blocks = int(normalized.get(32, 0))

                    # Estimate games played (rough heuristic)
                    # If player had any stats, assume they played
                    total_activity = goals + assists + shots + hits + blocks
                    games_played = 1 if total_activity > 0 else 0
                    # Better estimate: average games per week is ~3-4
                    if shots >= 8:
                        games_played = 3
                    elif shots >= 5:
                        games_played = 2
                    elif total_activity > 0:
                        games_played = 1

                    week_stats = PlayerStats(
                        player_id=player.player_id,
                        player_name=player.player_name,
                        team=player.team,
                        position=player.position,
                        games_played=games_played,
                        goals=goals,
                        assists=assists,
                        points=int(normalized.get(3, goals + assists)),
                        plus_minus=int(normalized.get(4, 0)),
                        pim=int(normalized.get(5, 0)),
                        ppg=int(normalized.get(6, 0)),
                        ppa=int(normalized.get(7, 0)),
                        shots=shots,
                        faceoff_wins=int(normalized.get(16, 0)),
                        hits=hits,
                        blocks=blocks,
                        wins=int(normalized.get(19, 0)),
                        saves=int(normalized.get(25, 0)),
                        shutouts=int(normalized.get(27, 0)),
                    )
                    weekly_player_stats.append(week_stats)

                if weekly_player_stats:
                    recent_performance[player.player_id] = weekly_player_stats

            except Exception as e:
                logger.debug(f"Failed to get recent stats for {player.player_name}: {e}")
                continue

        logger.info(f"Fetched recent performance for {len(recent_performance)}/{total_players} players")
        return recent_performance

    def get_waiver_player_keys(self) -> set:
        """
        Get set of player keys for players currently on waivers.

        These players cannot be added directly - they require a waiver claim.

        Returns:
            Set of player_key strings
        """
        team_info = self.get_user_team()
        if not team_info:
            return set()
        league_key = team_info.get('league_key')
        if not league_key:
            return set()

        return self.client.get_waiver_players(league_key)

    def get_opponent_transactions(
        self, opponent_team_key: str, days: int = 7
    ) -> List[Dict]:
        """
        Get recent transactions made by opponent team.

        Args:
            opponent_team_key: Yahoo team key of opponent
            days: Number of days to look back (default: 7)

        Returns:
            List of transactions by opponent with player details
        """
        import time as time_module

        # Get league key from team info
        team_info = self.get_user_team()
        if not team_info:
            return []
        league_key = team_info.get('league_key')
        if not league_key:
            return []

        try:
            # Fetch all league transactions
            all_transactions = self.client.get_league_transactions(
                league_key, types=['add', 'drop', 'trade']
            )

            # Filter to opponent's transactions in the last N days
            cutoff_timestamp = time_module.time() - (days * 24 * 60 * 60)
            opponent_transactions = []

            for trans in all_transactions:
                # Check if any player in this transaction belongs to opponent
                for player in trans.get('players', []):
                    # Check if player was added TO opponent team
                    if player.get('dest_team_key') == opponent_team_key:
                        if trans.get('timestamp', 0) >= cutoff_timestamp:
                            opponent_transactions.append({
                                'type': 'add',
                                'player_name': player.get('name'),
                                'player_team': player.get('team'),
                                'positions': player.get('positions', []),
                                'timestamp': trans.get('timestamp'),
                                'days_ago': int((time_module.time() - trans.get('timestamp', 0)) / 86400),
                            })
                    # Check if player was dropped BY opponent team
                    elif player.get('source_team_key') == opponent_team_key and player.get('action') == 'drop':
                        if trans.get('timestamp', 0) >= cutoff_timestamp:
                            opponent_transactions.append({
                                'type': 'drop',
                                'player_name': player.get('name'),
                                'player_team': player.get('team'),
                                'positions': player.get('positions', []),
                                'timestamp': trans.get('timestamp'),
                                'days_ago': int((time_module.time() - trans.get('timestamp', 0)) / 86400),
                            })

            # Sort by most recent first
            opponent_transactions.sort(key=lambda x: x.get('timestamp', 0), reverse=True)

            logger.info(f"Found {len(opponent_transactions)} opponent transactions in last {days} days")
            return opponent_transactions

        except Exception as e:
            logger.warning(f"Failed to get opponent transactions: {e}")
            return []

    def get_trending_players(self, days: int = 7) -> Dict[str, int]:
        """
        Get players that are being added most frequently across the league.

        Uses league-wide transaction data to identify "hot" players - those being
        picked up by multiple managers. Similar to Yahoo's transaction trends.

        Args:
            days: Number of days to look back (default: 7)

        Returns:
            Dict mapping player_key to add_count (sorted by most added)
        """
        import time as time_module
        from collections import Counter

        team_info = self.get_user_team()
        if not team_info:
            return {}
        league_key = team_info.get('league_key')
        if not league_key:
            return {}

        try:
            # Fetch all league add transactions
            all_transactions = self.client.get_league_transactions(
                league_key, types=['add']
            )

            # Count adds per player in the last N days
            cutoff_timestamp = time_module.time() - (days * 24 * 60 * 60)
            add_counts = Counter()

            for trans in all_transactions:
                if trans.get('timestamp', 0) < cutoff_timestamp:
                    continue

                for player in trans.get('players', []):
                    if player.get('action') == 'add':
                        # Use player name as key since we don't have player_key in transactions
                        player_name = player.get('name', '')
                        if player_name:
                            add_counts[player_name] += 1

            logger.info(f"Found {len(add_counts)} players added in last {days} days")
            return dict(add_counts.most_common())

        except Exception as e:
            logger.warning(f"Failed to get trending players: {e}")
            return {}
