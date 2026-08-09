"""Z-score calculation engine for player evaluation."""

from typing import Dict, List

import numpy as np
import pandas as pd

from fantasy_hockey.config.constants import (
    GOALIE_CATEGORIES,
    GOALIE_CATEGORY_SET,
    SKATER_CATEGORIES,
    SKATER_CATEGORY_SET,
    COUNTING_STATS,
    RATE_STATS,
    INVERTED_STATS,
)
from fantasy_hockey.core.models import PlayerStats
from fantasy_hockey.utils.logger import get_logger

logger = get_logger(__name__)


class ZScoreCalculator:
    """Calculate z-scores for player statistics across categories."""

    def __init__(self, categories: List[str] = None):
        """
        Initialize z-score calculator.

        Args:
            categories: List of stat categories to score (default: all standard categories)
        """
        self.categories = categories or (SKATER_CATEGORIES + GOALIE_CATEGORIES)

    def calculate_z_scores(
        self, players: List[PlayerStats], by_position: bool = True
    ) -> Dict[int, Dict[str, float]]:
        """
        Calculate z-scores for all players across all categories.

        Args:
            players: List of PlayerStats objects
            by_position: Calculate z-scores within position groups (recommended)

        Returns:
            Dictionary mapping player_id to category z-scores
                {player_id: {category: z_score, ...}}
        """
        if not players:
            logger.warning("No players provided for z-score calculation")
            return {}

        # Convert to DataFrame for easier calculation
        df = pd.DataFrame([p.to_dict() for p in players])

        if by_position:
            return self._calculate_z_scores_by_position(df)
        else:
            return self._calculate_z_scores_all(df)

    def calculate_z_scores_per_game(
        self, players: List[PlayerStats], by_position: bool = True
    ) -> Dict[int, Dict[str, float]]:
        """
        Calculate z-scores using per-game averages instead of season totals.

        This is better for IR players who have limited games but are still high quality.

        Args:
            players: List of PlayerStats objects
            by_position: Calculate z-scores within position groups (recommended)

        Returns:
            Dictionary mapping player_id to category z-scores
                {player_id: {category: z_score, ...}}
        """
        if not players:
            logger.warning("No players provided for z-score calculation")
            return {}

        # Convert to per-game stats
        per_game_dicts = []
        for p in players:
            if p.games_played == 0:
                continue  # Skip players with no games

            pg_dict = p.to_dict()

            # Convert counting stats to per-game, but leave rate stats as-is
            # Map each category to its stat field name
            for category in COUNTING_STATS:
                stat_field = self._map_category_to_stat(category)

                if stat_field in pg_dict and pg_dict[stat_field] is not None:
                    pg_dict[stat_field] = pg_dict[stat_field] / p.games_played

            # Rate stats (SV%, GAA, +/-) are already per-game/percentage stats - leave as-is
            # This is now handled automatically by checking against RATE_STATS constant

            per_game_dicts.append(pg_dict)

        if not per_game_dicts:
            logger.warning("No players with games played for per-game z-score calculation")
            return {}

        df = pd.DataFrame(per_game_dicts)

        if by_position:
            return self._calculate_z_scores_by_position(df)
        else:
            return self._calculate_z_scores_all(df)

    def _calculate_z_scores_by_position(
        self, df: pd.DataFrame
    ) -> Dict[int, Dict[str, float]]:
        """Calculate z-scores separately for skaters and goalies."""
        results = {}

        # Split into skaters and goalies
        skaters_df = df[df["position"] != "G"].copy()
        goalies_df = df[df["position"] == "G"].copy()

        # Split configured categories into skater/goalie groups by membership
        # (ADR-0002: self.categories carries the league's actual category list)
        if not skaters_df.empty:
            skater_categories = [
                c for c in self.categories
                if c in SKATER_CATEGORY_SET
                and self._map_category_to_stat(c) in skaters_df.columns
            ]
            skater_scores = self._calculate_group_z_scores(skaters_df, skater_categories)
            results.update(skater_scores)

        if not goalies_df.empty:
            goalie_categories = [
                c for c in self.categories
                if c in GOALIE_CATEGORY_SET
                and self._map_category_to_stat(c) in goalies_df.columns
            ]
            goalie_scores = self._calculate_group_z_scores(goalies_df, goalie_categories)
            results.update(goalie_scores)

        return results

    def _calculate_z_scores_all(self, df: pd.DataFrame) -> Dict[int, Dict[str, float]]:
        """Calculate z-scores across all players (not position-specific)."""
        return self._calculate_group_z_scores(df, self.categories)

    def _calculate_group_z_scores(
        self, df: pd.DataFrame, categories: List[str]
    ) -> Dict[int, Dict[str, float]]:
        """Calculate z-scores for a group of players."""
        results = {}

        for _, row in df.iterrows():
            player_id = row["player_id"]
            z_scores = {}

            for category in categories:
                stat_name = self._map_category_to_stat(category)

                if stat_name not in df.columns:
                    z_scores[category] = 0.0
                    continue

                # Get stat values for all players in group
                values = df[stat_name].dropna()

                if len(values) < 2:
                    z_scores[category] = 0.0
                    continue

                player_value = row[stat_name]
                if pd.isna(player_value):
                    z_scores[category] = 0.0
                    continue

                # Calculate z-score
                mean = values.mean()
                std = values.std()

                if std == 0:
                    z_scores[category] = 0.0
                else:
                    # For categories where lower is better (GAA), invert the z-score
                    if category in INVERTED_STATS:
                        z_scores[category] = -(player_value - mean) / std
                    else:
                        z_scores[category] = (player_value - mean) / std

            results[player_id] = z_scores

        return results

    def calculate_composite_score(
        self, z_scores: Dict[str, float], category_weights: Dict[str, float] = None
    ) -> float:
        """
        Calculate a composite score from category z-scores.

        Args:
            z_scores: Dictionary of category z-scores
            category_weights: Optional weights for each category (default: equal weights)

        Returns:
            Weighted composite score
        """
        if not z_scores:
            return 0.0

        if category_weights is None:
            # Equal weights
            return sum(z_scores.values()) / len(z_scores)
        else:
            # Weighted average
            weighted_sum = sum(
                z_scores.get(cat, 0.0) * weight
                for cat, weight in category_weights.items()
            )
            total_weight = sum(category_weights.values())

            return weighted_sum / total_weight if total_weight > 0 else 0.0

    def rank_players(
        self,
        z_scores: Dict[int, Dict[str, float]],
        category_weights: Dict[str, float] = None,
    ) -> List[tuple]:
        """
        Rank players by composite z-score.

        Args:
            z_scores: Z-scores for all players
            category_weights: Optional category weights

        Returns:
            List of (player_id, composite_score) tuples, sorted descending
        """
        rankings = []

        for player_id, player_z_scores in z_scores.items():
            composite = self.calculate_composite_score(player_z_scores, category_weights)
            rankings.append((player_id, composite))

        # Sort by composite score (descending)
        rankings.sort(key=lambda x: x[1], reverse=True)

        return rankings

    def compare_players(
        self,
        player1_stats: PlayerStats,
        player2_stats: PlayerStats,
        league_players: List[PlayerStats],
    ) -> Dict[str, Dict]:
        """
        Compare two players across all categories.

        Args:
            player1_stats: First player's stats
            player2_stats: Second player's stats
            league_players: All league players for context

        Returns:
            Comparison dictionary with z-scores and differences
        """
        # Calculate z-scores for all players
        all_z_scores = self.calculate_z_scores(league_players, by_position=True)

        player1_z = all_z_scores.get(player1_stats.player_id, {})
        player2_z = all_z_scores.get(player2_stats.player_id, {})

        comparison = {}

        for category in self.categories:
            z1 = player1_z.get(category, 0.0)
            z2 = player2_z.get(category, 0.0)

            comparison[category] = {
                "player1_z": z1,
                "player2_z": z2,
                "difference": z1 - z2,
                "advantage": (
                    player1_stats.player_name if z1 > z2 else player2_stats.player_name
                ),
            }

        return comparison

    @staticmethod
    def _map_category_to_stat(category: str) -> str:
        """
        Map fantasy category names to stat field names.

        Args:
            category: Fantasy category (e.g., "G", "A", "PPP")

        Returns:
            Stat field name
        """
        mapping = {
            "G": "goals",
            "A": "assists",
            "PTS": "points",
            "+/-": "plus_minus",
            "PIM": "pim",
            "PPG": "ppg",
            "PPA": "ppa",
            "PPP": "ppp",  # Composite: ppg + ppa
            "SHG": "shg",
            "SHA": "sha",
            "SHP": "shp",  # Composite: shg + sha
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

    def identify_category_needs(
        self,
        team_z_scores: Dict[str, float],
        league_avg_z_scores: Dict[str, float] = None,
    ) -> List[tuple]:
        """
        Identify which categories a team needs to improve.

        Args:
            team_z_scores: Team's average z-scores by category
            league_avg_z_scores: League average (default: 0.0 for all)

        Returns:
            List of (category, deficit) tuples, sorted by largest deficit
        """
        if league_avg_z_scores is None:
            league_avg_z_scores = {cat: 0.0 for cat in team_z_scores.keys()}

        deficits = []

        for category, team_z in team_z_scores.items():
            league_z = league_avg_z_scores.get(category, 0.0)
            deficit = league_z - team_z
            deficits.append((category, deficit))

        # Sort by largest deficit
        deficits.sort(key=lambda x: x[1], reverse=True)

        return deficits
