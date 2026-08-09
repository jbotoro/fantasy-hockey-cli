"""Trade analyzer for evaluating trade proposals.

This module provides intelligent analysis of trade proposals, showing:
- Category-by-category impact
- Net value calculations
- Categories that flip from win to loss (or vice versa)
- Long-term schedule value considerations
"""

from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple

from fantasy_hockey.core.models import PlayerStats
from fantasy_hockey.core.scorers.z_score import ZScoreCalculator
from fantasy_hockey.core.analyzers.performance_analyzer import PerformanceAnalyzer
from fantasy_hockey.core.analyzers.multi_week_planner import MultiWeekSchedule
from fantasy_hockey.utils.logger import get_logger

logger = get_logger(__name__)


@dataclass
class CategoryImpact:
    """Impact in a single category from a trade."""

    category: str

    # Current state
    current_value: float  # Your current value
    opponent_value: float  # Opponent's value
    current_margin: float  # Positive = winning
    currently_winning: bool

    # Post-trade state
    players_out_contribution: float  # What you're giving up
    players_in_contribution: float  # What you're getting
    net_change: float  # Net change (positive = improvement)

    new_value: float  # Your new value after trade
    new_margin: float  # New margin
    new_winning: bool  # Will you win after trade?

    # Analysis
    flipped: bool  # Did this category flip?
    flip_direction: str  # "win_to_loss", "loss_to_win", or "no_change"
    importance: float  # 0-1, how important is this category?


@dataclass
class TradeEvaluation:
    """Complete trade evaluation result."""

    # Players involved
    players_out: List[PlayerStats]  # Players you're giving up
    players_in: List[PlayerStats]  # Players you're receiving

    # Overall assessment
    net_value_z_score: float  # Net value change (composite z-score)
    recommendation: str  # "ACCEPT", "CONSIDER", "REJECT"
    confidence: str  # "High", "Medium", "Low"

    # Category analysis
    category_impacts: Dict[str, CategoryImpact]
    categories_improved: List[str]
    categories_worsened: List[str]
    categories_flipped: List[str]

    # Strategic insights
    strengths_gained: List[str]  # Categories where you significantly improve
    weaknesses_created: List[str]  # Categories where you significantly worsen

    # Summary metrics
    total_categories: int
    categories_won_before: int
    categories_won_after: int
    net_categories_change: int  # Positive = winning more categories

    # Schedule-adjusted value (when schedule data is provided)
    schedule_adjusted_value: Optional[float] = None

    # Reasoning
    reasoning: List[str] = field(default_factory=list)


