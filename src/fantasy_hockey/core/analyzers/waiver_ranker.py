"""Waiver wire ranker - rank all available free agents by value."""

from typing import Dict, List, Optional, Tuple

from fantasy_hockey.core.analyzers.base import BaseAnalyzer
from fantasy_hockey.core.models import PlayerStats
from fantasy_hockey.core.scorers.z_score import ZScoreCalculator


class WaiverWireRanker(BaseAnalyzer):
    """Rank available free agents by multi-category value."""

    def __init__(self):
        """Initialize waiver wire ranker."""
        super().__init__("WaiverWireRanker")
        self.z_score_calc = ZScoreCalculator()

    def analyze(
        self,
        available_players: List[PlayerStats],
        league_players: List[PlayerStats],
        category_weights: Dict[str, float] = None,
        position_filter: str = None,
        min_games_played: int = 5,
        top_n: int = 50,
    ) -> List[Tuple[PlayerStats, float, Dict[str, float]]]:
        """
        Rank all available free agents by composite value.

        Args:
            available_players: List of available free agents
            league_players: All league players (for z-score context)
            category_weights: Optional weights for categories
            position_filter: Optional position to filter by (e.g., "C", "D")
            min_games_played: Minimum games played to be eligible
            top_n: Number of top players to return

        Returns:
            List of (player, composite_score, z_scores) tuples
        """
        self.log_analysis_start(
            available_count=len(available_players),
            position=position_filter,
            top_n=top_n,
        )

        # Filter by position if specified
        if position_filter:
            available_players = [
                p for p in available_players if p.position == position_filter
            ]

        # Filter by minimum games played
        eligible_players = [
            p for p in available_players if p.games_played >= min_games_played
        ]

        # Calculate z-scores for all players using PER-GAME stats
        # Ensures fair comparison regardless of games played
        all_players = league_players + eligible_players
        z_scores = self.z_score_calc.calculate_z_scores_per_game(all_players, by_position=True)

        # Calculate composite scores and rank
        rankings = []

        for player in eligible_players:
            player_z = z_scores.get(player.player_id, {})

            composite_score = self.z_score_calc.calculate_composite_score(
                player_z, category_weights
            )

            rankings.append((player, composite_score, player_z))

        # Sort by composite score (descending)
        rankings.sort(key=lambda x: x[1], reverse=True)

        # Return top N
        top_rankings = rankings[:top_n]

        self.log_analysis_complete(len(top_rankings))
        return top_rankings

    def rank_by_category(
        self,
        available_players: List[PlayerStats],
        league_players: List[PlayerStats],
        category: str,
        top_n: int = 25,
    ) -> List[Tuple[PlayerStats, float]]:
        """
        Rank free agents by a specific category.

        Args:
            available_players: Available free agents
            league_players: All league players
            category: Category to rank by (e.g., "G", "A", "SV%")
            top_n: Number of top players to return

        Returns:
            List of (player, z_score) tuples for the category
        """
        self.log_analysis_start(category=category, top_n=top_n)

        # Calculate z-scores using PER-GAME stats
        all_players = league_players + available_players
        z_scores = self.z_score_calc.calculate_z_scores_per_game(all_players, by_position=True)

        # Extract category z-scores
        category_rankings = []

        for player in available_players:
            player_z = z_scores.get(player.player_id, {})
            cat_z = player_z.get(category, 0.0)
            category_rankings.append((player, cat_z))

        # Sort by category z-score
        category_rankings.sort(key=lambda x: x[1], reverse=True)

        top_rankings = category_rankings[:top_n]

        self.log_analysis_complete(len(top_rankings))
        return top_rankings

    def find_category_specialists(
        self,
        available_players: List[PlayerStats],
        league_players: List[PlayerStats],
        categories: List[str],
        min_z_score: float = 1.0,
    ) -> Dict[str, List[Tuple[PlayerStats, float]]]:
        """
        Find specialists in specific categories.

        Args:
            available_players: Available free agents
            league_players: All league players
            categories: Categories to find specialists for
            min_z_score: Minimum z-score to qualify as specialist

        Returns:
            Dictionary mapping category to list of (player, z_score) specialists
        """
        self.log_analysis_start(categories=categories, min_z=min_z_score)

        # Calculate z-scores using PER-GAME stats
        all_players = league_players + available_players
        z_scores = self.z_score_calc.calculate_z_scores_per_game(all_players, by_position=True)

        specialists = {cat: [] for cat in categories}

        for player in available_players:
            player_z = z_scores.get(player.player_id, {})

            for category in categories:
                cat_z = player_z.get(category, 0.0)

                if cat_z >= min_z_score:
                    specialists[category].append((player, cat_z))

        # Sort each category's specialists
        for category in specialists:
            specialists[category].sort(key=lambda x: x[1], reverse=True)

        total_specialists = sum(len(s) for s in specialists.values())
        self.log_analysis_complete(total_specialists)

        return specialists

    def compare_free_agents(
        self,
        player1: PlayerStats,
        player2: PlayerStats,
        league_players: List[PlayerStats],
    ) -> Dict[str, Dict]:
        """
        Compare two free agents head-to-head.

        Args:
            player1: First player
            player2: Second player
            league_players: All league players (for context)

        Returns:
            Comparison dictionary
        """
        return self.z_score_calc.compare_players(player1, player2, league_players)

    def identify_breakout_candidates(
        self,
        available_players: List[PlayerStats],
        league_players: List[PlayerStats],
        lookback_days: int = 14,
        min_recent_games: int = 5,
    ) -> List[Tuple[PlayerStats, float, str]]:
        """
        Identify players who may be breaking out.

        Note: This is a simplified version. A full implementation would
        compare recent performance to season averages.

        Args:
            available_players: Available free agents
            league_players: All league players
            lookback_days: Days to look back for recent performance
            min_recent_games: Minimum recent games to qualify

        Returns:
            List of (player, trending_score, trend_description) tuples
        """
        # Placeholder for now - full implementation would need game log data
        self.logger.info("Breakout candidate detection not yet implemented")
        return []

    def get_position_scarcity(
        self, available_players: List[PlayerStats], position: str
    ) -> Dict[str, int]:
        """
        Analyze scarcity of quality players at a position.

        Args:
            available_players: Available free agents
            position: Position to analyze

        Returns:
            Dictionary with scarcity metrics
        """
        position_players = [p for p in available_players if p.position == position]

        return {
            "total_available": len(position_players),
            "with_games": len([p for p in position_players if p.games_played > 0]),
            "active": len([p for p in position_players if p.games_played >= 5]),
        }
