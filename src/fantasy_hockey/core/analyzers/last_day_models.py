"""Data models for last-day-of-matchup (gameday) analysis."""

from dataclasses import dataclass, field
from enum import Enum
from typing import Dict, List, Optional

from fantasy_hockey.core.models import PlayerStats


class CategoryStatus(str, Enum):
    LOCKED_WIN = "LOCKED_WIN"
    PROTECT = "PROTECT"
    FLIP_TARGET = "FLIP_TARGET"
    CONCEDE = "CONCEDE"


@dataclass
class PlayerContribution:
    """Expected one-game contribution for a player playing today."""

    player: PlayerStats
    per_game_rates: Dict[str, float]
    gameday_leverage: float  # sum of per-game rates in actionable categories
    is_goalie: bool = False
    helps_categories: List[str] = field(default_factory=list)


@dataclass
class CategoryClassification:
    """Classification and context for a single category."""

    category: str
    status: CategoryStatus
    your_value: float
    opponent_value: float
    margin: float  # positive = winning
    your_today_potential: float
    opponent_today_potential: float
    action: str  # human-readable action text


@dataclass
class GoalieGamedayRec:
    """Start/sit recommendation for a goalie on gameday."""

    player: PlayerStats
    plays_today: bool
    is_b2b: bool
    recommendation: str  # "START", "SIT", "LIKELY_BACKUP"
    reasoning: List[str]
    categories_helped: List[str] = field(default_factory=list)
    categories_risked: List[str] = field(default_factory=list)


@dataclass
class OpponentIntel:
    """Opponent intelligence for the gameday."""

    recent_adds: List[Dict]
    recent_drops: List[Dict]
    players_today: List[PlayerContribution]
    streaming_adds_today: List[str]  # names of recently added players who play today


@dataclass
class StreamingTarget:
    """A free agent available for today-only streaming."""

    player: PlayerStats
    per_game_rates: Dict[str, float]
    helps_categories: List[str]
    leverage_score: float


@dataclass
class StreamingStrategy:
    """Strategic last-day pickup plan: which categories to target and which FAs to add."""

    is_feasible: bool  # Can we still win via streaming?
    wins_needed: int
    current_wins: int
    majority: int
    path_description: str  # e.g., "Flip PTS, SV + Win PPG, SHO ties"
    target_categories: List[str]  # Categories to target (ordered by priority)
    stretch_targets: List[str]  # Close CONCEDEs that could flip with a good add
    recommended_adds: List[StreamingTarget]  # Top N FAs (N = adds_remaining)
    adds_remaining: int
    difficulty: str  # "POSSIBLE", "TOUGH", "LONGSHOT"


@dataclass
class GamedayAnalysis:
    """Complete gameday analysis result."""

    classifications: Dict[str, CategoryClassification]
    locked_wins: int
    locked_losses: int
    in_play: int  # PROTECT + FLIP_TARGET

    your_players_today: List[PlayerContribution]
    your_players_not_playing: List[PlayerStats]

    goalie_recommendations: List[GoalieGamedayRec]
    opponent_intel: OpponentIntel
    streaming_targets: List[StreamingTarget]
    adds_remaining: int
    is_last_day: bool
    current_score: str  # e.g., "6-9"
    wins_needed: int  # how many more category wins needed to win matchup
    streaming_strategy: Optional[StreamingStrategy] = None
