"""Tests for the Intel Adjustment composer + kill switch (spec §4, issue I.8).

Three adjustment types, all "better inputs" (ADR-0006). Every adjustment
carries an evidence sentence and a passing N-gate; the kill switch yields an
empty active set.
"""

import pytest

from fantasy_hockey.config.constants import (
    INTEL_MIN_LEAGUE_OBSERVATIONS,
    INTEL_MIN_SELF_WEEKS,
)
from fantasy_hockey.core.intel.adjustment_composer import (
    AdjustmentComposer,
    sigma_blend_weight,
)
from fantasy_hockey.services.intel_store import upsert_projection_snapshot
from tests.core.intel.conftest import (
    seed_manager,
    seed_matchup_week,
    seed_team_season,
)


def _seed_league_weeks(session, n_weeks: int, team: str = "t.1", opp: str = "t.2"):
    """n_weeks of two-sided SOG results with spread values."""
    for week in range(1, n_weeks + 1):
        seed_matchup_week(
            session, "2025", week, team, opp,
            {"SOG": 100.0 + week}, {"SOG": 90.0},
        )
        seed_matchup_week(
            session, "2025", week, opp, team,
            {"SOG": 90.0}, {"SOG": 100.0 + week},
        )


class TestSigmaBlendWeight:
    def test_proportional_below_gate(self):
        assert sigma_blend_weight(10) == pytest.approx(0.5)

    def test_full_weight_at_gate_and_above(self):
        assert sigma_blend_weight(INTEL_MIN_LEAGUE_OBSERVATIONS) == 1.0
        assert sigma_blend_weight(100) == 1.0

    def test_zero_at_zero(self):
        assert sigma_blend_weight(0) == 0.0


class TestSigmaAdjustments:
    def test_emitted_with_evidence(self, session):
        _seed_league_weeks(session, 12)  # 24 team-weeks of SOG
        session.commit()

        adjustments = AdjustmentComposer().compose(
            session, current_season="2025"
        )
        sigma = [a for a in adjustments if a.type == "sigma"]

        assert len(sigma) == 1
        adj = sigma[0]
        assert adj.target == "SOG"
        assert adj.n == 24
        assert adj.value > 0  # observed σ
        assert "SOG" in adj.evidence_sentence
        assert "24" in adj.evidence_sentence

    def test_not_emitted_below_two_observations(self, session):
        seed_matchup_week(session, "2025", 1, "t.1", "t.2", {"G": 10}, {"G": 8})
        session.commit()

        adjustments = AdjustmentComposer().compose(session, current_season="2025")

        assert [a for a in adjustments if a.type == "sigma"] == []


class TestCalibrationAdjustments:
    def _seed_calibration(self, session, n_weeks: int):
        for week in range(1, n_weeks + 1):
            upsert_projection_snapshot(
                session, season="2025", week=week, category="G",
                projected_value=10.0, model_version="phase-h-1",
            )
            seed_matchup_week(
                session, "2025", week, "t.1", "t.2", {"G": 11.0}, {"G": 8.0}
            )
        session.commit()

    def test_active_calibration_emitted(self, session):
        self._seed_calibration(session, INTEL_MIN_SELF_WEEKS)

        adjustments = AdjustmentComposer().compose(
            session, current_season="2025", team_key="t.1"
        )
        calibration = [a for a in adjustments if a.type == "calibration"]

        assert len(calibration) == 1
        assert calibration[0].target == "G"
        assert calibration[0].value == pytest.approx(0.10)
        assert calibration[0].evidence_sentence

    def test_below_gate_not_emitted(self, session):
        self._seed_calibration(session, INTEL_MIN_SELF_WEEKS - 1)

        adjustments = AdjustmentComposer().compose(
            session, current_season="2025", team_key="t.1"
        )

        assert [a for a in adjustments if a.type == "calibration"] == []

    def test_no_team_key_no_calibration(self, session):
        self._seed_calibration(session, INTEL_MIN_SELF_WEEKS)

        adjustments = AdjustmentComposer().compose(session, current_season="2025")

        assert [a for a in adjustments if a.type == "calibration"] == []


class TestOpponentShading:
    def _seed_opponent(self, session, win_rate_weeks: tuple, guid: str = "OPP_G"):
        """Seed opponent's HIT results: (wins, losses) counts."""
        wins, losses = win_rate_weeks
        seed_manager(session, guid, "Opponent")
        seed_team_season(session, "2025", "t.9", guid)
        week = 1
        for _ in range(wins):
            seed_matchup_week(session, "2025", week, "t.9", "t.x",
                              {"HIT": 40}, {"HIT": 20})
            week += 1
        for _ in range(losses):
            seed_matchup_week(session, "2025", week, "t.9", "t.x",
                              {"HIT": 20}, {"HIT": 40})
            week += 1
        session.commit()

    def test_dominant_category_shades_down(self, session):
        self._seed_opponent(session, (8, 0))  # 100% over 8 weeks, z≈2.83

        adjustments = AdjustmentComposer().compose(
            session, current_season="2025", opponent_guid="OPP_G"
        )
        shading = [a for a in adjustments if a.type == "opponent_shading"]

        assert len(shading) == 1
        assert shading[0].target == "HIT"
        assert shading[0].value == -1.0  # one band worse for us
        assert shading[0].n == 8

    def test_punted_category_shades_up(self, session):
        self._seed_opponent(session, (0, 8))

        adjustments = AdjustmentComposer().compose(
            session, current_season="2025", opponent_guid="OPP_G"
        )
        shading = [a for a in adjustments if a.type == "opponent_shading"]

        assert shading and shading[0].value == 1.0

    def test_coin_flip_category_not_shaded(self, session):
        self._seed_opponent(session, (4, 4))

        adjustments = AdjustmentComposer().compose(
            session, current_season="2025", opponent_guid="OPP_G"
        )

        assert [a for a in adjustments if a.type == "opponent_shading"] == []

    def test_small_sample_not_shaded(self, session):
        self._seed_opponent(session, (2, 0))  # 100% but z≈1.41 < 1.5

        adjustments = AdjustmentComposer().compose(
            session, current_season="2025", opponent_guid="OPP_G"
        )

        assert [a for a in adjustments if a.type == "opponent_shading"] == []

    def test_no_opponent_no_shading(self, session):
        self._seed_opponent(session, (8, 0))

        adjustments = AdjustmentComposer().compose(session, current_season="2025")

        assert [a for a in adjustments if a.type == "opponent_shading"] == []


class TestEveryAdjustmentContract:
    def test_sentence_and_gate_always_present(self, session):
        _seed_league_weeks(session, 12)
        session.commit()

        adjustments = AdjustmentComposer().compose(session, current_season="2025")

        assert adjustments
        for adj in adjustments:
            assert adj.evidence_sentence.strip()
            assert adj.n > 0


class TestKillSwitch:
    def test_vanilla_yields_empty_set(self, session):
        _seed_league_weeks(session, 12)
        session.commit()

        adjustments = AdjustmentComposer().compose(
            session, current_season="2025", vanilla=True
        )

        assert adjustments == []

    def test_env_off_yields_empty_set(self, session, monkeypatch):
        _seed_league_weeks(session, 12)
        session.commit()
        monkeypatch.setenv("INTEL_ADJUSTMENTS", "off")

        adjustments = AdjustmentComposer().compose(session, current_season="2025")

        assert adjustments == []
