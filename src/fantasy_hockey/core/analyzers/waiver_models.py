"""Data models and helpers for enhanced waiver analysis.

Shared data structures used by enhanced_waiver_analyzer module.
"""

import statistics
from dataclasses import dataclass
from math import sqrt
from typing import Any, Dict, List, Optional

from fantasy_hockey.config.constants import (
    AVERAGE_TYPE_CATEGORIES,
    DEFAULT_GAMES_PER_WEEK,
    GOALIE_CATEGORY_SET,
    GOALIE_STARTER_COUNT,
    INVERTED_STATS,
    SKATER_STARTER_COUNT,
)

# Canonical MatchupContext lives in core.models (H.2) — re-exported here so
# existing `from ...waiver_models import MatchupContext` imports keep working.
from fantasy_hockey.core.models import (
    MatchupContext,
    MatchupState,
    PlayerStats,
    matchup_state,
)
from fantasy_hockey.core.scorers.z_score import ZScoreCalculator

__all__ = [
    "MatchupContext",
    "EnhancedWaiverRecommendation",
    "create_matchup_context",
]


@dataclass
class EnhancedWaiverRecommendation:
    """Enhanced recommendation with comprehensive scoring breakdown."""

    player: PlayerStats

    # Scoring components
    base_value: float  # Z-score composite
    schedule_score: float  # Games x quality
    recent_form_score: float  # Recent performance boost/penalty
    category_alignment_score: float  # How well it fills your needs
    opponent_target_score: float  # Targets opponent weaknesses

    # Total score
    total_score: float

    # Context
    games_this_week: int
    is_hot_streak: bool
    is_cold_streak: bool
    trend_direction: str  # "accelerating", "decelerating", or "stable"
    trend_acceleration: float  # Rate of change (-1 to 1)
    consistency_score: float

    # Category impacts
    category_impacts: Dict[str, float]

    # Drop recommendation
    best_drop_candidate: Optional[str]
    drop_candidate_value: float
    net_value_gain: float  # Total score - drop value

    # Reasoning
    primary_reason: str
    detailed_reasoning: List[str]

    # Long-term value considerations (Jan 2026) - fields with defaults must come last
    drop_season_value: float = 0.0  # Season z-score of player being dropped
    drop_is_high_value: bool = False  # Warning flag: dropping a valuable player
    drop_warning: Optional[str] = None  # Warning message if applicable

    # Position slot simulation (Feb 2026)
    startable_games: Optional[int] = None  # Games where player can actually be started
    bench_games: int = 0  # Games where player would ride bench due to slot conflicts
    slot_warning: Optional[str] = None  # Warning if not all games startable

    # Multi-week value (Feb 2026)
    future_games: Optional[List[int]] = None  # Games per week for next 2 weeks [week2, week3]
    hold_classification: Optional[str] = None  # "Stream", "Hold", or None

    # Trending players (Feb 2026)
    is_trending: bool = False  # True if player is being added frequently across the league

    # Category impact summary (Mar 2026)
    category_wins_impact: int = 0  # Count of swing categories (losing/close) this player helps

    # Plays today indicator (Mar 2026)
    plays_today: bool = False  # True if player's team has a game today

    # Raw projected stats for display (Mar 2026 — Bug #1 fix)
    projected_stats: Optional[Dict[str, float]] = None  # per_game * games (no marginal weighting)

    # Inactivity detection (Mar 2026 — Bug #3/#4 fix)
    is_inactive: bool = False  # True if player has near-zero recent activity


def _estimate_weekly_sigma(
    players: List[PlayerStats],
    category: str,
    mean_weekly_total: float = 0.0,
) -> float:
    """Estimate σ of weekly team totals for one category (ADR-0004).

    Counting categories: weekly team totals are approximately Poisson, so
    σ ≈ √(mean weekly total) — within-week variance dominates and a
    cross-player estimator would badly understate it. Average-type categories
    (SV%, GAA): the team value is an average of player rates, so
    σ_team ≈ σ_player / √n_goalies from the pool spread.
    """
    if category not in AVERAGE_TYPE_CATEGORIES:
        return sqrt(mean_weekly_total) if mean_weekly_total > 0 else 0.0

    stat_field = ZScoreCalculator._map_category_to_stat(category)
    is_goalie_category = category in GOALIE_CATEGORY_SET

    values: List[float] = []
    for player in players:
        is_goalie = player.position == "G"
        if is_goalie != is_goalie_category or player.games_played == 0:
            continue

        raw = getattr(player, stat_field, None)
        if raw is None:
            continue

        values.append(float(raw))

    if len(values) < 2:
        return 0.0

    player_sigma = statistics.stdev(values)
    starter_count = (
        GOALIE_STARTER_COUNT if is_goalie_category else SKATER_STARTER_COUNT
    )

    return player_sigma / sqrt(starter_count)


def create_matchup_context(
    current_week: int,
    your_roster: List[PlayerStats],
    opponent_roster: List[PlayerStats],
    your_projections: Dict[str, float],
    opponent_projections: Dict[str, float],
    categories: List[str],
    category_importance: Optional[Dict[str, Any]] = None
) -> MatchupContext:
    """
    Create matchup context from projection data.

    Standing is σ-based (ADR-0004): (yours − theirs) / pool σ of weekly team
    totals, sign-flipped for inverted stats. Category lists are DERIVED from
    the exclusive matchup states, so lists and standings can never disagree.

    Args:
        current_week: Current week number
        your_roster: Your team roster
        opponent_roster: Opponent's roster
        your_projections: Your projected category totals
        opponent_projections: Opponent's projected category totals
        categories: The league's scored categories (source of truth, ADR-0002)
        category_importance: Category importance analysis (includes realism scores)

    Returns:
        MatchupContext object
    """
    pool = your_roster + opponent_roster

    category_standings: Dict[str, float] = {}
    close_categories: List[str] = []
    losing_categories: List[str] = []
    winning_categories: List[str] = []
    opponent_weaknesses: List[str] = []

    losing_states = {
        MatchupState.LOSING_CLOSE,
        MatchupState.LOSING_BIG,
        MatchupState.LOSING_HUGE,
    }
    winning_states = {MatchupState.WINNING_CLOSE, MatchupState.WINNING_BIG}

    for category in categories:
        your_val = your_projections.get(category, 0.0)
        opp_val = opponent_projections.get(category, 0.0)

        diff = your_val - opp_val
        if category in INVERTED_STATS:
            diff = -diff  # Lower is better: a lower value means winning

        mean_total = (abs(your_val) + abs(opp_val)) / 2.0
        sigma = _estimate_weekly_sigma(pool, category, mean_weekly_total=mean_total)
        standing = diff / sigma if sigma > 0 else 0.0
        category_standings[category] = standing

        state = matchup_state(standing)
        if state in losing_states:
            losing_categories.append(category)
        elif state is MatchupState.TIED:
            close_categories.append(category)
        else:
            winning_categories.append(category)

        if state is MatchupState.WINNING_BIG:
            opponent_weaknesses.append(category)

    return MatchupContext(
        current_week=current_week,
        your_roster=your_roster,
        opponent_roster=opponent_roster,
        category_standings=category_standings,
        close_categories=close_categories,
        losing_categories=losing_categories,
        winning_categories=winning_categories,
        opponent_weaknesses=opponent_weaknesses,
        category_importance=category_importance  # Pass through realism scores!
    )