class TradeAnalyzer:
    """Analyzer for evaluating trade proposals."""

    def __init__(
        self,
        performance_analyzer: Optional[PerformanceAnalyzer] = None,
        playoff_mode: bool = False,
    ):
        """Initialize trade analyzer.

        Args:
            performance_analyzer: Optional pre-configured performance analyzer.
            playoff_mode: When True, collapses evaluation to current week only.
        """
        self.z_score_calc = ZScoreCalculator()
        self.playoff_mode = playoff_mode
        self.performance_analyzer = performance_analyzer or PerformanceAnalyzer(
            playoff_mode=playoff_mode
        )

    # Each successive week is 15% more important (later = closer to playoffs)
    WEEK_IMPORTANCE_DECAY = 1.15

    def evaluate_trade(
        self,
        players_out: List[PlayerStats],
        players_in: List[PlayerStats],
        your_roster: List[PlayerStats],
        opponent_roster: Optional[List[PlayerStats]] = None,
        league_players: Optional[List[PlayerStats]] = None,
        categories: Optional[List[str]] = None,
        weeks_remaining: int = 10,
        schedule_data: Optional[MultiWeekSchedule] = None,
    ) -> TradeEvaluation:
        """
        Evaluate a trade proposal.

        Args:
            players_out: Players you're giving up
            players_in: Players you're receiving
            your_roster: Your current roster
            opponent_roster: Opponent's roster (for category standings)
            league_players: All league players (for z-score context)
            categories: Categories to analyze
            weeks_remaining: Weeks remaining in season (for projections)

        Returns:
            Complete trade evaluation
        """
        logger.info(
            f"Evaluating trade: Giving {len(players_out)} players, "
            f"Receiving {len(players_in)} players"
        )

        # Playoff mode: collapse evaluation to this week only
        if self.playoff_mode:
            weeks_remaining = 1
            logger.info("PLAYOFF MODE: evaluation horizon collapsed to 1 week")

        # Default categories if not provided
        if categories is None:
            categories = ["G", "A", "PTS", "PPP", "SOG", "HIT", "BLK"]

        # Calculate z-scores for all players
        all_players = players_out + players_in + your_roster
        if league_players:
            all_players = list(set(all_players + league_players))

        z_scores = self.z_score_calc.calculate_z_scores(
            all_players,
            by_position=True
        )

        # Calculate per-game z-scores for rate-based analysis
        per_game_z_scores = self.z_score_calc.calculate_z_scores_per_game(
            all_players,
            by_position=True
        )

        # Calculate category impacts
        category_impacts = self._calculate_category_impacts(
            players_out=players_out,
            players_in=players_in,
            your_roster=your_roster,
            opponent_roster=opponent_roster,
            z_scores=per_game_z_scores,
            categories=categories,
            weeks_remaining=weeks_remaining
        )

        # Calculate net value change
        net_value_z_score = self._calculate_net_value(
            players_out=players_out,
            players_in=players_in,
            z_scores=z_scores
        )

        # Analyze category changes
        categories_improved = []
        categories_worsened = []
        categories_flipped = []

        for category, impact in category_impacts.items():
            if impact.flipped:
                categories_flipped.append(category)

            if impact.net_change > 0.1:
                categories_improved.append(category)
            elif impact.net_change < -0.1:
                categories_worsened.append(category)

        # Count categories won
        categories_won_before = sum(
            1 for imp in category_impacts.values() if imp.currently_winning
        )
        categories_won_after = sum(
            1 for imp in category_impacts.values() if imp.new_winning
        )
        net_categories_change = categories_won_after - categories_won_before

        # Identify strengths and weaknesses
        strengths_gained = [
            cat for cat, imp in category_impacts.items()
            if imp.net_change > 0.5  # Significant improvement
        ]
        weaknesses_created = [
            cat for cat, imp in category_impacts.items()
            if imp.net_change < -0.5  # Significant decline
        ]

        # Make recommendation
        recommendation, confidence = self._make_recommendation(
            net_value_z_score=net_value_z_score,
            net_categories_change=net_categories_change,
            categories_flipped=categories_flipped,
            strengths_gained=strengths_gained,
            weaknesses_created=weaknesses_created
        )

        # Calculate schedule-adjusted value if schedule data provided
        schedule_adjusted_value = None
        if schedule_data:
            schedule_adjusted_value = self._calculate_schedule_adjusted_value(
                players_out=players_out,
                players_in=players_in,
                z_scores=per_game_z_scores,
                categories=categories,
                schedule=schedule_data,
            )

        # Build reasoning
        reasoning = self._build_reasoning(
            players_out=players_out,
            players_in=players_in,
            net_value_z_score=net_value_z_score,
            net_categories_change=net_categories_change,
            categories_improved=categories_improved,
            categories_worsened=categories_worsened,
            categories_flipped=categories_flipped,
            recommendation=recommendation
        )

        if schedule_adjusted_value is not None:
            if self.playoff_mode:
                reasoning.append(
                    f"Schedule-adjusted value: {schedule_adjusted_value:+.2f} "
                    f"(playoff mode: this week only)"
                )
            else:
                reasoning.append(
                    f"Schedule-adjusted value: {schedule_adjusted_value:+.2f} "
                    f"(weights later weeks higher)"
                )

        if self.playoff_mode:
            reasoning.insert(0, "PLAYOFF MODE: Evaluated for this week's impact only")

        return TradeEvaluation(
            players_out=players_out,
            players_in=players_in,
            net_value_z_score=net_value_z_score,
            recommendation=recommendation,
            confidence=confidence,
            category_impacts=category_impacts,
            categories_improved=categories_improved,
            categories_worsened=categories_worsened,
            categories_flipped=categories_flipped,
            strengths_gained=strengths_gained,
            weaknesses_created=weaknesses_created,
            total_categories=len(categories),
            categories_won_before=categories_won_before,
            categories_won_after=categories_won_after,
            net_categories_change=net_categories_change,
            schedule_adjusted_value=schedule_adjusted_value,
            reasoning=reasoning
        )

    def _calculate_category_impacts(
        self,
        players_out: List[PlayerStats],
        players_in: List[PlayerStats],
        your_roster: List[PlayerStats],
        opponent_roster: Optional[List[PlayerStats]],
        z_scores: Dict[int, Dict[str, float]],
        categories: List[str],
        weeks_remaining: int
    ) -> Dict[str, CategoryImpact]:
        """Calculate impact in each category."""
        impacts = {}

        for category in categories:
            # Calculate current team value
            current_value = self._calculate_team_category_value(
                your_roster, category, z_scores, weeks_remaining
            )

            # Calculate opponent value (if available)
            if opponent_roster:
                opponent_value = self._calculate_team_category_value(
                    opponent_roster, category, z_scores, weeks_remaining
                )
            else:
                opponent_value = 0.0

            current_margin = current_value - opponent_value
            currently_winning = current_margin > 0

            # Calculate contribution from players out
            players_out_contribution = self._calculate_players_contribution(
                players_out, category, z_scores, weeks_remaining
            )

            # Calculate contribution from players in
            players_in_contribution = self._calculate_players_contribution(
                players_in, category, z_scores, weeks_remaining
            )

            # Calculate net change
            net_change = players_in_contribution - players_out_contribution

            # Calculate new state
            new_value = current_value + net_change
            new_margin = new_value - opponent_value
            new_winning = new_margin > 0

            # Check if flipped
            flipped = currently_winning != new_winning
            if flipped:
                flip_direction = "win_to_loss" if currently_winning else "loss_to_win"
            else:
                flip_direction = "no_change"

            # Estimate importance (categories you're losing are more important)
            if not currently_winning:
                importance = 1.0
            elif abs(current_margin) < 5.0:  # Close race
                importance = 0.7
            else:
                importance = 0.3

            impacts[category] = CategoryImpact(
                category=category,
                current_value=current_value,
                opponent_value=opponent_value,
                current_margin=current_margin,
                currently_winning=currently_winning,
                players_out_contribution=players_out_contribution,
                players_in_contribution=players_in_contribution,
                net_change=net_change,
                new_value=new_value,
                new_margin=new_margin,
                new_winning=new_winning,
                flipped=flipped,
                flip_direction=flip_direction,
                importance=importance
            )

        return impacts

    def _calculate_team_category_value(
        self,
        roster: List[PlayerStats],
        category: str,
        z_scores: Dict[int, Dict[str, float]],
        weeks_remaining: int
    ) -> float:
        """Calculate team's projected value in a category."""
        total_value = 0.0

        for player in roster:
            player_z = z_scores.get(player.player_id, {})
            category_z = player_z.get(category, 0.0)

            # Project over remaining weeks (assuming consistent performance)
            projected_value = category_z * weeks_remaining
            total_value += projected_value

        return total_value

    def _calculate_players_contribution(
        self,
        players: List[PlayerStats],
        category: str,
        z_scores: Dict[int, Dict[str, float]],
        weeks_remaining: int
    ) -> float:
        """Calculate contribution from a list of players."""
        total_contribution = 0.0

        for player in players:
            player_z = z_scores.get(player.player_id, {})
            category_z = player_z.get(category, 0.0)

            # Project over remaining weeks
            projected_value = category_z * weeks_remaining
            total_contribution += projected_value

        return total_contribution

    def _calculate_schedule_adjusted_value(
        self,
        players_out: List[PlayerStats],
        players_in: List[PlayerStats],
        z_scores: Dict[int, Dict[str, float]],
        categories: List[str],
        schedule: MultiWeekSchedule,
    ) -> float:
        """
        Calculate net trade value weighted by per-week game counts.

        Later weeks are weighted higher (closer to playoffs). Players on
        teams with more games in playoff weeks are valued more.

        Args:
            players_out: Players being traded away
            players_in: Players being received
            z_scores: Per-game z-scores by player
            categories: Categories to evaluate
            schedule: Multi-week schedule with per-team game counts

        Returns:
            Schedule-adjusted net value (positive = favorable trade)
        """
        total_in = 0.0
        total_out = 0.0

        for category in categories:
            contrib_in = self._calculate_schedule_weighted_contribution(
                players_in, category, z_scores, schedule
            )
            contrib_out = self._calculate_schedule_weighted_contribution(
                players_out, category, z_scores, schedule
            )
            total_in += contrib_in
            total_out += contrib_out

        return total_in - total_out

    def _calculate_schedule_weighted_contribution(
        self,
        players: List[PlayerStats],
        category: str,
        z_scores: Dict[int, Dict[str, float]],
        schedule: MultiWeekSchedule,
    ) -> float:
        """
        Calculate a player group's contribution weighted by schedule.

        For each week, multiplies per-game z-score by the number of games
        that player's team has, then applies a week importance weight
        that increases for later weeks.

        Args:
            players: Players to evaluate
            category: Category to calculate
            z_scores: Per-game z-scores by player
            schedule: Multi-week schedule data

        Returns:
            Schedule-weighted contribution value
        """
        total = 0.0

        for player in players:
            player_z = z_scores.get(player.player_id, {})
            category_z = player_z.get(category, 0.0)
            team = player.team

            for week_idx, week in enumerate(schedule.weeks):
                games = week.team_games.get(team, 0)
                week_weight = self.WEEK_IMPORTANCE_DECAY ** week_idx
                total += category_z * games * week_weight

        return total

    def _calculate_net_value(
        self,
        players_out: List[PlayerStats],
        players_in: List[PlayerStats],
        z_scores: Dict[int, Dict[str, float]]
    ) -> float:
        """Calculate overall net value change (composite z-score)."""
        # Calculate total value out
        value_out = 0.0
        for player in players_out:
            player_z = z_scores.get(player.player_id, {})
            composite_z = self.z_score_calc.calculate_composite_score(player_z)
            value_out += composite_z

        # Calculate total value in
        value_in = 0.0
        for player in players_in:
            player_z = z_scores.get(player.player_id, {})
            composite_z = self.z_score_calc.calculate_composite_score(player_z)
            value_in += composite_z

        # Net change
        net_value = value_in - value_out

        return net_value

    def _make_recommendation(
        self,
        net_value_z_score: float,
        net_categories_change: int,
        categories_flipped: List[str],
        strengths_gained: List[str],
        weaknesses_created: List[str]
    ) -> Tuple[str, str]:
        """
        Make a recommendation based on trade analysis.

        Returns:
            Tuple of (recommendation, confidence)
        """
        # Start with value-based assessment
        if net_value_z_score > 1.0:
            # Significant value gain
            base_recommendation = "ACCEPT"
            confidence = "High"
        elif net_value_z_score > 0.3:
            # Moderate value gain
            base_recommendation = "ACCEPT"
            confidence = "Medium"
        elif net_value_z_score > -0.3:
            # Roughly even
            base_recommendation = "CONSIDER"
            confidence = "Low"
        elif net_value_z_score > -1.0:
            # Moderate value loss
            base_recommendation = "REJECT"
            confidence = "Medium"
        else:
            # Significant value loss
            base_recommendation = "REJECT"
            confidence = "High"

        # Adjust based on category changes
        if net_categories_change >= 2:
            # Winning 2+ more categories
            if base_recommendation == "REJECT":
                base_recommendation = "CONSIDER"
                confidence = "Low"
            elif base_recommendation == "CONSIDER":
                base_recommendation = "ACCEPT"
                confidence = "Medium"
        elif net_categories_change <= -2:
            # Losing 2+ categories
            if base_recommendation == "ACCEPT":
                base_recommendation = "CONSIDER"
                confidence = "Low"
            elif base_recommendation == "CONSIDER":
                base_recommendation = "REJECT"
                confidence = "Medium"

        # Warn about creating major weaknesses
        if len(weaknesses_created) >= 2:
            confidence = "Low"
            if base_recommendation == "ACCEPT":
                base_recommendation = "CONSIDER"

        return base_recommendation, confidence

    def _build_reasoning(
        self,
        players_out: List[PlayerStats],
        players_in: List[PlayerStats],
        net_value_z_score: float,
        net_categories_change: int,
        categories_improved: List[str],
        categories_worsened: List[str],
        categories_flipped: List[str],
        recommendation: str
    ) -> List[str]:
        """Build human-readable reasoning for the recommendation."""
        reasoning = []

        # Trade summary
        out_names = ", ".join([p.player_name for p in players_out])
        in_names = ", ".join([p.player_name for p in players_in])
        reasoning.append(f"Trading away: {out_names}")
        reasoning.append(f"Receiving: {in_names}")

        # Value assessment
        if net_value_z_score > 0.5:
            reasoning.append(f"✅ Net value gain: +{net_value_z_score:.2f} (Good value)")
        elif net_value_z_score > 0:
            reasoning.append(f"➡️ Small value gain: +{net_value_z_score:.2f}")
        elif net_value_z_score > -0.5:
            reasoning.append(f"➡️ Small value loss: {net_value_z_score:.2f}")
        else:
            reasoning.append(f"⚠️ Net value loss: {net_value_z_score:.2f} (Bad value)")

        # Category impact
        if net_categories_change > 0:
            reasoning.append(
                f"📈 Win {net_categories_change} more categor{'y' if net_categories_change == 1 else 'ies'}"
            )
        elif net_categories_change < 0:
            reasoning.append(
                f"📉 Lose {abs(net_categories_change)} categor{'y' if abs(net_categories_change) == 1 else 'ies'}"
            )

        # Category flips
        if categories_flipped:
            reasoning.append(f"🔄 Categories flipped: {', '.join(categories_flipped)}")

        # Improvements
        if categories_improved:
            top_improvements = categories_improved[:3]
            reasoning.append(f"💪 Improve in: {', '.join(top_improvements)}")

        # Declines
        if categories_worsened:
            top_declines = categories_worsened[:3]
            reasoning.append(f"⚠️ Decline in: {', '.join(top_declines)}")

        # Final recommendation
        if recommendation == "ACCEPT":
            reasoning.append("✅ RECOMMENDATION: Accept this trade")
        elif recommendation == "REJECT":
            reasoning.append("❌ RECOMMENDATION: Reject this trade")
        else:
            reasoning.append("🤔 RECOMMENDATION: Consider carefully - trade is close")

        return reasoning
