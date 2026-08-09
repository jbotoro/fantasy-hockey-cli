"""Category-based scoring for fantasy hockey."""

from typing import Dict, List

from fantasy_hockey.config.constants import GOALIE_CATEGORIES, SKATER_CATEGORIES
from fantasy_hockey.core.models import PlayerStats
from fantasy_hockey.utils.logger import get_logger

logger = get_logger(__name__)


class CategoryScorer:
    """Score players based on category performance."""

    def __init__(self, categories: List[str] = None):
        """
        Initialize category scorer.

        Args:
            categories: List of scoring categories (default: all standard)
        """
        self.categories = categories or (SKATER_CATEGORIES + GOALIE_CATEGORIES)

    def calculate_category_totals(
        self, players: List[PlayerStats]
    ) -> Dict[str, float]:
        """
        Calculate total stats across all players for each category.

        Args:
            players: List of player stats

        Returns:
            Dictionary of category totals
        """
        totals = {cat: 0.0 for cat in self.categories}

        for player in players:
            for category in self.categories:
                # Special handling for PPP (sum of PPG + PPA)
                if category == "PPP":
                    ppg = getattr(player, "ppg", 0) or 0
                    ppa = getattr(player, "ppa", 0) or 0
                    totals[category] += ppg + ppa
                    continue

                stat_name = self._map_category_to_stat(category)
                value = getattr(player, stat_name, 0)

                if value is not None:
                    # For averages like GAA and SV%, need special handling
                    if category in ["GAA", "SV%"]:
                        continue  # Skip averages in totals
                    totals[category] += value

        return totals

    def calculate_per_game_categories(
        self, players: List[PlayerStats]
    ) -> Dict[int, Dict[str, float]]:
        """
        Calculate per-game stats for each player across categories.

        Args:
            players: List of player stats

        Returns:
            Dictionary mapping player_id to per-game category stats
        """
        per_game = {}

        for player in players:
            if player.games_played == 0:
                continue

            player_per_game = {}

            for category in self.categories:
                stat_name = self._map_category_to_stat(category)
                value = getattr(player, stat_name, 0)

                if value is None:
                    player_per_game[category] = 0.0
                elif category in ["GAA", "SV%"]:
                    # These are already averages
                    player_per_game[category] = value
                else:
                    player_per_game[category] = value / player.games_played

            per_game[player.player_id] = player_per_game

        return per_game

    def project_stats(
        self, player: PlayerStats, games: int, use_per_game: bool = True
    ) -> Dict[str, float]:
        """
        Project player stats over a number of games.

        Args:
            player: Player stats
            games: Number of games to project
            use_per_game: Use per-game averages (True) or season totals (False)

        Returns:
            Dictionary of projected stats
        """
        projections = {}

        if player.games_played == 0:
            return {cat: 0.0 for cat in self.categories}

        for category in self.categories:
            # Special handling for PPP (sum of PPG + PPA)
            if category == "PPP":
                ppg = getattr(player, "ppg", 0) or 0
                ppa = getattr(player, "ppa", 0) or 0
                total_ppp = ppg + ppa
                if use_per_game:
                    per_game = total_ppp / player.games_played
                    projections[category] = per_game * games
                else:
                    projections[category] = total_ppp * (games / player.games_played)
                continue

            stat_name = self._map_category_to_stat(category)
            value = getattr(player, stat_name, 0)

            if value is None:
                projections[category] = 0.0
            elif category in ["GAA", "SV%"]:
                # Averages stay the same
                projections[category] = value
            elif use_per_game:
                per_game = value / player.games_played
                projections[category] = per_game * games
            else:
                # Simple extrapolation
                projections[category] = value * (games / player.games_played)

        return projections

    def compare_categories(
        self, team1_stats: Dict[str, float], team2_stats: Dict[str, float]
    ) -> Dict[str, str]:
        """
        Compare two teams category by category.

        Args:
            team1_stats: Team 1 category stats
            team2_stats: Team 2 category stats

        Returns:
            Dictionary showing winner for each category
        """
        comparison = {}

        for category in self.categories:
            team1_val = team1_stats.get(category, 0.0)
            team2_val = team2_stats.get(category, 0.0)

            if team1_val is None or team2_val is None:
                comparison[category] = "tie"
            elif category == "GAA":
                # Lower is better for GAA
                if team1_val < team2_val:
                    comparison[category] = "team1"
                elif team2_val < team1_val:
                    comparison[category] = "team2"
                else:
                    comparison[category] = "tie"
            else:
                # Higher is better for most categories
                if team1_val > team2_val:
                    comparison[category] = "team1"
                elif team2_val > team1_val:
                    comparison[category] = "team2"
                else:
                    comparison[category] = "tie"

        return comparison

    def calculate_category_wins(
        self, team1_stats: Dict[str, float], team2_stats: Dict[str, float]
    ) -> tuple:
        """
        Calculate category wins for head-to-head matchup.

        Args:
            team1_stats: Team 1 category stats
            team2_stats: Team 2 category stats

        Returns:
            Tuple of (team1_wins, team2_wins, ties)
        """
        comparison = self.compare_categories(team1_stats, team2_stats)

        team1_wins = sum(1 for result in comparison.values() if result == "team1")
        team2_wins = sum(1 for result in comparison.values() if result == "team2")
        ties = sum(1 for result in comparison.values() if result == "tie")

        return team1_wins, team2_wins, ties

    @staticmethod
    def _map_category_to_stat(category: str) -> str:
        """
        Map fantasy category names to stat field names.

        Args:
            category: Fantasy category

        Returns:
            Stat field name
        """
        mapping = {
            "G": "goals",
            "A": "assists",
            "PTS": "points",
            "+/-": "plus_minus",
            "PIM": "pim",
            "PPG": "ppg",        # Powerplay goals
            "PPA": "ppa",        # Powerplay assists
            "PPP": "ppp",        # Powerplay points (special handling needed)
            "SHP": "shp",        # BUG FIX (Dec 20): Was "shg" (goals only), now "shp" (goals + assists)
            "SOG": "shots",
            "FW": "faceoff_wins",
            "HIT": "hits",
            "BLK": "blocks",
            "W": "wins",
            "GAA": "gaa",
            "SV%": "save_percentage",
            "SHO": "shutouts",
            "SV": "saves",
        }

        return mapping.get(category, category.lower())
