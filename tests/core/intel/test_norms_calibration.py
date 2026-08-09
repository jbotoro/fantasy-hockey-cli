"""Tests for league norms and self-calibration (spec §2, issue I.7)."""

from datetime import date

import pytest

from fantasy_hockey.config.constants import (
    INTEL_CALIBRATION_CAP,
    INTEL_MIN_SELF_WEEKS,
)
from fantasy_hockey.core.intel.norms import (
    compute_league_norms,
    compute_self_calibration,
)
from fantasy_hockey.services.intel_store import upsert_projection_snapshot
from tests.core.intel.conftest import seed_matchup_week


def _seed_g_weeks(session, values_by_week: dict, team: str = "t.1"):
    """Seed G category weeks with explicit values; opponent fixed at 8."""
    for week, value in values_by_week.items():
        seed_matchup_week(
            session, "2025", week, team, "t.2", {"G": value}, {"G": 8.0}
        )


class TestLeagueNorms:
    def test_distribution_stats(self, session):
        # 5 team-weeks of G: 6, 8, 10, 12, 14
        for i, value in enumerate([6, 8, 10, 12, 14], start=1):
            seed_matchup_week(
                session, "2025", i, "t.1", "t.2", {"G": value}, {"G": 9.0}
            )
        session.commit()

        norms = compute_league_norms(session)
        g = norms["G"]

        assert g.n_team_weeks == 5
        assert g.mean == pytest.approx(10.0)
        assert g.p50 == pytest.approx(10.0)
        assert g.p25 <= g.p50 <= g.p75

    def test_winning_value_median(self, session):
        # wins at 10, 12, 14 (opp 9); losses at 6, 8
        for i, value in enumerate([6, 8, 10, 12, 14], start=1):
            seed_matchup_week(
                session, "2025", i, "t.1", "t.2", {"G": value}, {"G": 9.0}
            )
        session.commit()

        norms = compute_league_norms(session)

        assert norms["G"].winning_value_median == pytest.approx(12.0)

    def test_consolation_weeks_excluded(self, session):
        seed_matchup_week(session, "2025", 1, "t.1", "t.2", {"G": 10}, {"G": 8})
        seed_matchup_week(
            session, "2025", 2, "t.1", "t.2", {"G": 99}, {"G": 8},
            is_consolation=True,
        )
        session.commit()

        norms = compute_league_norms(session)

        assert norms["G"].n_team_weeks == 1
        assert norms["G"].mean == pytest.approx(10.0)


class TestSelfCalibration:
    def _seed_pairs(self, session, pairs, team: str = "t.1"):
        """pairs: list of (week, projected, actual) for category G."""
        for week, projected, actual in pairs:
            upsert_projection_snapshot(
                session, season="2025", week=week, category="G",
                projected_value=projected, model_version="phase-h-1",
            )
            seed_matchup_week(
                session, "2025", week, team, "t.2", {"G": actual}, {"G": 8.0}
            )
        session.commit()

    def test_bias_computed_with_enough_weeks(self, session):
        # Model consistently projects 10, actuals 11 => +10% bias
        pairs = [(w, 10.0, 11.0) for w in range(1, INTEL_MIN_SELF_WEEKS + 1)]
        self._seed_pairs(session, pairs)

        calibration = compute_self_calibration(session, team_key="t.1")

        assert calibration["G"].bias_pct == pytest.approx(0.10)
        assert calibration["G"].n_weeks == INTEL_MIN_SELF_WEEKS
        assert calibration["G"].active is True

    def test_silent_below_min_weeks(self, session):
        pairs = [(w, 10.0, 12.0) for w in range(1, INTEL_MIN_SELF_WEEKS)]
        self._seed_pairs(session, pairs)

        calibration = compute_self_calibration(session, team_key="t.1")

        assert calibration["G"].active is False

    def test_bias_capped(self, session):
        # Actuals 60% above projections — cap at +15%
        pairs = [(w, 10.0, 16.0) for w in range(1, INTEL_MIN_SELF_WEEKS + 1)]
        self._seed_pairs(session, pairs)

        calibration = compute_self_calibration(session, team_key="t.1")

        assert calibration["G"].bias_pct == pytest.approx(INTEL_CALIBRATION_CAP)

    def test_weeks_without_actuals_ignored(self, session):
        pairs = [(w, 10.0, 11.0) for w in range(1, INTEL_MIN_SELF_WEEKS + 1)]
        self._seed_pairs(session, pairs)
        # A projected week with no matchup result yet (current week)
        upsert_projection_snapshot(
            session, season="2025", week=99, category="G",
            projected_value=10.0, model_version="phase-h-1",
        )
        session.commit()

        calibration = compute_self_calibration(session, team_key="t.1")

        assert calibration["G"].n_weeks == INTEL_MIN_SELF_WEEKS

    def test_zero_projection_weeks_skipped(self, session):
        """Division-by-zero guard: projected 0 contributes nothing."""
        pairs = [(w, 10.0, 11.0) for w in range(1, INTEL_MIN_SELF_WEEKS + 1)]
        self._seed_pairs(session, pairs)
        upsert_projection_snapshot(
            session, season="2025", week=50, category="G",
            projected_value=0.0, model_version="phase-h-1",
        )
        seed_matchup_week(session, "2025", 50, "t.1", "t.2", {"G": 5}, {"G": 8})
        session.commit()

        calibration = compute_self_calibration(session, team_key="t.1")

        assert calibration["G"].n_weeks == INTEL_MIN_SELF_WEEKS
