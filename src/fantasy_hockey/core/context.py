"""Shared league context models.

LeagueContext keeps Yahoo league settings in one place so analyzers and draft
tools do not need to hardcode scoring categories or roster slots.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


YAHOO_STAT_ID_TO_CATEGORY = {
    1: "G",
    2: "A",
    3: "PTS",
    4: "+/-",
    5: "PIM",
    6: "PPG",
    7: "PPA",
    8: "PPP",
    14: "SOG",
    16: "FW",
    19: "W",
    25: "SV",
    26: "SV%",
    27: "SHO",
    31: "HIT",
    32: "BLK",
}


@dataclass(frozen=True)
class RosterSlot:
    """A fantasy roster slot definition from league settings."""

    position: str
    count: int

    @property
    def is_active(self) -> bool:
        """Whether the slot contributes to scoring when filled."""
        return self.position not in {"BN", "IR", "IR+"}


@dataclass(frozen=True)
class LeagueContext:
    """Normalized league settings used by strategy engines."""

    league_key: str
    league_name: str = ""
    team_key: str = ""
    team_name: str = ""
    season: str = ""
    game_key: str = ""
    scoring_type: str = ""
    stat_categories: tuple[str, ...] = field(default_factory=tuple)
    roster_slots: tuple[RosterSlot, ...] = field(default_factory=tuple)
    num_teams: int = 0
    draft_type: str = "snake"
    current_week: int | None = None
    settings_source: str = "manual"

    @classmethod
    def from_yahoo(
        cls,
        league: dict[str, Any] | None = None,
        settings: dict[str, Any] | None = None,
        team: dict[str, Any] | None = None,
    ) -> "LeagueContext":
        """Build a context from Yahoo league/team/settings dictionaries."""
        league = league or {}
        settings = settings or {}
        team = team or {}

        categories = []
        for stat in settings.get("stat_categories", []):
            if not stat.get("enabled", False):
                continue
            if stat.get("is_only_display_stat", False):
                continue

            stat_id = stat.get("stat_id")
            category = YAHOO_STAT_ID_TO_CATEGORY.get(stat_id) or stat.get("name")
            if category:
                categories.append(category)

        roster_slots = []
        for slot in settings.get("roster_positions", []):
            position = slot.get("position")
            count = slot.get("count")
            if position and count is not None:
                roster_slots.append(RosterSlot(position=position, count=int(count)))

        league_key = (
            league.get("league_key")
            or settings.get("league_key")
            or team.get("league_key")
            or ""
        )
        team_key = team.get("team_key") or ""

        return cls(
            league_key=league_key,
            league_name=league.get("name", ""),
            team_key=team_key,
            team_name=team.get("name", ""),
            season=str(league.get("season", "") or ""),
            game_key=_game_key_from_league_key(league_key),
            scoring_type=league.get("scoring_type", ""),
            stat_categories=tuple(categories),
            roster_slots=tuple(roster_slots),
            num_teams=int(league.get("num_teams") or 0),
            draft_type=settings.get("draft_type") or "snake",
            current_week=league.get("current_week"),
            settings_source="yahoo",
        )

    @property
    def roster_slot_counts(self) -> dict[str, int]:
        """Return roster slots as a position -> count mapping."""
        counts: dict[str, int] = {}
        for slot in self.roster_slots:
            counts[slot.position] = counts.get(slot.position, 0) + slot.count
        return counts

    @property
    def active_roster_slots(self) -> tuple[RosterSlot, ...]:
        """Return only slots that count toward active scoring."""
        return tuple(slot for slot in self.roster_slots if slot.is_active)


def _game_key_from_league_key(league_key: str) -> str:
    """Extract Yahoo game key from a league key like '427.l.12345'."""
    return league_key.split(".", 1)[0] if league_key else ""

