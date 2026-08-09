"""Category realism calculator for matchup-aware recommendations.

This module calculates how realistic it is to close gaps in specific categories
given the time remaining in the matchup and available games.
"""

from typing import Dict
from fantasy_hockey.utils.logger import get_logger

logger = get_logger(__name__)


class CategoryRealism:
    """Calculate realistic achievability of category targets."""

    # Typical daily production rates (per player per day with games)
    # These represent what an average starting player contributes per game
    DAILY_PRODUCTION_RATES = {
        # Counting stats (absolute per day/game)
        "G": 0.4,      # ~0.4 goals per game
        "A": 0.6,      # ~0.6 assists per game
        "PTS": 1.0,    # ~1.0 points per game
        "PPG": 0.15,   # ~0.15 PPG per game
        "PPA": 0.25,   # ~0.25 PPA per game
        "PPP": 0.40,   # ~0.40 PPP per game
        "SOG": 3.0,    # ~3 shots per game
        "HIT": 2.0,    # ~2 hits per game
        "BLK": 1.5,    # ~1.5 blocks per game
        "PIM": 0.8,    # ~0.8 PIM per game
        "FW": 8.0,     # ~8 faceoff wins per game (centers only)
        "SHG": 0.03,   # ~0.03 SHG per game (rare)
        "SHA": 0.05,   # ~0.05 SHA per game (rare)
        "SHP": 0.08,   # ~0.08 SHP per game (rare)
        "+/-": 0.0,    # Effectively zero (balances out)

        # Goalie stats (per start)
        "W": 0.6,      # ~60% chance of win per start
        "SV": 25,      # ~25 saves per start
        "SHO": 0.08,   # ~8% chance of shutout per start
        "GA": 2.5,     # ~2.5 goals against per start

        # Rate stats (special handling - use league-typical variance per game)
        "SV%": 0.003,  # Can swing ~0.003 per game
        "GAA": 0.20,   # Can swing ~0.20 per game
    }

    def calculate_realism_score(
        self,
        category: str,
        current_margin: float,
        games_available: int = 1
    ) -> float:
        """
        Calculate how realistic it is to close the gap in a category.

        Args:
            category: Category name (e.g., "G", "PTS", "SOG")
            current_margin: Current deficit (negative = losing, positive = winning)
            games_available: Games available to play (conservative estimate)

        Returns:
            Realism score (0.0-1.0)
            - 1.0 = very realistic to close/maintain
            - 0.5 = 50/50 chance
            - 0.0 = impossible to close
        """
        # Already winning - easy to maintain (though can still lose it)
        if current_margin >= 0:
            return 1.0

        # Get daily production rate for this category
        daily_rate = self.DAILY_PRODUCTION_RATES.get(category, 1.0)

        # Calculate maximum possible gain with available games
        max_gain = daily_rate * games_available

        # Calculate gap to close
        gap_to_close = abs(current_margin)

        # Edge case: no production possible
        if max_gain == 0:
            return 0.0

        # Calculate realism ratio
        ratio = max_gain / gap_to_close

        # Map ratio to realism score
        if ratio >= 1.5:
            # Can easily close gap (with room to spare)
            realism = 1.0
        elif ratio >= 1.0:
            # Can close gap but tight (need everything to go right)
            realism = 0.8
        elif ratio >= 0.7:
            # Challenging but possible (need good performance)
            realism = 0.6
        elif ratio >= 0.5:
            # Very difficult (need exceptional performance)
            realism = 0.3
        elif ratio >= 0.3:
            # Nearly impossible (need miracle)
            realism = 0.1
        else:
            # Effectively impossible
            realism = 0.05

        logger.debug(
            f"Realism for {category}: margin={current_margin:.2f}, "
            f"games={games_available}, max_gain={max_gain:.2f}, "
            f"gap={gap_to_close:.2f}, ratio={ratio:.2f}, score={realism:.2f}"
        )

        return realism

    def calculate_batch_realism(
        self,
        category_standings: Dict[str, tuple],
        games_available: int = 1
    ) -> Dict[str, float]:
        """
        Calculate realism scores for all categories at once.

        Args:
            category_standings: Dict of {category: (your_value, opp_value)}
            games_available: Games available to play

        Returns:
            Dict of {category: realism_score}
        """
        realism_scores = {}

        for category, (your_val, opp_val) in category_standings.items():
            margin = your_val - opp_val
            realism = self.calculate_realism_score(
                category=category,
                current_margin=margin,
                games_available=games_available
            )
            realism_scores[category] = realism

        return realism_scores

    def get_realism_description(self, realism_score: float) -> str:
        """
        Get human-readable description of realism score.

        Args:
            realism_score: Realism score (0.0-1.0)

        Returns:
            Description string
        """
        if realism_score >= 0.9:
            return "Very realistic"
        elif realism_score >= 0.7:
            return "Realistic"
        elif realism_score >= 0.5:
            return "Challenging"
        elif realism_score >= 0.3:
            return "Very difficult"
        elif realism_score >= 0.1:
            return "Nearly impossible"
        else:
            return "Impossible"
