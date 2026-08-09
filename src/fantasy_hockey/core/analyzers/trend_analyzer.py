"""Trend detection, regression to mean, and consistency analysis."""

from typing import Dict, List, Tuple

import numpy as np

from fantasy_hockey.core.models import PlayerStats
from fantasy_hockey.utils.logger import get_logger

logger = get_logger(__name__)

# Shared stat name mapping used across trend and performance analysis
STAT_MAPPING = {
    "G": "goals",
    "A": "assists",
    "PTS": "points",
    "PIM": "pim",
    "PPG": "ppg",
    "PPA": "ppa",
    "PPP": "ppp",
    "SHG": "shg",
    "SHA": "sha",
    "SHP": "shp",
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


class TrendAnalyzerMixin:
    """Mixin providing trend detection, regression, and consistency methods.

    Intended to be mixed into PerformanceAnalyzer. Relies on class constants
    defined there (ACCELERATING_THRESHOLD, DECELERATING_THRESHOLD,
    REGRESSION_STRENGTH, HOME_ADVANTAGE, etc.) and self.logger.
    """

    def _calculate_trend_strength(
        self,
        season_per_game: Dict[str, float],
        recent_per_game: Dict[str, float],
        categories: List[str]
    ) -> float:
        """
        Calculate overall trend strength across all categories.

        Returns:
            Float from -1 to 1:
            - Positive = hot streak (performing above average)
            - Negative = cold streak (performing below average)
            - Near 0 = performing at season average
        """
        differences = []

        for category in categories:
            season = season_per_game.get(category, 0.0)
            recent = recent_per_game.get(category, 0.0)

            # Skip if no data or percentage stats (hard to compare)
            if season == 0.0 or category in ["SV%", "GAA"]:
                continue

            # Calculate percentage difference
            pct_diff = (recent - season) / season if season != 0 else 0.0
            differences.append(pct_diff)

        # Return average percentage difference across all categories
        return np.mean(differences) if differences else 0.0

    def _calculate_trend_direction(
        self,
        recent_weeks: List[PlayerStats],
        categories: List[str]
    ) -> Tuple[str, float]:
        """
        Calculate trend direction by analyzing week-over-week changes.

        Detects whether player is:
        - Accelerating: Performance improving week-over-week (heating up)
        - Decelerating: Performance declining week-over-week (cooling off)
        - Stable: Performance staying consistent

        Args:
            recent_weeks: List of recent week stats (ordered most recent first)
            categories: Categories to analyze

        Returns:
            Tuple of (trend_direction, trend_acceleration):
            - trend_direction: "accelerating", "decelerating", or "stable"
            - trend_acceleration: Rate of change from -1 to 1

        Examples:
            - Week 1: 1.2 PPG, Week 2: 0.8 PPG, Week 3: 0.5 PPG
              → ("accelerating", 0.35) - heating up!

            - Week 1: 0.5 PPG, Week 2: 0.8 PPG, Week 3: 1.2 PPG
              → ("decelerating", -0.35) - cooling off

            - Week 1: 0.8 PPG, Week 2: 0.8 PPG, Week 3: 0.8 PPG
              → ("stable", 0.01) - consistent
        """
        if len(recent_weeks) < 2:
            # Need at least 2 weeks to detect direction
            return "stable", 0.0

        # Map categories to stat names
        stat_mapping = {
            "G": "goals",
            "A": "assists",
            "PTS": "points",
            "PIM": "pim",
            "PPG": "ppg",
            "PPA": "ppa",
            "PPP": "ppp",
            "SHG": "shg",
            "SHA": "sha",
            "SHP": "shp",
            "SOG": "shots",
            "FW": "faceoff_wins",
            "HIT": "hits",
            "BLK": "blocks",
            "W": "wins",
            "SV": "saves",
            "SHO": "shutouts",
        }

        # Calculate week-over-week changes for each category
        week_changes = []

        for category in categories:
            # Skip percentage stats (hard to compare directionally)
            if category in ["SV%", "GAA"]:
                continue

            stat_name = stat_mapping.get(category, category.lower())

            # Get per-game values for each week
            weekly_per_game = []
            for week in recent_weeks:
                if week.games_played > 0:
                    value = getattr(week, stat_name, 0) or 0
                    per_game = value / week.games_played
                    weekly_per_game.append(per_game)

            if len(weekly_per_game) < 2:
                continue

            # Calculate percentage changes between consecutive weeks
            # Note: recent_weeks is ordered most recent first, so we reverse
            # to get chronological order (oldest to newest)
            weekly_per_game_chronological = list(reversed(weekly_per_game))

            changes = []
            for i in range(1, len(weekly_per_game_chronological)):
                older_value = weekly_per_game_chronological[i - 1]
                newer_value = weekly_per_game_chronological[i]

                if older_value > 0:
                    pct_change = (newer_value - older_value) / older_value
                    changes.append(pct_change)

            # Average the changes for this category
            if changes:
                avg_change = np.mean(changes)
                week_changes.append(avg_change)

        # Calculate overall trend acceleration (average across all categories)
        if not week_changes:
            return "stable", 0.0

        trend_acceleration = float(np.mean(week_changes))

        # Classify trend direction based on thresholds
        if trend_acceleration > self.ACCELERATING_THRESHOLD:
            trend_direction = "accelerating"
        elif trend_acceleration < self.DECELERATING_THRESHOLD:
            trend_direction = "decelerating"
        else:
            trend_direction = "stable"

        self.logger.debug(
            f"Trend direction: {trend_direction} (acceleration={trend_acceleration:.3f})"
        )

        return trend_direction, trend_acceleration

    def _is_extreme_performance(
        self,
        season_per_game: Dict[str, float],
        recent_per_game: Dict[str, float],
        categories: List[str]
    ) -> Tuple[bool, float]:
        """
        Detect if recent performance is extremely different from season average.

        Extreme performances (very hot or very cold) tend to regress toward the mean.
        This method identifies such cases so we can apply regression dampening.

        Args:
            season_per_game: Season per-game averages
            recent_per_game: Recent per-game averages
            categories: Categories to analyze

        Returns:
            Tuple of (is_extreme, extremeness_score):
            - is_extreme: True if performance is extreme (should regress)
            - extremeness_score: How extreme (0.0 to 2.0+), used for dampening

        Examples:
            - Recent 2x better than season: (True, 1.0) - very extreme
            - Recent 50% better than season: (False, 0.5) - not extreme enough
            - Recent same as season: (False, 0.0) - no regression needed
        """
        differences = []

        for category in categories:
            season = season_per_game.get(category, 0.0)
            recent = recent_per_game.get(category, 0.0)

            # Skip if no data or percentage stats (handle separately)
            if season == 0.0 or category in ["SV%", "GAA"]:
                continue

            # Calculate absolute z-score (standard deviations from mean)
            # We approximate z-score as percentage difference for simplicity
            pct_diff = abs((recent - season) / season) if season != 0 else 0.0
            differences.append(pct_diff)

        if not differences:
            return False, 0.0

        # Average extremeness across categories
        avg_extremeness = float(np.mean(differences))

        # Consider extreme if average difference > EXTREME_THRESHOLD (1.5 = 150% of season avg)
        # In practice, 50% difference is already quite extreme, so we use lower threshold
        is_extreme = avg_extremeness > 0.50  # 50% different from season average

        return is_extreme, avg_extremeness

    def _apply_regression_to_mean(
        self,
        season_per_game: Dict[str, float],
        weighted_per_game: Dict[str, float],
        categories: List[str],
        is_extreme: bool,
        extremeness_score: float
    ) -> Dict[str, float]:
        """
        Apply regression to mean dampening for extreme performances.

        When players perform extremely well or poorly in small samples, they
        tend to regress toward their season average. This method dampens
        projections to account for this statistical tendency.

        Args:
            season_per_game: Season per-game averages (the "mean")
            weighted_per_game: Current weighted projections
            categories: Categories to adjust
            is_extreme: Whether performance is extreme enough to regress
            extremeness_score: How extreme the performance is (0.0-2.0+)

        Returns:
            Dict of regression-adjusted projections

        Examples:
            Player averaging 0.5 GPG all season, recent 3 games: 2.0 GPG
            - Without regression: Project ~1.0 GPG (50/50 weighted)
            - With regression: Project ~0.8 GPG (dampened toward 0.5 season avg)
        """
        if not is_extreme:
            # No regression needed for normal performance
            return weighted_per_game

        regressed = {}
        for category in categories:
            season = season_per_game.get(category, 0.0)
            weighted = weighted_per_game.get(category, 0.0)

            # Calculate regression strength based on extremeness
            # More extreme = stronger pull toward mean
            # REGRESSION_STRENGTH = 0.20 (20% pull toward mean)
            regression_factor = min(self.REGRESSION_STRENGTH * extremeness_score, 0.40)

            # Blend weighted projection with season average
            # Higher regression_factor = more pull toward season mean
            regressed[category] = (
                weighted * (1.0 - regression_factor) +
                season * regression_factor
            )

        return regressed

    def _apply_goalie_pdo_regression(
        self,
        season_stats: PlayerStats,
        regressed_per_game: Dict[str, float]
    ) -> Dict[str, float]:
        """
        Apply PDO-based regression for goalies.

        PDO = Save Percentage + Team Shooting Percentage
        League average PDO tends toward ~1.000 (100.0)
        Extreme PDO values (very high or very low) indicate luck and tend to regress.

        For simplicity, we focus on Save Percentage as a proxy for goalie PDO.
        Extremely high SV% (> 0.940) or low SV% (< 0.880) likely regresses.

        Args:
            season_stats: Season statistics (to check if goalie)
            regressed_per_game: Already-regressed projections

        Returns:
            Dict of PDO-adjusted projections (for goalies) or original (for skaters)
        """
        # Only apply to goalies
        if season_stats.position not in ["G"]:
            return regressed_per_game

        # Check if SV% is in the projection
        if "SV%" not in regressed_per_game:
            return regressed_per_game

        sv_pct = regressed_per_game.get("SV%", 0.0)

        # Define PDO regression targets
        LEAGUE_AVG_SV_PCT = 0.910  # Typical league average
        HIGH_SV_THRESHOLD = 0.940   # Unsustainably high
        LOW_SV_THRESHOLD = 0.880    # Unsustainably low

        # Apply regression if extreme
        if sv_pct > HIGH_SV_THRESHOLD:
            # Pull down toward league average
            regression_strength = min((sv_pct - HIGH_SV_THRESHOLD) * 2.0, 0.30)
            regressed_per_game["SV%"] = (
                sv_pct * (1.0 - regression_strength) +
                LEAGUE_AVG_SV_PCT * regression_strength
            )
            self.logger.debug(
                f"Goalie SV% regression: {sv_pct:.3f} → {regressed_per_game['SV%']:.3f} "
                f"(high PDO, regressing down)"
            )
        elif sv_pct < LOW_SV_THRESHOLD and sv_pct > 0:
            # Pull up toward league average
            regression_strength = min((LOW_SV_THRESHOLD - sv_pct) * 2.0, 0.30)
            regressed_per_game["SV%"] = (
                sv_pct * (1.0 - regression_strength) +
                LEAGUE_AVG_SV_PCT * regression_strength
            )
            self.logger.debug(
                f"Goalie SV% regression: {sv_pct:.3f} → {regressed_per_game['SV%']:.3f} "
                f"(low PDO, regressing up)"
            )

        # Similar logic for GAA if needed
        if "GAA" in regressed_per_game:
            gaa = regressed_per_game.get("GAA", 0.0)
            LEAGUE_AVG_GAA = 2.85
            LOW_GAA_THRESHOLD = 2.20   # Unsustainably good
            HIGH_GAA_THRESHOLD = 3.50   # Unsustainably bad

            if gaa < LOW_GAA_THRESHOLD and gaa > 0:
                regression_strength = min((LOW_GAA_THRESHOLD - gaa) * 0.15, 0.30)
                regressed_per_game["GAA"] = (
                    gaa * (1.0 - regression_strength) +
                    LEAGUE_AVG_GAA * regression_strength
                )
            elif gaa > HIGH_GAA_THRESHOLD:
                regression_strength = min((gaa - HIGH_GAA_THRESHOLD) * 0.15, 0.30)
                regressed_per_game["GAA"] = (
                    gaa * (1.0 - regression_strength) +
                    LEAGUE_AVG_GAA * regression_strength
                )

        return regressed_per_game

    def _calculate_consistency(
        self, recent_weeks: List[PlayerStats], categories: List[str]
    ) -> Tuple[float, Dict[str, float]]:
        """
        Calculate player consistency based on week-to-week variance.

        Returns:
            Tuple of (overall_consistency_score, variance_by_category)
            - consistency_score: 0-1, higher means more consistent
            - variance_by_category: Dict of variance for each category
        """
        if len(recent_weeks) < 2:
            return 1.0, {}  # Perfect consistency if not enough data

        stat_mapping = {
            "G": "goals",
            "A": "assists",
            "PTS": "points",
            "PIM": "pim",
            "PPG": "ppg",
            "PPA": "ppa",
            "PPP": "ppp",
            "SHG": "shg",
            "SHA": "sha",
            "SHP": "shp",
            "SOG": "shots",
            "FW": "faceoff_wins",
            "HIT": "hits",
            "BLK": "blocks",
            "W": "wins",
            "SV": "saves",
            "SHO": "shutouts",
        }

        variance_by_cat = {}
        coefficients_of_variation = []

        for category in categories:
            # Skip percentage stats
            if category in ["SV%", "GAA"]:
                continue

            stat_name = stat_mapping.get(category, category.lower())

            # Get per-game values for each week
            per_game_values = []
            for week in recent_weeks:
                if week.games_played > 0:
                    value = getattr(week, stat_name, 0) or 0
                    per_game = value / week.games_played
                    per_game_values.append(per_game)

            if len(per_game_values) < 2:
                continue

            # Calculate variance and coefficient of variation
            mean = np.mean(per_game_values)
            variance = np.var(per_game_values)
            variance_by_cat[category] = variance

            # Coefficient of variation (normalized by mean)
            if mean > 0:
                cv = np.sqrt(variance) / mean
                coefficients_of_variation.append(cv)

        # Overall consistency score (inverse of average CV)
        if coefficients_of_variation:
            avg_cv = np.mean(coefficients_of_variation)
            # Convert CV to consistency score (0-1 scale)
            # Lower CV = higher consistency
            consistency_score = 1.0 / (1.0 + avg_cv)
        else:
            consistency_score = 0.5  # Neutral if can't calculate

        return consistency_score, variance_by_cat
