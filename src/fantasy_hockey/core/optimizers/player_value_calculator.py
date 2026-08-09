"""
Player value calculation for lineup optimization.

Values players based on:
1. Base production (per-game stats)
2. Category priorities (matchup context)
3. Schedule (games today)
4. Recent form
5. Risk adjustment (variance-aware valuation per matchup state)
"""

from typing import Dict, List, Optional

from fantasy_hockey.core.models import PlayerStats, MatchupContext
from fantasy_hockey.core.scorers.z_score import ZScoreCalculator
from fantasy_hockey.utils.logger import get_logger

logger = get_logger(__name__)


class PlayerValueCalculator:
    """
    Calculate expected value for players in lineup context.

    The value calculator determines how valuable each player is for a specific
    day, taking into account:
    - Whether they're playing today
    - Their recent performance
    - Current matchup needs (category priorities)

    Example:
        >>> calculator = PlayerValueCalculator()
        >>> values = calculator.calculate_values(
        ...     roster=my_roster,
        ...     todays_games={1001: True, 1002: False, ...},
        ...     matchup_context=context
        ... )
        >>> # values = {1001: 2.5, 1002: 0.0, ...}
    """

    # Categories by position
    SKATER_CATEGORIES = [
        "G",
        "A",
        "PTS",
        "+/-",
        "PIM",
        "PPG",
        "PPA",
        "PPP",
        "SOG",
        "FW",
        "HIT",
        "BLK",
    ]
    GOALIE_CATEGORIES = ["W", "SV", "SV%", "SHO"]

    def __init__(self):
        self.z_score_calc = ZScoreCalculator()
        self.logger = get_logger(self.__class__.__name__)

    def calculate_values(
        self,
        roster: List[PlayerStats],
        todays_games: Dict[int, bool],
        matchup_context: Optional[MatchupContext] = None,
        league_players: Optional[List[PlayerStats]] = None,
        variance_data: Optional[Dict[int, Dict[str, float]]] = None,
    ) -> Dict[int, float]:
        """
        Calculate expected value for each player.

        Args:
            roster: All players on roster
            todays_games: Which players have games today (player_id -> has_game)
            matchup_context: Current matchup situation (optional)
            league_players: All players in league for z-score calculation
            variance_data: Per-player category variance from PlayerPerformanceProfile
                (player_id -> {category: variance}). Used for risk-adjusted valuation.

        Returns:
            Dict mapping player_id -> expected value

        Notes:
            - Players not playing today get value = 0.0
            - Injured players get value = -9999 (can't be in active lineup)
            - Value weighted by matchup context if provided
            - Variance adjusts value per category when matchup context present
        """
        self.logger.info(f"Calculating values for {len(roster)} players")

        values = {}

        # Calculate z-scores if we have league context
        z_scores = {}
        if league_players:
            self.logger.info("Calculating z-scores from league data...")
            z_scores = self.z_score_calc.calculate_z_scores(league_players)

        for player in roster:
            # Players not playing today have 0 value
            if not todays_games.get(player.player_id, False):
                values[player.player_id] = 0.0
                continue

            # IR players can't be in active lineup
            if player.is_injured:
                values[player.player_id] = -9999
                continue

            player_variance = (
                variance_data.get(player.player_id) if variance_data else None
            )

            # Calculate value based on context
            if matchup_context:
                value = self._calculate_contextual_value(
                    player,
                    z_scores.get(player.player_id, {}),
                    matchup_context,
                    player_variance,
                )
            else:
                value = self._calculate_base_value(
                    player, z_scores.get(player.player_id, {})
                )

            values[player.player_id] = value

        # Log value distribution
        playing_values = [v for v in values.values() if v > 0]
        if playing_values:
            avg_value = sum(playing_values) / len(playing_values)
            max_value = max(playing_values)
            self.logger.info(
                f"Values calculated: avg={avg_value:.2f}, max={max_value:.2f}"
            )

        return values

    def _calculate_base_value(
        self, player: PlayerStats, player_z_scores: Dict[str, float]
    ) -> float:
        """
        Calculate base value (no matchup context).

        Uses composite z-score across all categories.

        Args:
            player: Player to value
            player_z_scores: Pre-calculated z-scores for this player

        Returns:
            Base value (composite z-score)
        """
        if not player_z_scores:
            # No z-scores available, use simple heuristic
            return self._calculate_simple_value(player)

        # Average z-score across relevant categories
        relevant_categories = (
            self.GOALIE_CATEGORIES if player.position == "G" else self.SKATER_CATEGORIES
        )

        z_values = [player_z_scores.get(cat, 0.0) for cat in relevant_categories]

        return sum(z_values) / len(z_values) if z_values else 0.0

    def _calculate_contextual_value(
        self,
        player: PlayerStats,
        player_z_scores: Dict[str, float],
        context: MatchupContext,
        variance_by_category: Optional[Dict[str, float]] = None,
    ) -> float:
        """
        Calculate value weighted by matchup context and risk profile.

        Priorities:
        - 3x weight for losing categories (need stats urgently)
        - 2x weight for close categories (swing categories)
        - 0.5x weight for winning categories (already ahead)

        Risk adjustment (when variance data available):
        - Winning categories: penalize high variance (protect the lead)
        - Losing categories: boost high variance (need upside)
        - Close categories: no variance adjustment

        Args:
            player: Player to value
            player_z_scores: Pre-calculated z-scores
            context: Matchup situation
            variance_by_category: Per-category variance from performance profile

        Returns:
            Context-weighted, risk-adjusted value
        """
        if not player_z_scores:
            return self._calculate_simple_value(player)

        weighted_value = 0.0
        total_weight = 0.0

        stat_categories = self._get_player_categories(player)

        # Shared marginal-value system (H.2) — same table the waiver analyzer
        # uses, so lineup and pickup decisions value categories identically.
        # Unlisted categories get standard weight 1.0.
        marginals = context.marginal_values()

        for category in stat_categories:
            z_score = player_z_scores.get(category, 0.0)
            weight = marginals.get(category, 1.0)

            if variance_by_category and category in variance_by_category:
                z_score = self._apply_variance_adjustment(
                    z_score, category, variance_by_category[category], context
                )

            weighted_value += z_score * weight
            total_weight += weight

        return weighted_value / total_weight if total_weight > 0 else 0.0

    def _apply_variance_adjustment(
        self,
        z_score: float,
        category: str,
        variance: float,
        context: MatchupContext,
    ) -> float:
        """
        Adjust a player's z-score based on variance and matchup state.

        - Winning: multiply by 1/(1+variance) to favor consistency
        - Losing: multiply by (1+variance) to favor upside
        - Close: no adjustment

        Args:
            z_score: Raw z-score for this category
            category: Category name
            variance: Category variance (coefficient of variation)
            context: Matchup situation

        Returns:
            Risk-adjusted z-score
        """
        if category in context.winning_categories:
            return z_score / (1.0 + variance)
        elif category in context.losing_categories:
            return z_score * (1.0 + variance)
        return z_score

    def _calculate_simple_value(self, player: PlayerStats) -> float:
        """
        Simple heuristic when no z-scores available.

        Uses per-game averages with category weights.

        Args:
            player: Player to value

        Returns:
            Simple heuristic value
        """
        if player.position == "G":
            # Goalies: value wins and save percentage
            wins_per_game = (
                player.wins / player.games_played if player.games_played > 0 else 0
            )
            save_pct = player.save_percentage or 0.0

            return wins_per_game * 0.5 + save_pct * 10
        else:
            # Skaters: value points and peripherals
            if player.games_played == 0:
                return 0.0

            goals_pg = player.goals / player.games_played
            assists_pg = player.assists / player.games_played
            hits_pg = player.hits / player.games_played
            blocks_pg = player.blocks / player.games_played

            return (
                goals_pg * 1.0
                + assists_pg * 0.8
                + hits_pg * 0.1
                + blocks_pg * 0.1
            )

    def _get_player_categories(self, player: PlayerStats) -> List[str]:
        """
        Get list of categories a player contributes to.

        Args:
            player: Player

        Returns:
            List of category names
        """
        if player.position == "G":
            return self.GOALIE_CATEGORIES
        else:
            return self.SKATER_CATEGORIES

    def predict_todays_stats(
        self, player: PlayerStats, has_game: bool
    ) -> Dict[str, float]:
        """
        Predict player's stat line for today.

        Uses simple per-game averages from season stats.

        Args:
            player: Player to project
            has_game: Whether player has a game today

        Returns:
            Dict mapping category -> expected stat
        """
        if not has_game:
            # No game = no stats
            categories = self._get_player_categories(player)
            return {cat: 0.0 for cat in categories}

        # Simple projection: use per-game averages
        games_played = max(player.games_played, 1)  # Avoid division by zero

        if player.position == "G":
            # Goalie projections
            return {
                "W": player.wins / games_played,
                "SV": (
                    (player.save_percentage * 30) if player.save_percentage else 20
                ),  # ~30 shots avg
                "SV%": player.save_percentage or 0.0,
                "SHO": player.shutouts / games_played,
            }
        else:
            # Skater projections
            return {
                "G": player.goals / games_played,
                "A": player.assists / games_played,
                "PTS": player.points / games_played,
                "+/-": player.plus_minus / games_played,
                "PIM": player.pim / games_played,
                "PPG": player.ppg / games_played,
                "PPA": player.ppa / games_played,
                "PPP": (player.ppg + player.ppa) / games_played,
                "SOG": player.shots / games_played,
                "FW": player.faceoff_wins / games_played,
                "HIT": player.hits / games_played,
                "BLK": player.blocks / games_played,
            }
