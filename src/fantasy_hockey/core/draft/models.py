"""Draft companion domain models."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from typing import Any
from uuid import uuid4

from fantasy_hockey.core.context import LeagueContext


def utc_now_iso() -> str:
    """Return a UTC timestamp suitable for JSON persistence."""
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


@dataclass
class DraftPick:
    """A single completed draft pick."""

    pick_number: int
    round: int
    round_pick: int
    team_key: str
    team_name: str
    player_key: str
    player_name: str
    positions: tuple[str, ...] = field(default_factory=tuple)
    nhl_team: str = ""
    source: str = "manual"
    source_timestamp: str = field(default_factory=utc_now_iso)
    inserted_at: str = field(default_factory=utc_now_iso)

    def to_dict(self) -> dict[str, Any]:
        data = asdict(self)
        data["positions"] = list(self.positions)
        return data

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "DraftPick":
        payload = dict(data)
        payload["positions"] = tuple(payload.get("positions") or ())
        return cls(**payload)


@dataclass
class DraftPlayerProjection:
    """A draftable player's projection and base draft value."""

    player_key: str
    player_name: str
    eligible_positions: tuple[str, ...]
    nhl_team: str = ""
    projection_source: str = ""
    projected_games: float = 0.0
    category_projections: dict[str, float] = field(default_factory=dict)
    category_z_scores: dict[str, float] = field(default_factory=dict)
    base_value: float = 0.0
    replacement_value: float = 0.0
    risk_adjusted_value: float = 0.0
    adp: float | None = None
    market_rank: int | None = None
    tier: int | None = None
    risk_flags: tuple[str, ...] = field(default_factory=tuple)

    def to_dict(self) -> dict[str, Any]:
        data = asdict(self)
        data["eligible_positions"] = list(self.eligible_positions)
        data["risk_flags"] = list(self.risk_flags)
        return data

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "DraftPlayerProjection":
        payload = dict(data)
        payload["eligible_positions"] = tuple(payload.get("eligible_positions") or ())
        payload["risk_flags"] = tuple(payload.get("risk_flags") or ())
        return cls(**payload)


@dataclass
class DraftTeamState:
    """Current roster/build state for a fantasy team in the draft."""

    team_key: str
    team_name: str = ""
    picks: tuple[DraftPick, ...] = field(default_factory=tuple)
    filled_slots: dict[str, int] = field(default_factory=dict)
    open_slots: dict[str, int] = field(default_factory=dict)
    category_totals: dict[str, float] = field(default_factory=dict)
    category_z: dict[str, float] = field(default_factory=dict)
    position_exposure: dict[str, int] = field(default_factory=dict)
    goalie_exposure: int = 0
    stack_candidates: tuple[str, ...] = field(default_factory=tuple)
    risk_profile: dict[str, Any] = field(default_factory=dict)


@dataclass
class DraftRecommendation:
    """Explainable recommendation for a draft pick."""

    player_key: str
    rank: int = 0
    draft_score: float = 0.0
    player_name: str = ""
    positions: tuple[str, ...] = field(default_factory=tuple)
    nhl_team: str = ""
    base_value: float = 0.0
    replacement_value: float = 0.0
    scarcity_bonus: float = 0.0
    tier_dropoff_bonus: float = 0.0
    roster_fit_bonus: float = 0.0
    category_fit_bonus: float = 0.0
    adp_value_bonus: float = 0.0
    opponent_denial_bonus: float = 0.0
    stack_fit_bonus: float = 0.0
    stack_denial_bonus: float = 0.0
    risk_penalty: float = 0.0
    overbuild_penalty: float = 0.0
    opportunity_cost_penalty: float = 0.0
    why: tuple[str, ...] = field(default_factory=tuple)
    warnings: tuple[str, ...] = field(default_factory=tuple)


@dataclass
class DraftSyncState:
    """Status for external draft sync such as Yahoo polling."""

    source: str = "manual"
    status: str = "idle"
    last_poll_at: str | None = None
    last_success_at: str | None = None
    last_error: str = ""
    imported_pick_count: int = 0


@dataclass
class DraftSession:
    """Complete draft-night state."""

    league_context: LeagueContext
    draft_order: tuple[str, ...]
    user_team_key: str
    session_id: str = field(default_factory=lambda: f"draft_{uuid4().hex[:12]}")
    current_pick: int = 1
    current_round: int = 1
    status: str = "created"
    source_mode: str = "manual"
    created_at: str = field(default_factory=utc_now_iso)
    updated_at: str = field(default_factory=utc_now_iso)
    picks: list[DraftPick] = field(default_factory=list)
    manual_overrides: list[dict[str, Any]] = field(default_factory=list)
    sync_state: DraftSyncState = field(default_factory=DraftSyncState)

    @property
    def num_teams(self) -> int:
        return len(self.draft_order)

    def touch(self) -> None:
        self.updated_at = utc_now_iso()

    def to_dict(self) -> dict[str, Any]:
        data = asdict(self)
        data["league_context"] = _league_context_to_dict(self.league_context)
        data["draft_order"] = list(self.draft_order)
        data["picks"] = [pick.to_dict() for pick in self.picks]
        data["sync_state"] = asdict(self.sync_state)
        return data

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "DraftSession":
        payload = dict(data)
        payload["league_context"] = _league_context_from_dict(payload["league_context"])
        payload["draft_order"] = tuple(payload.get("draft_order") or ())
        payload["picks"] = [DraftPick.from_dict(pick) for pick in payload.get("picks", [])]
        payload["sync_state"] = DraftSyncState(**payload.get("sync_state", {}))
        return cls(**payload)


def _league_context_to_dict(context: LeagueContext) -> dict[str, Any]:
    data = asdict(context)
    data["stat_categories"] = list(context.stat_categories)
    data["roster_slots"] = [asdict(slot) for slot in context.roster_slots]
    return data


def _league_context_from_dict(data: dict[str, Any]) -> LeagueContext:
    from fantasy_hockey.core.context import RosterSlot

    payload = dict(data)
    payload["stat_categories"] = tuple(payload.get("stat_categories") or ())
    payload["roster_slots"] = tuple(
        RosterSlot(**slot) for slot in payload.get("roster_slots", [])
    )
    return LeagueContext(**payload)
