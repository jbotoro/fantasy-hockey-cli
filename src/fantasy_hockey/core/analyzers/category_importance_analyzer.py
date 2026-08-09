"""Category importance analyzer - determines which categories matter most."""

from dataclasses import dataclass
from typing import Dict, List, Optional, Tuple

import numpy as np

from fantasy_hockey.core.models import PlayerStats
from fantasy_hockey.core.scorers.z_score import ZScoreCalculator
from fantasy_hockey.core.analyzers.category_realism import CategoryRealism
from fantasy_hockey.utils.logger import get_logger

logger = get_logger(__name__)


@dataclass
class CategoryImportance:
    """Importance metrics for a single category."""

    category: str

    # Scarcity metrics
    scarcity_score: float  # 0-1, higher = rarer/more valuable
    player_concentration: float  # How concentrated is this stat among players?
    elite_threshold: float  # Z-score needed to be "elite"

    # Matchup metrics
    closeness_score: float  # 0-1, higher = tighter race
    margin_percentage: float  # % difference between teams
    is_close: bool  # Within 10%
    is_very_close: bool  # Within 5%

    # Realism metrics
    realism_score: float  # 0-1, how realistic is it to close this gap?
    realism_description: str  # Human-readable realism description

    # Strategic importance
    swing_potential: float  # 0-1, how easily can this category swing?
    overall_importance: float  # 0-1, combined importance score

    # Context
    your_value: float
    opponent_value: float
    you_winning: bool


@dataclass
class MatchupCategoryAnalysis:
    """Complete category analysis for a matchup."""

    # All categories ranked by importance
    category_importance: Dict[str, CategoryImportance]

    # Key categories
    most_important: List[str]  # Top 5 most important
    close_categories: List[str]  # Within 10%
    very_close_categories: List[str]  # Within 5%
    swing_categories: List[str]  # Easy to swing

    # Strategic insights
    categories_to_prioritize: List[Tuple[str, str]]  # (category, reason)
    categories_to_ignore: List[str]  # Already locked up


