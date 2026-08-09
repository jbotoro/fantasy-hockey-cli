"""Tests for League Intelligence observation schema (spec §1, issue I.1).

Seven immutable observation tables + insert-or-ignore write semantics
(ADR-0005: observations are never edited after write).
"""

import pytest
from sqlalchemy import create_engine, inspect
from sqlalchemy.orm import sessionmaker

from fantasy_hockey.db.models import Base
from fantasy_hockey.db.intel_models import (
    IntelDraftPick,
    IntelManager,
    IntelMatchupResult,
    IntelProjectionSnapshot,
    IntelRosterSnapshot,
    IntelTeamSeason,
    IntelTransaction,
)
from fantasy_hockey.services.intel_store import (
    insert_observations,
    upsert_projection_snapshot,
)

EXPECTED_TABLES = {
    "intel_managers",
    "intel_team_seasons",
    "intel_matchup_results",
    "intel_transactions",
    "intel_draft_picks",
    "intel_roster_snapshots",
    "intel_projection_snapshots",
}


@pytest.fixture
def session():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine)
    session = factory()
    yield session
    session.close()


class TestSchema:
    def test_all_observation_tables_created(self, session):
        inspector = inspect(session.get_bind())
        assert EXPECTED_TABLES <= set(inspector.get_table_names())


class TestRoundTrips:
    def test_matchup_result_roundtrip(self, session):
        row = {
            "season": "2025", "week": 5, "team_key": "465.l.35638.t.3",
            "opponent_team_key": "465.l.35638.t.7", "category": "SOG",
            "value": 112.0, "opponent_value": 98.0, "outcome": "won",
            "is_playoffs": False, "is_consolation": False,
        }
        inserted = insert_observations(session, IntelMatchupResult, [row])
        session.commit()

        assert inserted == 1
        stored = session.query(IntelMatchupResult).one()
        assert stored.outcome == "won"
        assert stored.value == 112.0

    def test_transaction_row_per_player_movement(self, session):
        base = {
            "season": "2025", "transaction_key": "465.l.35638.tr.101",
            "type": "add/drop", "timestamp_utc": 1730000000,
            "source_type": "freeagents", "source_team_key": None,
            "destination_type": "team",
            "destination_team_key": "465.l.35638.t.3", "faab_bid": 7,
        }
        rows = [
            {**base, "player_key": "465.p.5001"},
            {**base, "player_key": "465.p.5002"},
        ]
        assert insert_observations(session, IntelTransaction, rows) == 2


class TestImmutability:
    def test_duplicate_observations_ignored(self, session):
        row = {
            "season": "2025", "week": 5, "team_key": "465.l.35638.t.3",
            "opponent_team_key": "465.l.35638.t.7", "category": "G",
            "value": 10.0, "opponent_value": 8.0, "outcome": "won",
            "is_playoffs": False, "is_consolation": False,
        }
        first = insert_observations(session, IntelMatchupResult, [row])
        session.commit()

        # Same unique key, different value: must be IGNORED, never updated
        conflicting = {**row, "value": 99.0}
        second = insert_observations(session, IntelMatchupResult, [conflicting])
        session.commit()

        assert first == 1
        assert second == 0
        stored = session.query(IntelMatchupResult).one()
        assert stored.value == 10.0  # original wins — observations are immutable

    def test_draft_pick_duplicate_ignored(self, session):
        row = {
            "season": "2025", "pick": 1, "round": 1,
            "team_key": "465.l.35638.t.1", "player_key": "465.p.7000",
            "cost": None,
        }
        assert insert_observations(session, IntelDraftPick, [row]) == 1
        session.commit()
        assert insert_observations(session, IntelDraftPick, [row]) == 0


class TestProjectionSnapshotUpsert:
    """The ONE sanctioned same-key overwrite (issue I.2): re-running predict in
    the same week updates that week's snapshot; past weeks stay untouched."""

    def test_same_key_upserts(self, session):
        upsert_projection_snapshot(
            session, season="2026", week=3, category="G",
            projected_value=11.5, model_version="phase-h-1",
        )
        session.commit()
        upsert_projection_snapshot(
            session, season="2026", week=3, category="G",
            projected_value=12.0, model_version="phase-h-1",
        )
        session.commit()

        stored = session.query(IntelProjectionSnapshot).one()
        assert stored.projected_value == 12.0

    def test_different_week_is_new_row(self, session):
        for week in (3, 4):
            upsert_projection_snapshot(
                session, season="2026", week=week, category="G",
                projected_value=10.0, model_version="phase-h-1",
            )
        session.commit()

        assert session.query(IntelProjectionSnapshot).count() == 2

    def test_different_model_version_is_new_row(self, session):
        for version in ("phase-h-1", "phase-h-2"):
            upsert_projection_snapshot(
                session, season="2026", week=3, category="G",
                projected_value=10.0, model_version=version,
            )
        session.commit()

        assert session.query(IntelProjectionSnapshot).count() == 2
