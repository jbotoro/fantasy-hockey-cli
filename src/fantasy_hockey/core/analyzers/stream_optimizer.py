"""Stream pick optimizer - find best players to stream based on schedule."""

from datetime import date, timedelta
from typing import Dict, List, Optional

from fantasy_hockey.core.analyzers.base import BaseAnalyzer
from fantasy_hockey.core.models import PlayerStats, StreamRecommendation
from fantasy_hockey.core.scorers.category_scorer import CategoryScorer
from fantasy_hockey.core.scorers.z_score import ZScoreCalculator


class StreamOptimizer(BaseAnalyzer):
    """Optimize streaming picks based on schedule and category needs."""

    def __init__(self):
        """Initialize stream optimizer."""
        super().__init__("StreamOptimizer")
        self.z_score_calc = ZScoreCalculator()
        self.category_scorer = CategoryScorer()

    def analyze(
        self,
        available_players: List[PlayerStats],
        team_roster: List[PlayerStats],
        team_schedule: Dict[int, int],  # {player_id: games_remaining}
        league_players: List[PlayerStats],
        category_needs: List[str] = None,
        days: int = 7,
        top_n: int = 10,
    ) -> List[StreamRecommendation]:
        """
        Find best streaming picks.

        Args:
            available_players: List of available free agents
            team_roster: Current team roster
            team_schedule: Games remaining for team players
            league_players: All league players (for z-score context)
            category_needs: Categories to prioritize (e.g., ["G", "A"])
            days: Number of days to look ahead
            top_n: Number of recommendations to return

        Returns:
            List of StreamRecommendation objects
        """
        self.log_analysis_start(
            available_count=len(available_players),
            days=days,
            top_n=top_n,
        )

        # Calculate z-scores for all players using PER-GAME stats
        all_players = league_players + available_players
        z_scores = self.z_score_calc.calculate_z_scores_per_game(all_players, by_position=True)

        # Identify team's category weaknesses if not provided
        if category_needs is None:
            category_needs = self._identify_team_needs(team_roster, z_scores)

        recommendations = []

        for player in available_players:
            # Get games in the streaming period
            games_in_period = team_schedule.get(player.player_id, 0)

            if games_in_period == 0:
                continue  # Skip players with no games

            # Calculate projected value
            player_z = z_scores.get(player.player_id, {})

            # Weight categories based on needs
            category_weights = self._build_category_weights(category_needs)
            composite_score = self.z_score_calc.calculate_composite_score(
                player_z, category_weights
            )

            # Bonus for more games
            games_bonus = games_in_period * 0.1
            total_value = composite_score + games_bonus

            # Calculate category-specific impacts
            category_impacts = {}
            for cat in category_needs:
                cat_z = player_z.get(cat, 0.0)
                projected_impact = cat_z * games_in_period
                category_impacts[cat] = projected_impact

            # Identify drop candidates (worst players on roster)
            drop_candidates = self._identify_drop_candidates(
                team_roster, player, z_scores
            )

            # Build reasoning
            reasoning = self._build_reasoning(
                player, games_in_period, category_impacts, composite_score
            )

            recommendation = StreamRecommendation(
                player_id=player.player_id,
                player_name=player.player_name,
                team=player.team,
                position=player.position,
                games_in_period=games_in_period,
                projected_value=total_value,
                category_impacts=category_impacts,
                drop_candidates=drop_candidates,
                reasoning=reasoning,
            )

            recommendations.append(recommendation)

        # Sort by projected value
        recommendations.sort(key=lambda x: x.projected_value, reverse=True)

        # Return top N
        top_recommendations = recommendations[:top_n]

        self.log_analysis_complete(len(top_recommendations))
        return top_recommendations

    def _identify_team_needs(
        self, team_roster: List[PlayerStats], z_scores: Dict[int, Dict[str, float]]
    ) -> List[str]:
        """Identify team's weakest categories."""
        # Calculate team's average z-scores by category
        team_z_by_category = {}
        category_counts = {}

        for player in team_roster:
            player_z = z_scores.get(player.player_id, {})
            for cat, z_value in player_z.items():
                if cat not in team_z_by_category:
                    team_z_by_category[cat] = 0.0
                    category_counts[cat] = 0
                team_z_by_category[cat] += z_value
                category_counts[cat] += 1

        # Average z-scores
        team_avg_z = {
            cat: total / category_counts.get(cat, 1)
            for cat, total in team_z_by_category.items()
        }

        # Find weakest categories (lowest z-scores)
        needs = self.z_score_calc.identify_category_needs(team_avg_z)

        # Return top 3 weakest categories
        return [cat for cat, deficit in needs[:3]]

    def _build_category_weights(self, category_needs: List[str]) -> Dict[str, float]:
        """Build weights that prioritize needed categories."""
        weights = {}

        # High weight for needed categories
        for cat in category_needs:
            weights[cat] = 2.0

        # Standard weight for other categories
        all_categories = self.z_score_calc.categories
        for cat in all_categories:
            if cat not in weights:
                weights[cat] = 1.0

        return weights

    def _identify_drop_candidates(
        self,
        team_roster: List[PlayerStats],
        target_player: PlayerStats,
        z_scores: Dict[int, Dict[str, float]],
    ) -> List[str]:
        """Identify which players could be dropped for the target player."""
        # Find players in same position(s)
        eligible_drops = []

        for roster_player in team_roster:
            # IR Enhancement - Phase 1: Never suggest dropping IR players
            # Skip players in IR or IR+ slots
            if roster_player.selected_position in ['IR', 'IR+']:
                continue

            # Check position compatibility
            if roster_player.position != target_player.position:
                continue

            # Get composite scores
            roster_z = z_scores.get(roster_player.player_id, {})
            target_z = z_scores.get(target_player.player_id, {})

            roster_composite = self.z_score_calc.calculate_composite_score(roster_z)
            target_composite = self.z_score_calc.calculate_composite_score(target_z)

            # Only suggest drops if target is better
            if target_composite > roster_composite:
                eligible_drops.append(roster_player.player_name)

        return eligible_drops[:3]  # Top 3 drop candidates

    def _build_reasoning(
        self,
        player: PlayerStats,
        games: int,
        category_impacts: Dict[str, float],
        composite_score: float,
    ) -> str:
        """Build human-readable reasoning for recommendation."""
        reasons = []

        # Games
        reasons.append(f"{games} games in period")

        # Overall value
        if composite_score > 1.0:
            reasons.append("excellent overall value")
        elif composite_score > 0.5:
            reasons.append("good overall value")
        elif composite_score > 0:
            reasons.append("above average value")

        # Category strengths
        strong_cats = [
            cat for cat, impact in category_impacts.items() if impact > 1.0
        ]
        if strong_cats:
            cats_str = ", ".join(strong_cats[:2])
            reasons.append(f"strong in {cats_str}")

        return "; ".join(reasons)

    def calculate_streaming_value(
        self,
        player: PlayerStats,
        games: int,
        z_scores: Dict[str, float],
        category_weights: Dict[str, float] = None,
    ) -> float:
        """
        Calculate total streaming value for a player.

        Args:
            player: Player stats
            games: Games in streaming period
            z_scores: Player's z-scores
            category_weights: Optional category weights

        Returns:
            Total streaming value
        """
        # Base value from weighted z-scores
        base_value = self.z_score_calc.calculate_composite_score(
            z_scores, category_weights
        )

        # Multiply by games (more games = more value)
        streaming_value = base_value * games

        # Bonus for high game count
        if games >= 4:
            streaming_value *= 1.2
        elif games >= 3:
            streaming_value *= 1.1

        return streaming_value
