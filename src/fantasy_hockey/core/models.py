"""Core domain models for fantasy hockey."""

from dataclasses import dataclass, field
from datetime import date
from typing import Dict, List, Optional
from enum import Enum


@dataclass
class PlayerStats:
    """Player statistics container."""

    player_id: int
    player_name: str
    team: str
    position: str
    games_played: int = 0

    # Yahoo API reference (for fetching additional data)
    player_key: Optional[str] = None  # Yahoo player key (e.g., '427.p.1234')

    # Skater stats
    goals: int = 0
    assists: int = 0
    points: int = 0
    plus_minus: int = 0
    pim: int = 0
    ppg: int = 0
    ppa: int = 0
    shg: int = 0
    sha: int = 0
    shots: int = 0
    faceoff_wins: int = 0
    hits: int = 0
    blocks: int = 0

    # Goalie stats
    wins: int = 0
    losses: int = 0
    saves: int = 0
    goals_against: int = 0
    shutouts: int = 0
    gaa: Optional[float] = None
    save_percentage: Optional[float] = None

    # Injury and roster status (IR Enhancement - Phase 1)
    status: Optional[str] = None  # IR, IR+, DTD, O, NA
    is_injured: bool = False
    selected_position: Optional[str] = None  # IR, C, LW, RW, D, G, BN, etc.

    @property
    def ppp(self) -> int:
        """Power Play Points (PPG + PPA)."""
        return self.ppg + self.ppa

    @property
    def shp(self) -> int:
        """Short-Handed Points (SHG + SHA)."""
        return self.shg + self.sha

    def get_per_game_stat(self, stat_name: str) -> float:
        """
        Calculate per-game average for a stat.

        Args:
            stat_name: Name of the stat

        Returns:
            Per-game average
        """
        if self.games_played == 0:
            return 0.0

        stat_value = getattr(self, stat_name, 0)
        if stat_value is None:
            return 0.0

        return stat_value / self.games_played

    def to_dict(self) -> Dict:
        """Convert to dictionary."""
        return {
            "player_id": self.player_id,
            "player_key": self.player_key,
            "player_name": self.player_name,
            "team": self.team,
            "position": self.position,
            "games_played": self.games_played,
            "goals": self.goals,
            "assists": self.assists,
            "points": self.points,
            "plus_minus": self.plus_minus,
            "pim": self.pim,
            "ppg": self.ppg,
            "ppa": self.ppa,
            "ppp": self.ppp,  # Composite: PPG + PPA
            "shg": self.shg,
            "sha": self.sha,
            "shp": self.shp,  # Composite: SHG + SHA
            "shots": self.shots,
            "faceoff_wins": self.faceoff_wins,
            "hits": self.hits,
            "blocks": self.blocks,
            "wins": self.wins,
            "losses": self.losses,
            "saves": self.saves,
            "goals_against": self.goals_against,
            "shutouts": self.shutouts,
            "gaa": self.gaa,
            "save_percentage": self.save_percentage,
            "status": self.status,
            "is_injured": self.is_injured,
            "selected_position": self.selected_position,
        }


@dataclass
class PlayerProjection:
    """Player projection for upcoming games."""

    player_id: int
    player_name: str
    games_remaining: int
    projected_stats: Dict[str, float]
    confidence: float = 0.0


@dataclass
class MatchupPrediction:
    """Matchup prediction result."""

    week: int
    team_name: str
    opponent_name: str
    category_predictions: Dict[str, Dict]  # {category: {team_value, opp_value, winner}}
    projected_wins: int
    projected_losses: int
    projected_ties: int
    confidence: float


@dataclass
class StreamRecommendation:
    """Stream pick recommendation."""

    player_id: int
    player_name: str
    team: str
    position: str
    games_in_period: int
    projected_value: float
    category_impacts: Dict[str, float]  # Z-score impact by category
    drop_candidates: List[str]
    reasoning: str


# ============================================================================
# Lineup Optimizer Models (Phase 1 - December 2025)
# ============================================================================


class PositionType(Enum):
    """Fantasy hockey position types."""

    C = "C"           # Center
    LW = "LW"         # Left Wing
    RW = "RW"         # Right Wing
    D = "D"           # Defense
    G = "G"           # Goalie
    UTIL = "UTIL"     # Utility (any skater)
    BN = "BN"         # Bench
    IR = "IR"         # Injured Reserve
    IR_PLUS = "IR+"   # Injured Reserve Plus


@dataclass
class PositionSlot:
    """Represents a roster position slot."""

    position: PositionType
    eligible_positions: List[PositionType]
    is_active: bool  # Active (counts for stats) vs Bench/IR

    def can_assign(self, player_position: str) -> bool:
        """
        Check if a player position is eligible for this slot.

        Args:
            player_position: Player's position(s), e.g., "C", "C,LW", "LW"

        Returns:
            True if player can fill this slot
        """
        # Handle multi-position players (e.g., "C,LW")
        player_positions = [p.strip() for p in player_position.split(',')]

        # Check if any player position matches any eligible position
        eligible_values = [e.value for e in self.eligible_positions]
        return any(pos in eligible_values for pos in player_positions)