class CategoryImportanceAnalyzer:
    """
    Analyzes category importance for matchups and recommendations.

    Determines which categories matter most based on:
    - Scarcity (how rare/valuable is this stat?)
    - Closeness (how tight is the race?)
    - Swing potential (how easily can you change the outcome?)
    """

    # Scoring weights (Step 1.6: Named constants replacing magic numbers)
    SCARCITY_BASE_WEIGHT = 0.7  # Weight for base scarcity (70%)
    SCARCITY_CONCENTRATION_WEIGHT = 0.3  # Weight for concentration (30%)
    CONCENTRATION_NORMALIZATION = 3.0  # Normalize concentration score
    CLOSENESS_MARGIN_THRESHOLD = 2.0  # Multiply margin by 2 for closeness score

    # Swing potential weights
    SWING_BASE_WEIGHT = 0.5  # Base availability weight (50%)
    SWING_AVAILABILITY_WEIGHT = 0.5  # Availability contribution (50%)

    # Overall importance weights (updated to include realism)
    IMPORTANCE_CLOSENESS_WEIGHT = 0.35  # Closeness weight (35%)
    IMPORTANCE_SCARCITY_WEIGHT = 0.15  # Scarcity weight (15%)
    IMPORTANCE_SWING_WEIGHT = 0.10  # Swing potential weight (10%)
    IMPORTANCE_REALISM_WEIGHT = 0.40  # Realism weight (40%) - most important!

    # Base scarcity scores (manually tuned based on NHL statistics)
    # Higher = rarer/more valuable
    BASE_SCARCITY = {
        # Very rare stats (hard to find good players)
        "FW": 0.95,      # Faceoff wins - only centers
        "SHO": 0.90,     # Shutouts - extremely rare
        "BLK": 0.85,     # Blocks - defensive specialists

        # Rare stats (limited supply)
        "HIT": 0.75,     # Hits - physical players only
        "W": 0.70,       # Wins - goalies only, dependent on team
        "SV%": 0.70,     # Save % - goalie skill
        "PPP": 0.65,     # Powerplay points - top unit players
        "PPG": 0.65,     # Powerplay goals - specialists
        "PPA": 0.65,     # Powerplay assists - specialists

        # Common stats (most players contribute)
        "SOG": 0.50,     # Shots - most forwards contribute
        "PIM": 0.45,     # Penalties - varies widely
        "SV": 0.40,      # Saves - goalie volume stat
        "A": 0.35,       # Assists - common
        "PTS": 0.30,     # Points - very common
        "G": 0.30,       # Goals - common

        # Very common (everyone contributes)
        "GAA": 0.25,     # Goals against - inverse stat
    }

    def __init__(self):
        """Initialize category importance analyzer."""
        self.z_score_calc = ZScoreCalculator()
        self.realism_calc = CategoryRealism()

    def analyze_matchup_categories(
        self,
        your_roster: List[PlayerStats],
        opponent_roster: List[PlayerStats],
        your_projections: Dict[str, float],
        opponent_projections: Dict[str, float],
        league_players: List[PlayerStats],
        categories: List[str],
        games_available: int = 1
    ) -> MatchupCategoryAnalysis:
        """
        Analyze category importance for a matchup.

        Args:
            your_roster: Your team roster
            opponent_roster: Opponent's roster
            your_projections: Your projected category totals
            opponent_projections: Opponent's projected totals
            league_players: All league players for context
            categories: Categories to analyze
            games_available: Estimated games available to play (for realism calculation)

        Returns:
            Complete matchup category analysis
        """
        category_importance = {}

        for category in categories:
            your_val = your_projections.get(category, 0.0)
            opp_val = opponent_projections.get(category, 0.0)

            # Calculate scarcity
            scarcity_score, concentration, elite_threshold = self._calculate_scarcity(
                category, league_players
            )

            # Calculate closeness
            closeness_score, margin_pct, is_close, is_very_close = self._calculate_closeness(
                your_val, opp_val, category
            )

            # Calculate realism
            margin = your_val - opp_val
            realism_score = self.realism_calc.calculate_realism_score(
                category=category,
                current_margin=margin,
                games_available=games_available
            )
            realism_description = self.realism_calc.get_realism_description(realism_score)

            # Calculate swing potential
            swing_potential = self._calculate_swing_potential(
                category, closeness_score, scarcity_score
            )

            # Calculate overall importance (now includes realism)
            overall_importance = self._calculate_overall_importance(
                scarcity_score, closeness_score, swing_potential, realism_score
            )

            # Determine winner
            you_winning = self._determine_winner(your_val, opp_val, category)

            importance = CategoryImportance(
                category=category,
                scarcity_score=scarcity_score,
                player_concentration=concentration,
                elite_threshold=elite_threshold,
                closeness_score=closeness_score,
                margin_percentage=margin_pct,
                is_close=is_close,
                is_very_close=is_very_close,
                realism_score=realism_score,
                realism_description=realism_description,
                swing_potential=swing_potential,
                overall_importance=overall_importance,
                your_value=your_val,
                opponent_value=opp_val,
                you_winning=you_winning
            )

            category_importance[category] = importance

        # Rank and identify key categories
        most_important = self._rank_most_important(category_importance)
        close_categories = [cat for cat, imp in category_importance.items() if imp.is_close]
        very_close = [cat for cat, imp in category_importance.items() if imp.is_very_close]
        swing_cats = [cat for cat, imp in category_importance.items() if imp.swing_potential > 0.6]

        # Strategic recommendations
        prioritize, ignore = self._generate_strategic_insights(category_importance)

        return MatchupCategoryAnalysis(
            category_importance=category_importance,
            most_important=most_important,
            close_categories=close_categories,
            very_close_categories=very_close,
            swing_categories=swing_cats,
            categories_to_prioritize=prioritize,
            categories_to_ignore=ignore
        )

    def _calculate_scarcity(
        self, category: str, league_players: List[PlayerStats]
    ) -> Tuple[float, float, float]:
        """
        Calculate scarcity score for a category.

        Returns:
            Tuple of (scarcity_score, concentration, elite_threshold)
        """
        # Start with base scarcity
        base_scarcity = self.BASE_SCARCITY.get(category, 0.5)

        # Calculate actual concentration in league
        z_scores = self.z_score_calc.calculate_z_scores(league_players)

        category_z_scores = []
        for player_id, scores in z_scores.items():
            if category in scores:
                category_z_scores.append(scores[category])

        if not category_z_scores:
            return base_scarcity, 0.5, 2.0

        # Calculate concentration (coefficient of variation)
        mean_z = np.mean(category_z_scores)
        std_z = np.std(category_z_scores)

        if mean_z != 0:
            concentration = std_z / abs(mean_z)
        else:
            concentration = 1.0

        # Higher concentration = more scarce (a few elite players dominate)
        # Normalize to 0-1 scale
        concentration_score = min(concentration / self.CONCENTRATION_NORMALIZATION, 1.0)

        # Combine base scarcity with actual concentration
        scarcity_score = (base_scarcity * self.SCARCITY_BASE_WEIGHT) + (concentration_score * self.SCARCITY_CONCENTRATION_WEIGHT)

        # Elite threshold (what z-score makes you "elite" in this category?)
        elite_threshold = np.percentile(category_z_scores, 90) if category_z_scores else 2.0

        return scarcity_score, concentration, elite_threshold

    def _calculate_closeness(
        self, your_val: float, opp_val: float, category: str
    ) -> Tuple[float, float, bool, bool]:
        """
        Calculate how close the category race is.

        Returns:
            Tuple of (closeness_score, margin_percentage, is_close, is_very_close)
        """
        total = abs(your_val) + abs(opp_val)

        if total == 0:
            return 0.0, 0.0, False, False

        # Calculate margin as percentage
        margin = abs(your_val - opp_val)
        margin_pct = margin / total

        # Closeness score (inverse of margin)
        # 0% margin = 1.0 closeness, 50% margin = 0.0 closeness
        closeness_score = max(0.0, 1.0 - (margin_pct * self.CLOSENESS_MARGIN_THRESHOLD))

        # Thresholds
        is_close = margin_pct <= 0.10  # Within 10%
        is_very_close = margin_pct <= 0.05  # Within 5%

        return closeness_score, margin_pct, is_close, is_very_close

    def _calculate_swing_potential(
        self, category: str, closeness: float, scarcity: float
    ) -> float:
        """
        Calculate how easily this category can swing.

        Close + common = easy to swing (high potential)
        Close + rare = hard to swing (medium potential)
        Not close = hard to swing regardless (low potential)
        """
        if closeness < 0.3:
            # Not close enough to matter
            return 0.0

        # Inverse scarcity = availability
        availability = 1.0 - scarcity

        # Swing potential = closeness × availability
        # Close race + lots of available players = high swing potential
        swing_potential = closeness * (self.SWING_BASE_WEIGHT + availability * self.SWING_AVAILABILITY_WEIGHT)

        return swing_potential

    def _calculate_overall_importance(
        self, scarcity: float, closeness: float, swing: float, realism: float
    ) -> float:
        """
        Calculate overall category importance.

        Weights (updated to include realism):
        - Realism: 40% (most important - is it actually achievable?)
        - Closeness: 35% (can you actually win it?)
        - Scarcity: 15% (value of winning rare categories)
        - Swing: 10% (can you change the outcome?)
        """
        importance = (
            closeness * self.IMPORTANCE_CLOSENESS_WEIGHT +
            scarcity * self.IMPORTANCE_SCARCITY_WEIGHT +
            swing * self.IMPORTANCE_SWING_WEIGHT +
            realism * self.IMPORTANCE_REALISM_WEIGHT
        )

        return importance

    def _determine_winner(
        self, your_val: float, opp_val: float, category: str
    ) -> bool:
        """Determine if you're winning this category."""
        if category == "GAA":
            # Lower is better
            return your_val < opp_val
        else:
            # Higher is better
            return your_val > opp_val

    def _rank_most_important(
        self, category_importance: Dict[str, CategoryImportance]
    ) -> List[str]:
        """Rank categories by overall importance."""
        ranked = sorted(
            category_importance.items(),
            key=lambda x: x[1].overall_importance,
            reverse=True
        )
        return [cat for cat, _ in ranked[:5]]

    def _generate_strategic_insights(
        self, category_importance: Dict[str, CategoryImportance]
    ) -> Tuple[List[Tuple[str, str]], List[str]]:
        """
        Generate strategic recommendations.

        Returns:
            Tuple of (categories_to_prioritize, categories_to_ignore)
        """
        prioritize = []
        ignore = []

        for category, imp in category_importance.items():
            # Ignore if winning by huge margin
            if imp.you_winning and imp.margin_percentage > 0.25:
                ignore.append(category)
                continue

            # Ignore if losing by huge margin
            if not imp.you_winning and imp.margin_percentage > 0.25:
                ignore.append(category)
                continue

            # Prioritize very close + valuable categories
            if imp.is_very_close and imp.scarcity_score > 0.6:
                prioritize.append((category, "Very close + valuable"))
                continue

            # Prioritize close + high swing potential
            if imp.is_close and imp.swing_potential > 0.6:
                prioritize.append((category, "Close + easy to swing"))
                continue

            # Prioritize scarce categories you're losing
            if not imp.you_winning and imp.scarcity_score > 0.7 and imp.is_close:
                prioritize.append((category, "Losing valuable category"))
                continue

        # Sort priorities by overall importance
        prioritize.sort(
            key=lambda x: category_importance[x[0]].overall_importance,
            reverse=True
        )

        return prioritize[:5], ignore

    def get_category_weights(
        self, analysis: MatchupCategoryAnalysis
    ) -> Dict[str, float]:
        """
        Get category weights for use in scoring/recommendations.

        Returns dictionary of category -> weight multiplier
        """
        weights = {}

        for category, importance in analysis.category_importance.items():
            # Base weight from overall importance
            base_weight = importance.overall_importance

            # Boost for very close categories
            if importance.is_very_close:
                base_weight *= 1.5
            elif importance.is_close:
                base_weight *= 1.2

            # Boost for scarce categories
            if importance.scarcity_score > 0.7:
                base_weight *= 1.3

            # Normalize to reasonable range (0.5 - 3.0)
            weight = max(0.5, min(3.0, base_weight * 2.0))

            weights[category] = weight

        return weights
