"""Advanced performance analysis with recent trends and consistency tracking."""

from typing import Dict, List, Optional, Tuple

import numpy as np

from fantasy_hockey.config.constants import (
    GSAX_MIN_GAMES,
    GSAX_SV_PCT_CEILING,
    GSAX_SV_PCT_FLOOR,
    LEAGUE_AVG_SV_PCT,
    PLAYOFF_MAX_RECENT_WEIGHT,
    PLAYOFF_MIN_SAMPLE_SIZE,
    RATE_STATS,
    XG_BLEND_ACTUAL_WEIGHT,
    XG_BLEND_XG_WEIGHT,
)
from fantasy_hockey.core.analyzers.performance_models import PlayerPerformanceProfile
from fantasy_hockey.core.analyzers.trend_analyzer import TrendAnalyzerMixin
from fantasy_hockey.core.models import PlayerStats
from fantasy_hockey.utils.logger import get_logger

logger = get_logger(__name__)

# Re-export PlayerPerformanceProfile for backward compatibility
__all__ = ["PerformanceAnalyzer", "PlayerPerformanceProfile"]


class PerformanceAnalyzer(TrendAnalyzerMixin):
    """Analyze player performance with recent trends, consistency, and projections."""

    # Weighting for different time periods (legacy static weights - now replaced with adaptive)
    RECENT_WEIGHT = 0.50  # Last 3 weeks (fallback if no games)
    SEASON_WEIGHT = 0.50  # Season average (fallback if no games)

    # Adaptive weighting parameters
    MIN_SAMPLE_SIZE = 10  # Minimum games for recent to dominate (Bayesian prior)
    MAX_RECENT_WEIGHT = 0.70  # Cap recent weight at 70% (prevent over-fitting to small samples)

    # Recency decay weights (within the recent period)
    # Week 1 (most recent) weighted highest, older weeks decay
    RECENCY_DECAY_WEIGHTS = [0.50, 0.30, 0.20]  # Week 1, Week 2, Week 3

    # Exponential decay parameters (Step 2.1: Advanced Trend Detection)
    EXPONENTIAL_HALF_LIFE = 7.0  # Games until weight decays to 50%
    USE_EXPONENTIAL_DECAY = False  # Toggle between fixed and exponential weights

    # Sample size confidence thresholds
    LOW_CONFIDENCE_THRESHOLD = 5    # < 5 recent games = low confidence
    MEDIUM_CONFIDENCE_THRESHOLD = 10  # 5-10 recent games = medium confidence
    # > 10 recent games = high confidence

    # Thresholds
    HOT_STREAK_THRESHOLD = 0.15  # 15% better than season average
    COLD_STREAK_THRESHOLD = -0.15  # 15% worse than season average
    HIGH_CONSISTENCY_THRESHOLD = 0.7  # Low variance = high consistency

    # Trend direction thresholds (Step 2.1.2)
    ACCELERATING_THRESHOLD = 0.10  # 10% improvement week-over-week
    DECELERATING_THRESHOLD = -0.10  # 10% decline week-over-week

    # Regression to mean parameters (Step 2.1.3)
    REGRESSION_STRENGTH = 0.20  # How much to pull extreme values toward mean (20%)
    EXTREME_THRESHOLD = 1.5  # Z-score threshold for "extreme" performance

    # Contextual adjustment parameters (Step 2.1.4)
    HOME_ADVANTAGE = 1.08  # Home players get 8% boost (typical NHL home advantage)
    AWAY_PENALTY = 0.96    # Away players get 4% penalty
    BACK_TO_BACK_PENALTY = 0.92  # 8% performance decrease on back-to-back games
    WELL_RESTED_BONUS = 1.03  # 3% boost with 2+ days rest

    def __init__(
        self,
        use_exponential_decay: bool = False,
        moneypuck_service: Optional["MoneyPuckService"] = None,
        playoff_mode: bool = False,
    ):
        """
        Initialize performance analyzer.

        Args:
            use_exponential_decay: Use exponential decay instead of fixed weights
            moneypuck_service: Optional MoneyPuck service for xG/GSAx data.
                When provided, analyze_player() auto-blends xG for skaters
                and uses GSAx for goalie projections.
            playoff_mode: When True, shifts to recent-heavy weighting for
                win-now optimization.
        """
        self.logger = get_logger(__name__)
        self.playoff_mode = playoff_mode
        # Playoff mode forces exponential decay and adjusts weight caps
        if playoff_mode:
            self.use_exponential_decay = True
            self.MAX_RECENT_WEIGHT = PLAYOFF_MAX_RECENT_WEIGHT
            self.MIN_SAMPLE_SIZE = PLAYOFF_MIN_SAMPLE_SIZE
        else:
            self.use_exponential_decay = use_exponential_decay or self.USE_EXPONENTIAL_DECAY
        self.moneypuck_service = moneypuck_service

    def _calculate_exponential_weights(self, num_periods: int) -> List[float]:
        """
        Calculate exponential decay weights for recent periods.

        More recent periods have exponentially higher weights based on half-life.

        Args:
            num_periods: Number of periods (weeks) to weight

        Returns:
            List of normalized weights (sum to 1.0), most recent first

        Example:
            For 3 weeks with half_life=7 games (roughly 1 week):
            - Week 1 (most recent): ~0.54
            - Week 2: ~0.30
            - Week 3: ~0.16
        """
        if num_periods == 0:
            return []

        # Calculate decay factor: weight = 2^(-age / half_life)
        # age=0 for most recent, age=1 for second most recent, etc.
        weights = []
        for age in range(num_periods):
            weight = 2 ** (-age / (self.EXPONENTIAL_HALF_LIFE / 7.0))  # Convert games to weeks
            weights.append(weight)

        # Normalize so weights sum to 1.0
        total = sum(weights)
        normalized = [w / total for w in weights] if total > 0 else [1.0 / num_periods] * num_periods

        return normalized

    def _calculate_sample_confidence(self, recent_weeks: List[PlayerStats]) -> Tuple[float, str]:
        """
        Calculate confidence in projections based on recent sample size.

        More recent games = higher confidence in weighted projections.

        Args:
            recent_weeks: List of recent week stats

        Returns:
            Tuple of (confidence_score, confidence_level):
            - confidence_score: 0.0-1.0 (higher = more confident)
            - confidence_level: "low", "medium", or "high"

        Examples:
            - 2 recent games: (0.20, "low")
            - 7 recent games: (0.58, "medium")
            - 15 recent games: (0.88, "high")
        """
        recent_games = sum(w.games_played for w in recent_weeks)

        if recent_games == 0:
            return 0.0, "low"

        # Calculate confidence score using sigmoid-like function
        # Maps 0 games -> 0.0, 5 games -> ~0.5, 15+ games -> ~0.9
        confidence_score = min(recent_games / (recent_games + 5), 0.95)

        # Determine confidence level
        if recent_games < self.LOW_CONFIDENCE_THRESHOLD:
            confidence_level = "low"
        elif recent_games < self.MEDIUM_CONFIDENCE_THRESHOLD:
            confidence_level = "medium"
        else:
            confidence_level = "high"

        return confidence_score, confidence_level

    def _calculate_adaptive_weights(self, recent_weeks: List[PlayerStats]) -> Tuple[float, float]:
        """
        Calculate sample-size-based adaptive weighting for recent vs season performance.

        Uses Bayesian-inspired formula:
        - More recent games = higher recent weight
        - Capped at MAX_RECENT_WEIGHT (0.70) to prevent over-fitting
        - MIN_SAMPLE_SIZE (10 games) acts as prior

        Formula: recent_weight = min(recent_games / (recent_games + MIN_SAMPLE), 0.70)

        Args:
            recent_weeks: List of recent week stats

        Returns:
            Tuple of (recent_weight, season_weight) that sum to 1.0

        Examples:
            - 3 recent games: recent_weight = 3/(3+10) = 0.23 (season dominates)
            - 10 recent games: recent_weight = 10/(10+10) = 0.50 (balanced)
            - 30 recent games: recent_weight = 0.70 (capped, recent dominates)
        """
        # Count total games in recent period
        recent_games = sum(w.games_played for w in recent_weeks)

        if recent_games == 0:
            # No recent games, use season average only
            return 0.0, 1.0

        # Bayesian-inspired weighting: more games = higher recent weight
        recent_weight = recent_games / (recent_games + self.MIN_SAMPLE_SIZE)

        # Cap at MAX_RECENT_WEIGHT to prevent over-fitting to small samples
        recent_weight = min(recent_weight, self.MAX_RECENT_WEIGHT)

        # Season weight is complement
        season_weight = 1.0 - recent_weight

        self.logger.debug(
            f"Adaptive weights: {recent_games} recent games → "
            f"recent={recent_weight:.2f}, season={season_weight:.2f}"
        )

        return recent_weight, season_weight

    def analyze_player(
        self,
        season_stats: PlayerStats,
        recent_weeks: List[PlayerStats],
        categories: List[str],
        schedule_context: Optional[Dict[str, any]] = None,
        skater_xg: Optional["MoneyPuckSkaterStats"] = None,
        goalie_gsax: Optional["MoneyPuckGoalieStats"] = None,
    ) -> PlayerPerformanceProfile:
        """
        Analyze player performance with trends and consistency.

        Uses adaptive weighting based on sample size:
        - More recent games = higher recent weight (up to 70%)
        - Fewer recent games = higher season weight (more stable)

        Args:
            season_stats: Full season statistics
            recent_weeks: Stats from recent weeks (ideally 3-4 weeks)
            categories: Categories to analyze
            schedule_context: Optional schedule context for contextual adjustments:
                - 'home_games': int - number of home games
                - 'away_games': int - number of away games
                - 'back_to_back_games': int - number of back-to-back situations
                - 'avg_rest_days': float - average days between games
            skater_xg: Optional MoneyPuck xG data for goal projection blending
            goalie_gsax: Optional MoneyPuck GSAx data for goalie projection

        Returns:
            PlayerPerformanceProfile with comprehensive analysis
        """
        # Auto-lookup MoneyPuck data if service is available
        if self.moneypuck_service and skater_xg is None and goalie_gsax is None:
            if season_stats.position == "G":
                goalie_gsax = self.moneypuck_service.get_goalie_gsax(
                    season_stats.player_name, season_stats.team
                )
            else:
                skater_xg = self.moneypuck_service.get_player_xg(
                    season_stats.player_name, season_stats.team
                )

        # Calculate sample size confidence
        sample_confidence, confidence_level = self._calculate_sample_confidence(recent_weeks)
        recent_games_count = sum(w.games_played for w in recent_weeks)

        # Calculate adaptive weights based on sample size
        recent_weight, season_weight = self._calculate_adaptive_weights(recent_weeks)

        # Calculate recent performance metrics
        recent_per_game = self._calculate_recent_per_game(recent_weeks, categories)
        season_per_game = self._calculate_season_per_game(season_stats, categories)

        # Calculate weighted projections using adaptive weights
        weighted_per_game = self._calculate_weighted_projections(
            season_per_game, recent_per_game, categories,
            recent_weight, season_weight
        )

        # Apply regression to mean for extreme performances (Step 2.1.3)
        is_extreme, extremeness_score = self._is_extreme_performance(
            season_per_game, recent_per_game, categories
        )
        weighted_per_game = self._apply_regression_to_mean(
            season_per_game, weighted_per_game, categories,
            is_extreme, extremeness_score
        )

        # Apply xG blending for skaters (when MoneyPuck data available)
        if skater_xg and season_stats.position != "G":
            weighted_per_game = self._apply_xg_blending(
                weighted_per_game, skater_xg
            )

        # Apply goalie-specific projection: GSAx when available, PDO fallback
        if goalie_gsax and season_stats.position == "G":
            weighted_per_game = self._apply_gsax_projection(
                season_stats, weighted_per_game, goalie_gsax
            )
        else:
            weighted_per_game = self._apply_goalie_pdo_regression(
                season_stats, weighted_per_game
            )

        # Apply contextual adjustments (Step 2.1.4)
        weighted_per_game, contextual_adjustments, home_pct, avg_rest = self._apply_contextual_adjustments(
            weighted_per_game, categories, schedule_context
        )

        # Detect trends
        trend_strength = self._calculate_trend_strength(
            season_per_game, recent_per_game, categories
        )
        is_hot = trend_strength > self.HOT_STREAK_THRESHOLD
        is_cold = trend_strength < self.COLD_STREAK_THRESHOLD

        # Detect trend direction (Step 2.1.2: Advanced Trend Detection)
        trend_direction, trend_acceleration = self._calculate_trend_direction(
            recent_weeks, categories
        )

        # Calculate consistency
        consistency_score, variance_by_cat = self._calculate_consistency(
            recent_weeks, categories
        )

        profile = PlayerPerformanceProfile(
            player_id=season_stats.player_id,
            player_name=season_stats.player_name,
            season_stats=season_stats,
            recent_weeks=recent_weeks,
            is_hot_streak=is_hot,
            is_cold_streak=is_cold,
            trend_strength=trend_strength,
            trend_direction=trend_direction,
            trend_acceleration=trend_acceleration,
            consistency_score=consistency_score,
            variance_by_category=variance_by_cat,
            sample_confidence=sample_confidence,
            confidence_level=confidence_level,
            recent_games_count=recent_games_count,
            weighted_per_game=weighted_per_game,
            contextual_adjustments=contextual_adjustments,
            home_games_pct=home_pct,
            avg_rest_days=avg_rest,
        )

        return profile

    def _apply_xg_blending(
        self,
        weighted_per_game: Dict[str, float],
        xg_data: "MoneyPuckSkaterStats",
    ) -> Dict[str, float]:
        """
        Blend actual goal rate with expected goals (ixG) from MoneyPuck.

        Players overperforming xG will regress down; underperformers will
        regress up. This provides a more predictive goal projection.

        Args:
            weighted_per_game: Current per-game projections
            xg_data: MoneyPuck skater stats with ixG

        Returns:
            Updated per-game projections with xG-blended goals
        """
        if xg_data.games_played == 0:
            return weighted_per_game

        actual_gpg = weighted_per_game.get("G", 0.0)
        ixg_per_game = xg_data.ixg_per_game

        blended_gpg = (
            actual_gpg * XG_BLEND_ACTUAL_WEIGHT
            + ixg_per_game * XG_BLEND_XG_WEIGHT
        )

        logger.debug(
            f"xG blend: actual={actual_gpg:.3f}, ixG={ixg_per_game:.3f}, "
            f"blended={blended_gpg:.3f}"
        )

        weighted_per_game["G"] = blended_gpg
        return weighted_per_game

    def _apply_gsax_projection(
        self,
        season_stats: PlayerStats,
        weighted_per_game: Dict[str, float],
        gsax_data: "MoneyPuckGoalieStats",
    ) -> Dict[str, float]:
        """
        Project goalie SV% using GSAx instead of crude PDO regression.

        GSAx (Goals Saved Above Expected) isolates goalie skill from team
        defense effects, making it far more predictive than raw SV%.

        Formula: projected_sv_pct = league_avg + (gsax / shots_faced)

        Dampens adjustment for low sample sizes (<GSAX_MIN_GAMES).
        Clamps result to [GSAX_SV_PCT_FLOOR, GSAX_SV_PCT_CEILING].

        Args:
            season_stats: Player's season stats
            weighted_per_game: Current per-game projections
            gsax_data: MoneyPuck goalie stats with GSAx

        Returns:
            Updated per-game projections with GSAx-based SV%
        """
        if season_stats.position != "G":
            return weighted_per_game

        if gsax_data.shots_against == 0 or gsax_data.games_played == 0:
            return weighted_per_game

        # Calculate skill adjustment from GSAx
        gsax_sv_adjustment = gsax_data.gsax / gsax_data.shots_against

        # Dampen for small sample sizes
        if gsax_data.games_played < GSAX_MIN_GAMES:
            dampening = gsax_data.games_played / GSAX_MIN_GAMES
            gsax_sv_adjustment *= dampening

        # Project SV% from league average + goalie skill
        projected_sv_pct = LEAGUE_AVG_SV_PCT + gsax_sv_adjustment
        projected_sv_pct = max(
            GSAX_SV_PCT_FLOOR, min(GSAX_SV_PCT_CEILING, projected_sv_pct)
        )

        logger.debug(
            f"GSAx projection: GSAx={gsax_data.gsax:.1f}, "
            f"adjustment={gsax_sv_adjustment:.4f}, "
            f"projected_sv%={projected_sv_pct:.3f}"
        )

        if "SV%" in weighted_per_game:
            weighted_per_game["SV%"] = projected_sv_pct

        return weighted_per_game

    def _calculate_recent_per_game(
        self, recent_weeks: List[PlayerStats], categories: List[str]
    ) -> Dict[str, float]:
        """
        Calculate per-game averages from recent weeks with recency decay.

        Supports two modes:
        - Fixed weights: Week 1 (50%), Week 2 (30%), Week 3 (20%)
        - Exponential decay: Exponentially decreasing weights based on half-life

        This prevents old data within "recent" period from diluting current trends.
        """
        if not recent_weeks:
            return {cat: 0.0 for cat in categories}

        # Calculate weights based on mode (Step 2.1.1: Exponential decay)
        if self.use_exponential_decay:
            weights = self._calculate_exponential_weights(len(recent_weeks))
        else:
            # Use fixed weights, padding with zeros if needed
            weights = self.RECENCY_DECAY_WEIGHTS + [0.0] * max(0, len(recent_weeks) - len(self.RECENCY_DECAY_WEIGHTS))

        # Map categories to stat names
        stat_mapping = {
            "G": "goals",
            "A": "assists",
            "PTS": "points",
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
            "SV": "saves",
            "SV%": "save_percentage",
            "GAA": "gaa",
            "SHO": "shutouts",
        }

        per_game = {}
        for category in categories:
            stat_name = stat_mapping.get(category, category.lower())

            # Special handling for composite stats (PPP, SHP)
            # Note: These use the property which sums the components
            if category in ["PPP", "SHP"]:
                weighted_total = 0.0
                weighted_games = 0.0
                for i, week in enumerate(recent_weeks):
                    weight = weights[i] if i < len(weights) else 0.0
                    value = getattr(week, stat_name, 0) or 0
                    games = week.games_played
                    weighted_total += value * weight
                    weighted_games += games * weight
                per_game[category] = weighted_total / weighted_games if weighted_games > 0 else 0.0
                continue

            # For rate stats (SV%, GAA, +/-), use weighted average directly
            if category in RATE_STATS:
                weighted_sum = 0.0
                total_weight = 0.0
                for i, week in enumerate(recent_weeks):
                    value = getattr(week, stat_name, None)
                    if value is not None and value != 0:
                        weight = weights[i] if i < len(weights) else 0.0
                        weighted_sum += value * weight
                        total_weight += weight
                per_game[category] = weighted_sum / total_weight if total_weight > 0 else 0.0
                continue

            # For counting stats, use weighted sum divided by weighted games
            weighted_total = 0.0
            weighted_games = 0.0
            for i, week in enumerate(recent_weeks):
                weight = weights[i] if i < len(weights) else 0.0
                value = getattr(week, stat_name, 0) or 0
                games = week.games_played
                weighted_total += value * weight
                weighted_games += games * weight
            per_game[category] = weighted_total / weighted_games if weighted_games > 0 else 0.0

        return per_game

    def _calculate_season_per_game(
        self, season_stats: PlayerStats, categories: List[str]
    ) -> Dict[str, float]:
        """Calculate per-game averages from season stats."""
        if season_stats.games_played == 0:
            return {cat: 0.0 for cat in categories}

        stat_mapping = {
            "G": "goals",
            "A": "assists",
            "PTS": "points",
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
            "SV": "saves",
            "SV%": "save_percentage",
            "GAA": "gaa",
            "SHO": "shutouts",
        }

        per_game = {}
        for category in categories:
            stat_name = stat_mapping.get(category, category.lower())

            # Special handling for composite stats (PPP, SHP)
            # Note: These use the property which sums the components
            if category in ["PPP", "SHP"]:
                value = getattr(season_stats, stat_name, 0) or 0
                per_game[category] = value / season_stats.games_played
                continue

            # Rate stats (SV%, GAA, +/-) are already per-game
            if category in RATE_STATS:
                per_game[category] = getattr(season_stats, stat_name, 0) or 0.0
                continue

            # Counting stats
            value = getattr(season_stats, stat_name, 0) or 0
            per_game[category] = value / season_stats.games_played

        return per_game

    def _calculate_weighted_projections(
        self,
        season_per_game: Dict[str, float],
        recent_per_game: Dict[str, float],
        categories: List[str],
        recent_weight: float,
        season_weight: float
    ) -> Dict[str, float]:
        """
        Calculate weighted per-game projections using adaptive weights.

        Uses sample-size-based adaptive weighting:
        - More recent games = higher recent weight (up to 70%)
        - Fewer recent games = higher season weight (more stable)

        This gives us projections that respond to recent form while
        maintaining stability from larger sample size.

        Args:
            season_per_game: Season per-game averages
            recent_per_game: Recent per-game averages
            categories: Categories to project
            recent_weight: Adaptive weight for recent performance (0-0.70)
            season_weight: Adaptive weight for season performance (0.30-1.0)

        Returns:
            Dict of weighted per-game projections by category
        """
        weighted = {}
        for category in categories:
            recent = recent_per_game.get(category, 0.0)
            season = season_per_game.get(category, 0.0)

            # If no recent data, use season
            if recent == 0.0:
                weighted[category] = season
            else:
                # Use adaptive weights (sample-size based)
                weighted[category] = (
                    recent * recent_weight +
                    season * season_weight
                )

        return weighted

    def _apply_contextual_adjustments(
        self,
        weighted_per_game: Dict[str, float],
        categories: List[str],
        schedule_context: Optional[Dict[str, any]] = None
    ) -> Tuple[Dict[str, float], Dict[str, float], float, float]:
        """
        Apply contextual adjustments based on schedule factors.

        Adjusts projections based on:
        - Home vs Away games (home advantage)
        - Rest days / back-to-back games
        - (Future: Opponent quality)

        Args:
            weighted_per_game: Current per-game projections
            categories: Categories to adjust
            schedule_context: Optional dict with schedule information:
                - 'home_games': int - number of home games
                - 'away_games': int - number of away games
                - 'back_to_back_games': int - number of back-to-back situations
                - 'avg_rest_days': float - average days between games

        Returns:
            Tuple of (adjusted_per_game, adjustment_factors, home_pct, avg_rest):
            - adjusted_per_game: Contextually adjusted projections
            - adjustment_factors: Dict of adjustment multipliers applied
            - home_pct: Percentage of games at home
            - avg_rest: Average rest days

        Examples:
            Team with 2 home, 1 away game:
            - home_pct = 0.67 (67% home)
            - Overall adjustment = 0.67 * 1.08 + 0.33 * 0.96 = 1.05 (5% boost)
        """
        if not schedule_context:
            # No schedule context - return unadjusted projections
            return weighted_per_game, {}, 0.0, 0.0

        home_games = schedule_context.get('home_games', 0)
        away_games = schedule_context.get('away_games', 0)
        back_to_back = schedule_context.get('back_to_back_games', 0)
        avg_rest = schedule_context.get('avg_rest_days', 1.0)

        total_games = home_games + away_games
        if total_games == 0:
            return weighted_per_game, {}, 0.0, 0.0

        # Calculate home/away adjustment
        home_pct = home_games / total_games
        away_pct = away_games / total_games

        home_away_adjustment = (
            home_pct * self.HOME_ADVANTAGE +
            away_pct * self.AWAY_PENALTY
        )

        # Calculate rest adjustment
        rest_adjustment = 1.0
        if avg_rest >= 2.0:
            # Well rested (2+ days between games on average)
            rest_adjustment = self.WELL_RESTED_BONUS
        elif back_to_back > 0 and total_games > 0:
            # Has back-to-back games - apply penalty proportional to frequency
            b2b_frequency = back_to_back / total_games
            rest_adjustment = 1.0 - (b2b_frequency * (1.0 - self.BACK_TO_BACK_PENALTY))

        # Combined contextual multiplier
        contextual_multiplier = home_away_adjustment * rest_adjustment

        # Apply adjustments to counting stats (not rate stats)
        adjusted = {}
        for category in categories:
            value = weighted_per_game.get(category, 0.0)

            # Don't adjust rate stats (SV%, GAA, +/-)
            if category in RATE_STATS:
                adjusted[category] = value
            else:
                # Apply contextual multiplier to counting stats
                adjusted[category] = value * contextual_multiplier

        # Track what adjustments were applied
        adjustment_factors = {
            'home_away': home_away_adjustment,
            'rest': rest_adjustment,
            'combined': contextual_multiplier
        }

        self.logger.debug(
            f"Contextual adjustments: home={home_pct:.1%}, "
            f"home/away={home_away_adjustment:.3f}, rest={rest_adjustment:.3f}, "
            f"combined={contextual_multiplier:.3f}"
        )

        return adjusted, adjustment_factors, home_pct, avg_rest

    def get_projection_confidence(
        self, profile: PlayerPerformanceProfile, category: str
    ) -> float:
        """
        Calculate confidence in projection for a specific category.

        Higher consistency = higher confidence
        More data = higher confidence

        Returns:
            Confidence score from 0-1
        """
        base_confidence = 0.5

        # Boost confidence for consistent players
        consistency_boost = profile.consistency_score * 0.3

        # Boost confidence if we have more recent data
        data_points = len(profile.recent_weeks)
        data_boost = min(data_points / 4.0, 1.0) * 0.2  # Max 0.2 boost for 4+ weeks

        # Reduce confidence for very hot/cold streaks (more volatile)
        if abs(profile.trend_strength) > 0.25:
            volatility_penalty = -0.1
        else:
            volatility_penalty = 0.0

        confidence = base_confidence + consistency_boost + data_boost + volatility_penalty

        return np.clip(confidence, 0.0, 1.0)
