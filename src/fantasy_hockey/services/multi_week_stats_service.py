"""Service for fetching multi-week performance data from Yahoo API."""

from typing import Dict, List, Optional

from fantasy_hockey.api.yahoo.client import YahooFantasyClient
from fantasy_hockey.core.models import PlayerStats
from fantasy_hockey.services.yahoo_data_service import YahooDataService
from fantasy_hockey.utils.logger import get_logger

logger = get_logger(__name__)


class MultiWeekStatsService:
    """Fetch and aggregate player statistics across multiple weeks."""

    def __init__(self):
        """Initialize multi-week stats service."""
        self.yahoo_service = YahooDataService()
        self.client = YahooFantasyClient()

    def get_recent_performance(
        self,
        team_key: str,
        current_week: int,
        num_weeks: int = 3
    ) -> Dict[int, List[PlayerStats]]:
        """
        Get recent weekly performance for all players on a team.

        Args:
            team_key: Yahoo team key
            current_week: Current week number
            num_weeks: Number of recent weeks to fetch (default: 3)

        Returns:
            Dictionary mapping player_id to list of weekly PlayerStats
            Format: {player_id: [week1_stats, week2_stats, week3_stats]}
        """
        logger.info(f"Fetching {num_weeks} weeks of performance data for {team_key}")

        # Determine which weeks to fetch
        weeks_to_fetch = []
        for i in range(num_weeks):
            week = current_week - i - 1  # -1 to get previous weeks
            if week > 0:  # Week 1 is minimum
                weeks_to_fetch.append(week)

        if not weeks_to_fetch:
            logger.warning("No valid weeks to fetch")
            return {}

        # Fetch roster for each week
        weekly_rosters = {}
        for week in weeks_to_fetch:
            try:
                roster = self.yahoo_service.get_roster(team_key, week=week)
                weekly_rosters[week] = roster
                logger.debug(f"Fetched {len(roster)} players for week {week}")
            except Exception as e:
                logger.error(f"Failed to fetch week {week}: {e}")
                continue

        # Organize by player
        player_performance = {}

        # Get current roster to establish player list
        try:
            current_roster = self.yahoo_service.get_roster(team_key)
        except Exception as e:
            logger.error(f"Failed to fetch current roster: {e}")
            return {}

        # For each player in current roster, find their weekly stats
        for player in current_roster:
            player_name = player.player_name
            weekly_stats = []

            # Find this player's stats in each week
            for week in sorted(weeks_to_fetch, reverse=True):  # Most recent first
                week_roster = weekly_rosters.get(week, [])

                # Find matching player by name
                player_week_stats = None
                for p in week_roster:
                    if p.player_name == player_name:
                        player_week_stats = p
                        break

                if player_week_stats:
                    weekly_stats.append(player_week_stats)

            if weekly_stats:
                player_performance[player.player_id] = weekly_stats

        logger.info(f"Collected performance data for {len(player_performance)} players")
        return player_performance

    def get_matchup_recent_performance(
        self,
        team_key: str,
        opponent_team_key: str,
        current_week: int,
        num_weeks: int = 3
    ) -> tuple[Dict[int, List[PlayerStats]], Dict[int, List[PlayerStats]]]:
        """
        Get recent performance for both teams in a matchup.

        Args:
            team_key: User's team key
            opponent_team_key: Opponent's team key
            current_week: Current week number
            num_weeks: Number of recent weeks to fetch

        Returns:
            Tuple of (user_performance, opponent_performance) dictionaries
        """
        logger.info(f"Fetching matchup recent performance for week {current_week}")

        team_performance = self.get_recent_performance(
            team_key, current_week, num_weeks
        )

        opponent_performance = self.get_recent_performance(
            opponent_team_key, current_week, num_weeks
        )

        return team_performance, opponent_performance

    def get_player_trend_summary(
        self, weekly_stats: List[PlayerStats], category: str
    ) -> Dict[str, float]:
        """
        Get trend summary for a player in a specific category.

        Args:
            weekly_stats: List of weekly PlayerStats (most recent first)
            category: Category to analyze

        Returns:
            Dictionary with trend information
        """
        if not weekly_stats:
            return {
                "recent_avg": 0.0,
                "trend": "stable",
                "consistency": 0.0
            }

        stat_mapping = {
            "G": "goals",
            "A": "assists",
            "PTS": "points",
            "PIM": "pim",
            "PPG": "ppg",
            "PPA": "ppa",
            "SOG": "shots",
            "FW": "faceoff_wins",
            "HIT": "hits",
            "BLK": "blocks",
            "W": "wins",
            "SV": "saves",
            "SHO": "shutouts",
        }

        stat_name = stat_mapping.get(category, category.lower())

        # Calculate per-game values
        per_game_values = []
        for week_stats in weekly_stats:
            if week_stats.games_played > 0:
                value = getattr(week_stats, stat_name, 0) or 0
                per_game = value / week_stats.games_played
                per_game_values.append(per_game)

        if not per_game_values:
            return {
                "recent_avg": 0.0,
                "trend": "stable",
                "consistency": 0.0
            }

        # Calculate average
        import numpy as np
        recent_avg = np.mean(per_game_values)

        # Determine trend (comparing first half vs second half)
        if len(per_game_values) >= 2:
            mid = len(per_game_values) // 2
            recent_half = per_game_values[:mid]
            older_half = per_game_values[mid:]

            recent_half_avg = np.mean(recent_half)
            older_half_avg = np.mean(older_half)

            if recent_half_avg > older_half_avg * 1.1:
                trend = "improving"
            elif recent_half_avg < older_half_avg * 0.9:
                trend = "declining"
            else:
                trend = "stable"
        else:
            trend = "stable"

        # Calculate consistency (coefficient of variation)
        if len(per_game_values) > 1 and recent_avg > 0:
            std = np.std(per_game_values)
            cv = std / recent_avg
            consistency = 1.0 / (1.0 + cv)  # Convert to 0-1 score
        else:
            consistency = 0.5

        return {
            "recent_avg": recent_avg,
            "trend": trend,
            "consistency": consistency
        }
