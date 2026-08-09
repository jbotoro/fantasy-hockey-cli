"""Service for fetching NHL schedule data and calculating game counts."""

from datetime import date, timedelta
from typing import Dict, List, Optional

from fantasy_hockey.api.nhl.client import NHLAPIClient
from fantasy_hockey.core.models import PlayerStats
from fantasy_hockey.utils.logger import get_logger
from fantasy_hockey.utils.week_calculator import league_week_calculator

logger = get_logger(__name__)


class ScheduleService:
    """Service to fetch NHL schedules and calculate game counts for teams."""

    def __init__(self):
        """Initialize schedule service."""
        self.client = NHLAPIClient()
        self._cache: Dict[str, int] = {}  # team_abbrev -> games_remaining

    def get_team_games_remaining(
        self, team_abbrev: str, start_date: Optional[date] = None, end_date: Optional[date] = None
    ) -> int:
        """
        Get number of games remaining for a team in the given date range.

        Args:
            team_abbrev: Team abbreviation (e.g., "TOR", "BOS")
            start_date: Start date (defaults to today)
            end_date: End date (defaults to end of current league week)

        Returns:
            Number of games in the date range
        """
        if not team_abbrev or team_abbrev == "N/A":
            return 0

        # Default date range: today to end of current league week (Monday-Sunday)
        if not start_date or not end_date:
            calc_start, calc_end = league_week_calculator.get_days_remaining_this_week()
            start_date = start_date or calc_start
            end_date = end_date or calc_end

        # Use cache if available
        cache_key = f"{team_abbrev}_{start_date}_{end_date}"
        if cache_key in self._cache:
            return self._cache[cache_key]

        try:
            # Fetch team schedule
            games = self.client.get_schedule(
                team_abbrev=team_abbrev, start_date=start_date, end_date=end_date
            )

            game_count = len(games)

            # Cache the result
            self._cache[cache_key] = game_count

            logger.debug(f"{team_abbrev}: {game_count} games from {start_date} to {end_date}")
            return game_count

        except Exception as e:
            logger.warning(f"Failed to get schedule for {team_abbrev}: {e}")
            return 0

    def get_games_for_players(
        self, players: List[PlayerStats], start_date: Optional[date] = None, end_date: Optional[date] = None
    ) -> Dict[str, int]:
        """
        Get games remaining for all players' teams.

        Args:
            players: List of PlayerStats objects
            start_date: Start date (defaults to today)
            end_date: End date (defaults to end of current league week)

        Returns:
            Dictionary mapping team_abbrev to games_remaining
        """
        # Default date range: today to end of current league week
        if not start_date or not end_date:
            calc_start, calc_end = league_week_calculator.get_days_remaining_this_week()
            start_date = start_date or calc_start
            end_date = end_date or calc_end

        # Get unique teams
        teams = set(player.team for player in players if player.team and player.team != "N/A")

        team_games = {}
        for team_abbrev in teams:
            game_count = self.get_team_games_remaining(team_abbrev, start_date, end_date)
            team_games[team_abbrev] = game_count

        logger.info(
            f"Fetched schedules for {len(team_games)} teams "
            f"({start_date} to {end_date})"
        )

        # Fallback: If NHL API has no schedule data, estimate based on typical schedule
        total_games = sum(team_games.values())
        if total_games == 0 and teams:
            # Calculate days remaining in week
            days_remaining = (end_date - start_date).days + 1

            # NHL teams typically play 3-4 games per week
            # Estimate based on days remaining (1 game per ~2 days)
            estimated_games = max(1, days_remaining // 2)

            logger.warning(
                f"⚠️  NHL API has no schedule data for {start_date} to {end_date}. "
                f"Using estimated {estimated_games} games per team (based on {days_remaining} days remaining). "
                f"Projections may be less accurate."
            )

            # Apply estimate to all teams
            for team_abbrev in teams:
                team_games[team_abbrev] = estimated_games

        return team_games

    def get_player_games_remaining(
        self, player: PlayerStats, start_date: Optional[date] = None, end_date: Optional[date] = None
    ) -> int:
        """
        Get games remaining for a specific player based on their team.

        Args:
            player: PlayerStats object
            start_date: Start date (defaults to today)
            end_date: End date (defaults to end of current league week)

        Returns:
            Number of games remaining
        """
        return self.get_team_games_remaining(player.team, start_date, end_date)

    def get_all_teams_games(
        self, start_date: Optional[date] = None, end_date: Optional[date] = None
    ) -> Dict[str, int]:
        """
        Get games remaining for ALL NHL teams in the given date range.

        Args:
            start_date: Start date (defaults to today)
            end_date: End date (defaults to end of current league week)

        Returns:
            Dictionary mapping team_abbrev to games_remaining for all 32 teams
        """
        # All 32 NHL team abbreviations
        NHL_TEAMS = [
            "ANA", "ARI", "BOS", "BUF", "CAR", "CBJ", "CGY", "CHI",
            "COL", "DAL", "DET", "EDM", "FLA", "LA", "MIN", "MTL",
            "NJ", "NSH", "NYI", "NYR", "OTT", "PHI", "PIT", "SEA",
            "SJ", "STL", "TB", "TOR", "UTA", "VAN", "VGK", "WPG", "WSH"
        ]

        # Default date range: today to end of current league week
        if not start_date or not end_date:
            calc_start, calc_end = league_week_calculator.get_days_remaining_this_week()
            start_date = start_date or calc_start
            end_date = end_date or calc_end

        team_games = {}
        for team_abbrev in NHL_TEAMS:
            game_count = self.get_team_games_remaining(team_abbrev, start_date, end_date)
            team_games[team_abbrev] = game_count

        logger.info(
            f"Fetched schedules for {len(team_games)} teams "
            f"({start_date} to {end_date})"
        )

        return team_games

    def get_daily_team_schedule(
        self, start_date: Optional[date] = None, end_date: Optional[date] = None
    ) -> Dict[str, set]:
        """
        Get which teams play on each day in the date range.

        Returns:
            Dictionary mapping date string (YYYY-MM-DD) to set of team abbreviations playing that day.
            Example: {"2026-02-03": {"TOR", "BOS", "NYR"}, "2026-02-04": {"MTL", "OTT"}}
        """
        if not start_date or not end_date:
            calc_start, calc_end = league_week_calculator.get_days_remaining_this_week()
            start_date = start_date or calc_start
            end_date = end_date or calc_end

        cache_key = f"daily_{start_date}_{end_date}"
        if cache_key in self._cache:
            return self._cache[cache_key]

        try:
            # Fetch all games (no team filter) for the date range
            all_games = self.client.get_schedule(
                team_abbrev=None, start_date=start_date, end_date=end_date
            )

            daily_teams: Dict[str, set] = {}
            for game in all_games:
                gd = game.game_date if hasattr(game, 'game_date') else ''
                if not gd:
                    continue

                if gd not in daily_teams:
                    daily_teams[gd] = set()

                home = game.home_team.get('abbrev', '') if hasattr(game, 'home_team') else ''
                away = game.away_team.get('abbrev', '') if hasattr(game, 'away_team') else ''

                if home:
                    daily_teams[gd].add(home)
                if away:
                    daily_teams[gd].add(away)

            self._cache[cache_key] = daily_teams
            logger.info(f"Daily schedule: {len(daily_teams)} game days from {start_date} to {end_date}")
            return daily_teams

        except Exception as e:
            logger.warning(f"Failed to get daily schedule: {e}")
            return {}

    def get_multi_week_team_games(
        self, num_future_weeks: int = 2, teams: Optional[List[str]] = None
    ) -> Dict[str, Dict[str, int]]:
        """
        Get games for each team for the next N weeks (excluding current week).

        Uses a single bulk API call per week for efficiency.

        Args:
            num_future_weeks: Number of future weeks to fetch (default: 2)
            teams: Optional list of team abbreviations to filter (fetches all if None)

        Returns:
            Dictionary mapping team_abbrev to {week2: games, week3: games, ...}
            Example: {"TOR": {"week2": 4, "week3": 2}, "BOS": {"week2": 3, "week3": 4}}
        """
        current_week = league_week_calculator.get_current_week_number()

        multi_week_data: Dict[str, Dict[str, int]] = {}

        for i in range(1, num_future_weeks + 1):
            future_week = current_week + i
            week_start, week_end = league_week_calculator.get_week_dates(future_week)

            # Fetch ALL games for this week in one API call (much faster)
            try:
                all_games = self.client.get_schedule(
                    team_abbrev=None, start_date=week_start, end_date=week_end
                )

                # Count games per team from the bulk response
                team_game_counts: Dict[str, int] = {}
                for game in all_games:
                    home = game.home_team.get('abbrev', '') if hasattr(game, 'home_team') else ''
                    away = game.away_team.get('abbrev', '') if hasattr(game, 'away_team') else ''

                    if home:
                        team_game_counts[home] = team_game_counts.get(home, 0) + 1
                    if away:
                        team_game_counts[away] = team_game_counts.get(away, 0) + 1

                # Filter to requested teams if specified
                if teams:
                    team_game_counts = {t: c for t, c in team_game_counts.items() if t in teams}

                for team, count in team_game_counts.items():
                    if team not in multi_week_data:
                        multi_week_data[team] = {}
                    multi_week_data[team][f"week{i + 1}"] = count

            except Exception as e:
                logger.warning(f"Failed to get multi-week schedule for week {future_week}: {e}")

        logger.info(f"Fetched multi-week schedules for {len(multi_week_data)} teams ({num_future_weeks} future weeks)")
        return multi_week_data

    def clear_cache(self):
        """Clear the schedule cache."""
        self._cache.clear()
        logger.debug("Schedule cache cleared")
