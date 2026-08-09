"""Data models for performance analysis."""

from dataclasses import dataclass
from typing import Dict, List

from fantasy_hockey.core.models import PlayerStats


@dataclass
class PlayerPerformanceProfile:
    """Comprehensive player performance profile with trends and consistency."""

    player_id: int
    player_name: str

    # Season stats
    season_stats: PlayerStats

    # Recent performance (last 3 weeks)
    recent_weeks: List[PlayerStats]

    # Trend indicators
    is_hot_streak: bool = False  # Recent performance > season average
    is_cold_streak: bool = False  # Recent performance < season average
    trend_strength: float = 0.0  # How strong the trend is (-1 to 1)

    # Trend direction (Step 2.1.2: Advanced Trend Detection)
    trend_direction: str = "stable"  # "accelerating", "decelerating", or "stable"
    trend_acceleration: float = 0.0  # Rate of change in performance (-1 to 1)

    # Consistency metrics
    consistency_score: float = 0.0  # 0-1, higher = more consistent
    variance_by_category: Dict[str, float] = None

    # Sample size confidence (NEW in Step 1.2)
    sample_confidence: float = 0.0  # 0.0-1.0, based on recent games count
    confidence_level: str = "low"  # "low", "medium", or "high"
    recent_games_count: int = 0  # Total games in recent period

    # Weighted projections
    weighted_per_game: Dict[str, float] = None  # Recent-weighted averages

    # Contextual adjustments (Step 2.1.4)
    contextual_adjustments: Dict[str, float] = None  # Adjustment factors applied
    home_games_pct: float = 0.0  # % of upcoming games at home
    avg_rest_days: float = 0.0  # Average rest days between games

    def __post_init__(self):
        """Initialize computed fields."""
        if self.variance_by_category is None:
            self.variance_by_category = {}
        if self.weighted_per_game is None:
            self.weighted_per_game = {}
        if self.contextual_adjustments is None:
            self.contextual_adjustments = {}
