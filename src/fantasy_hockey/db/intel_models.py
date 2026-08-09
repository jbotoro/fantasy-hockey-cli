"""League Intelligence observation tables (spec §1, ADR-0005).

Observations mirror Yahoo data (or our own emitted predictions) and are
IMMUTABLE — never edited after write. All writes go through
services.intel_store (insert-or-ignore), never raw session updates. Everything
derived (profiles, norms, adjustments) recomputes from these tables and is
disposable.
"""

from datetime import datetime, timezone

from sqlalchemy import (
    Boolean,
    Column,
    Date,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    String,
    UniqueConstraint,
)

from fantasy_hockey.db.models import Base


class IntelManager(Base):
    """A league member, keyed on Yahoo account guid (or synthetic fallback)."""

    __tablename__ = "intel_managers"

    guid = Column(String(64), primary_key=True)
    display_name = Column(String(100), default="")
    is_synthetic = Column(Boolean, nullable=False, default=False)
    first_season = Column(String(10))
    last_season = Column(String(10))


class IntelTeamSeason(Base):
    """One team slot in one season, attributed to a manager."""

    __tablename__ = "intel_team_seasons"

    team_key = Column(String(50), primary_key=True)  # season-unique Yahoo key
    season = Column(String(10), nullable=False, index=True)
    league_key = Column(String(50), nullable=False)
    manager_guid = Column(
        String(64), ForeignKey("intel_managers.guid"), nullable=False, index=True
    )
    team_name = Column(String(100), default="")


class IntelMatchupResult(Base):
    """One team's result in one category in one week — the ticket-07 unit.

    Carries both weekly values, so no separate weekly-team-stats table.
    """

    __tablename__ = "intel_matchup_results"
    __table_args__ = (
        UniqueConstraint("season", "week", "team_key", "category"),
    )

    id = Column(Integer, primary_key=True)
    season = Column(String(10), nullable=False, index=True)
    week = Column(Integer, nullable=False)
    team_key = Column(String(50), nullable=False, index=True)
    opponent_team_key = Column(String(50), nullable=False)
    category = Column(String(10), nullable=False)
    value = Column(Float)
    opponent_value = Column(Float)
    outcome = Column(String(10), nullable=False)  # won | lost | tied
    is_playoffs = Column(Boolean, nullable=False, default=False)
    is_consolation = Column(Boolean, nullable=False, default=False)


class IntelTransaction(Base):
    """One player movement within one league transaction."""

    __tablename__ = "intel_transactions"
    __table_args__ = (
        UniqueConstraint("transaction_key", "player_key"),
    )

    id = Column(Integer, primary_key=True)
    season = Column(String(10), nullable=False, index=True)
    transaction_key = Column(String(80), nullable=False)
    type = Column(String(30), nullable=False)
    timestamp_utc = Column(Integer, nullable=False)
    player_key = Column(String(50), nullable=False)
    source_type = Column(String(30))
    source_team_key = Column(String(50))
    destination_type = Column(String(30))
    destination_team_key = Column(String(50))
    faab_bid = Column(Integer)


class IntelDraftPick(Base):
    """One draft pick in one season."""

    __tablename__ = "intel_draft_picks"
    __table_args__ = (
        UniqueConstraint("season", "pick"),
    )

    id = Column(Integer, primary_key=True)
    season = Column(String(10), nullable=False, index=True)
    pick = Column(Integer, nullable=False)
    round = Column(Integer, nullable=False)
    team_key = Column(String(50), nullable=False, index=True)
    player_key = Column(String(50), nullable=False)
    cost = Column(Integer)  # auction leagues only


class IntelRosterSnapshot(Base):
    """One player's slot on one team's roster on one snapshot date."""

    __tablename__ = "intel_roster_snapshots"
    __table_args__ = (
        UniqueConstraint("snapshot_date", "team_key", "player_key"),
    )

    id = Column(Integer, primary_key=True)
    season = Column(String(10), nullable=False, index=True)
    week = Column(Integer, nullable=False)
    snapshot_date = Column(Date, nullable=False)
    team_key = Column(String(50), nullable=False, index=True)
    player_key = Column(String(50), nullable=False)
    selected_position = Column(String(10), nullable=False)  # C/LW/.../BN/IR


class IntelProjectionSnapshot(Base):
    """Our own model's weekly category projection, persisted at predict time.

    The ONE table with sanctioned same-key overwrite: re-running predict in
    the same week updates that week's row (via intel_store.upsert_projection_
    snapshot). Past weeks are never touched.
    """

    __tablename__ = "intel_projection_snapshots"
    __table_args__ = (
        UniqueConstraint("season", "week", "category", "model_version"),
    )

    id = Column(Integer, primary_key=True)
    season = Column(String(10), nullable=False, index=True)
    week = Column(Integer, nullable=False)
    category = Column(String(10), nullable=False)
    projected_value = Column(Float, nullable=False)
    model_version = Column(String(30), nullable=False)
    created_at = Column(
        DateTime, nullable=False, default=lambda: datetime.now(timezone.utc)
    )
