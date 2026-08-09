"""
Goalie analysis data models and constants.

Shared data structures used by goalie_analyzer and goalie_streaming modules.
"""

from dataclasses import dataclass, field
from typing import List, Optional


# ============================================================================
# Constants
# ============================================================================

# Workload thresholds
STARTER_THRESHOLD = 0.60  # 60%+ of team games = starter
BACKUP_THRESHOLD = 0.35   # 35%+ of team games = backup (but not starter)
# Below 35% = third-string/emergency

# Games per week classification
HIGH_WORKLOAD_GPW = 2.5   # 2.5+ games per week = heavy workload
NORMAL_WORKLOAD_GPW = 1.8 # 1.8-2.5 games per week = normal starter load
LOW_WORKLOAD_GPW = 1.0    # 1.0-1.8 games per week = backup/split

# Historical window for workload analysis
WORKLOAD_WEEKS = 4  # Look at last 4 weeks for recent workload


# ============================================================================
# Data Models
# ============================================================================

@dataclass
class GoalieWorkload:
    """Goalie workload analysis."""

    player_id: int
    player_name: str
    team: str

    # Classification
    role: str  # "Starter", "Backup", "1A", "1B", "3rd String"
    confidence: float  # 0.0-1.0 confidence in classification

    # Games played metrics
    games_played_season: int
    games_played_recent: int  # Last 4 weeks
    team_games_season: int
    team_games_recent: int

    # Workload rates
    season_start_pct: float  # % of team games started (season)
    recent_start_pct: float  # % of team games started (recent)
    games_per_week_season: float
    games_per_week_recent: float

    # Workload trend
    workload_trend: str  # "Increasing", "Decreasing", "Stable"
    workload_change_pct: float  # % change from season avg to recent

    # Fatigue indicators
    is_overworked: bool  # Heavy recent workload
    rest_days_avg: float  # Average days between starts
    back_to_back_count: int  # B2B starts in recent period

    # Usage notes
    notes: List[str] = field(default_factory=list)


@dataclass
class TandemSituation:
    """Tandem goalie situation analysis."""

    team: str
    situation_type: str  # "Clear Starter", "1A/1B", "Platoon", "Uncertain"

    # Primary goalie
    primary_goalie: Optional[str] = None
    primary_start_pct: float = 0.0

    # Secondary goalie
    secondary_goalie: Optional[str] = None
    secondary_start_pct: float = 0.0

    # Third string (if relevant)
    third_goalie: Optional[str] = None

    # Pattern analysis
    rest_based: bool = False  # Do they alternate based on rest?
    opponent_based: bool = False  # Do they split based on opponent quality?
    hot_hand: bool = False  # Is playing time driven by recent performance?

    # Notes
    analysis: str = ""


@dataclass
class QualityOfStart:
    """Quality of start metric for a goalie."""

    player_id: int
    player_name: str

    # Team defense quality
    team_goals_against_per_game: float
    team_defensive_rank: int  # 1-32 ranking

    # Expected vs actual
    expected_save_pct: float  # Based on team defense
    actual_save_pct: float
    save_pct_over_expected: float  # GSAA-like metric

    # Upcoming schedule quality
    next_opponents: List[str] = field(default_factory=list)
    schedule_difficulty: str = "Average"  # "Easy", "Average", "Hard"

    # Quality score (0-100)
    quality_score: float = 50.0


@dataclass
class GoalieStreamingRecommendation:
    """Streaming recommendation for a goalie."""

    player_id: int
    player_name: str
    team: str

    # Games and opponents
    games_this_week: int
    opponents: List[str]

    # Matchup quality
    opponent_goals_per_game: List[float]
    avg_opponent_strength: float  # 0-100 (lower = easier)

    # Goalie quality
    recent_save_pct: float
    recent_gaa: float
    quality_score: float

    # Availability and usage
    likely_starts: int  # Predicted starts this week
    rest_advantage: bool  # Well-rested vs tired opponent

    # Recommendation
    streaming_score: float  # 0-100 overall streaming value
    recommendation: str  # "Strong Add", "Good Stream", "Risky", "Avoid"
    reasoning: List[str] = field(default_factory=list)
