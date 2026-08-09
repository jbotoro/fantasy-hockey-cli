"""Tests for projection-snapshot persistence (spec §3, issue I.2).

Every `matchup predict` run banks its per-category projections as observations
— the raw material for self-calibration learning.
"""

from datetime import date

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from fantasy_hockey.config.constants import PROJECTION_MODEL_VERSION
from fantasy_hockey.db.intel_models import IntelProjectionSnapshot
from fantasy_hockey.db.models import Base
from fantasy_hockey.services.projection_snapshot_service import (
    current_season,
    persist_projection_snapshots,
)


class FakePrediction:
    """Minimal stand-in for MatchupPrediction."""

    def __init__(self, category_predictions):
        self.category_predictions = category_predictions


@pytest.fixture
def session():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine)
    session = factory()
    yield session
    session.close()


class TestCurrentSeason:
    @pytest.mark.parametrize(
        "today, expected",
        [
            (date(2026, 8, 8), "2026"),    # off-season -> upcoming season
            (date(2026, 10, 15), "2026"),  # season underway
            (date(2027, 3, 20), "2026"),   # same season, following calendar year
            (date(2027, 8, 1), "2027"),    # next season begins
        ],
    )
    def test_season_boundaries(self, today: date, expected: str):
        assert current_season(today) == expected


class TestPersistence:
    def test_writes_one_row_per_category(self, session):
        prediction = FakePrediction({
            "G": {"team_value": 11.5, "opponent_value": 9.0},
            "SOG": {"team_value": 110.0, "opponent_value": 95.0},
        })

        written = persist_projection_snapshots(
            prediction, week=3, session=session, today=date(2026, 11, 1)
        )
        session.commit()

        assert written == 2
        rows = session.query(IntelProjectionSnapshot).all()
        by_cat = {r.category: r for r in rows}
        assert by_cat["G"].projected_value == 11.5
        assert by_cat["G"].season == "2026"
        assert by_cat["G"].week == 3
        assert by_cat["G"].model_version == PROJECTION_MODEL_VERSION

    def test_rerun_same_week_updates_not_duplicates(self, session):
        first = FakePrediction({"G": {"team_value": 10.0, "opponent_value": 9.0}})
        second = FakePrediction({"G": {"team_value": 12.5, "opponent_value": 9.0}})

        persist_projection_snapshots(first, week=3, session=session, today=date(2026, 11, 1))
        session.commit()
        persist_projection_snapshots(second, week=3, session=session, today=date(2026, 11, 3))
        session.commit()

        rows = session.query(IntelProjectionSnapshot).all()
        assert len(rows) == 1
        assert rows[0].projected_value == 12.5

    def test_missing_team_value_skipped(self, session):
        prediction = FakePrediction({
            "G": {"team_value": 10.0, "opponent_value": 9.0},
            "SV%": {"opponent_value": 0.9},  # no team_value — skip, don't crash
        })

        written = persist_projection_snapshots(
            prediction, week=3, session=session, today=date(2026, 11, 1)
        )

        assert written == 1

    def test_empty_prediction_writes_nothing(self, session):
        written = persist_projection_snapshots(
            FakePrediction({}), week=3, session=session, today=date(2026, 11, 1)
        )

        assert written == 0