@dataclass
class LineupSlotAssignment:
    """Assignment of a player to a specific lineup slot."""

    slot: PositionSlot
    player: PlayerStats
    expected_value: float
    is_playing_today: bool
    reasoning: str


@dataclass
class OptimizedLineup:
    """Result of lineup optimization."""

    date: str
    active_lineup: List[LineupSlotAssignment]
    bench: List[LineupSlotAssignment]
    total_expected_value: float
    expected_stats: Dict[str, float] = field(default_factory=dict)  # Category -> projected stat
    optimization_notes: List[str] = field(default_factory=list)

    @property
    def active_players(self) -> List[PlayerStats]:
        """Get list of active players."""
        return [assign.player for assign in self.active_lineup]

    @property
    def benched_players(self) -> List[PlayerStats]:
        """Get list of benched players."""
        return [assign.player for assign in self.bench]


@dataclass
class WeeklyLineupStrategy:
    """Week-long lineup strategy."""

    week_number: int
    week_start: str
    week_end: str
    daily_lineups: Dict[str, OptimizedLineup] = field(default_factory=dict)  # date -> lineup
    streaming_recommendations: List[Dict] = field(default_factory=list)
    total_games_maximized: int = 0
    expected_category_totals: Dict[str, float] = field(default_factory=dict)


class MatchupState(Enum):
    """Mutually exclusive matchup state for one category (ADR-0004).

    Derived from Standing — the signed gap between your and your opponent's
    weekly totals in units of pool σ. The sole input to marginal values.
    """

    LOSING_HUGE = "losing_huge"
    LOSING_BIG = "losing_big"
    LOSING_CLOSE = "losing_close"
    TIED = "tied"
    WINNING_CLOSE = "winning_close"
    WINNING_BIG = "winning_big"


def matchup_state(standing: float) -> MatchupState:
    """Map a σ-based standing to its exclusive MatchupState.

    Bands live in constants (STANDING_*_MAX_SIGMA). There is no WINNING_HUGE —
    beyond winning-big the marginal value is already floor-level.
    """
    from fantasy_hockey.config.constants import (
        STANDING_BIG_MAX_SIGMA,
        STANDING_CLOSE_MAX_SIGMA,
        STANDING_TIED_MAX_SIGMA,
    )

    magnitude = abs(standing)

    if magnitude <= STANDING_TIED_MAX_SIGMA:
        return MatchupState.TIED

    if standing < 0:
        if magnitude <= STANDING_CLOSE_MAX_SIGMA:
            return MatchupState.LOSING_CLOSE
        if magnitude <= STANDING_BIG_MAX_SIGMA:
            return MatchupState.LOSING_BIG
        return MatchupState.LOSING_HUGE

    if magnitude <= STANDING_CLOSE_MAX_SIGMA:
        return MatchupState.WINNING_CLOSE
    return MatchupState.WINNING_BIG


@dataclass
class MatchupContext:
    """Canonical matchup context (CONTEXT.md glossary) — the single carrier of
    matchup state shared by the waiver analyzer, lineup optimizer, and trade
    analyzer. One marginal-value system for all consumers (H.2 / ADR-0002).
    """

    current_week: int = 0
    your_roster: List["PlayerStats"] = field(default_factory=list)
    opponent_roster: List["PlayerStats"] = field(default_factory=list)

    # Category standings (positive = winning, negative = losing).
    # Its keys are the league's scored categories — the source of truth
    # for what gets z-scored (ADR-0002).
    category_standings: Dict[str, float] = field(default_factory=dict)

    close_categories: List[str] = field(default_factory=list)
    losing_categories: List[str] = field(default_factory=list)
    winning_categories: List[str] = field(default_factory=list)

    # Categories opponent is weak in
    opponent_weaknesses: List[str] = field(default_factory=list)

    # Category importance analysis (includes realism scores)
    category_importance: Optional[Dict] = None

    def marginal_values(self, playoff_mode: bool = False) -> Dict[str, float]:
        """Marginal value per category given the current matchup state.

        Categories being lost narrowly are MOST valuable (can flip them);
        categories being won big are LEAST valuable (already won). Playoff
        mode amplifies flippable categories.

        Standing (σ units, ADR-0004) is canonical when present; contexts built
        with only category lists (e.g. lineup optimization) fall back to
        list-membership states.
        """
        from fantasy_hockey.config.constants import (
            CATEGORY_MARGINAL_VALUES,
            PLAYOFF_CATEGORY_MARGINAL_VALUES,
        )

        source = (
            PLAYOFF_CATEGORY_MARGINAL_VALUES if playoff_mode
            else CATEGORY_MARGINAL_VALUES
        )

        marginals: Dict[str, float] = {}
        all_categories = set(self.category_standings) | set(
            self.losing_categories + self.close_categories + self.winning_categories
        )

        for category in all_categories:
            standing = self.category_standings.get(category)

            if standing is not None:
                state = matchup_state(standing)
            elif category in self.losing_categories:
                state = MatchupState.LOSING_CLOSE
            elif category in self.close_categories:
                state = MatchupState.TIED
            else:
                state = MatchupState.WINNING_CLOSE

            marginals[category] = source[state.value]

        return marginals
