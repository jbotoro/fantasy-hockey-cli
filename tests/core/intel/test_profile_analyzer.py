"""Tests for the Manager Profile analyzer (spec §2, issue I.6).

Five v1 signals, each with an evidence count; 2-season window; stateless
recompute; synthetic-GUID isolation.
"""

import pytest

from fantasy_hockey.core.intel.profile_analyzer import (
    ManagerProfileAnalyzer,
)
from tests.core.intel.conftest import (
    seed_add_transaction,
    seed_manager,
    seed_matchup_week,
    seed_team_season,
    seed_trade,
)


@pytest.fixture
def league(session):
    """Two managers, one season, four weeks of results."""
    seed_manager(session, "GUID_A", "Alice")
    seed_manager(session, "GUID_B", "Bob")
    seed_team_season(session, "2025", "t.1", "GUID_A")
    seed_team_season(session, "2025", "t.2", "GUID_B")

    # Alice dominates SOG every week, splits G; Bob mirror-image
    for week in range(1, 5):
        seed_matchup_week(
            session, "2025", week, "t.1", "t.2",
            {"SOG": 120.0, "G": 10.0 + week % 2},
            {"SOG": 90.0, "G": 10.0 + (week + 1) % 2},
        )
        seed_matchup_week(
            session, "2025", week, "t.2", "t.1",
            {"SOG": 90.0, "G": 10.0 + (week + 1) % 2},
            {"SOG": 120.0, "G": 10.0 + week % 2},
        )

    # Alice streams hard: 8 adds in 4 weeks; Bob makes 1
    for i in range(8):
        seed_add_transaction(session, "2025", f"a{i}", "t.1", faab_bid=5)
    seed_add_transaction(session, "2025", "b0", "t.2")

    # One trade between them
    seed_trade(session, "2025", "tr1", "t.1", "t.2")

    session.commit()
    return session


class TestSignals:
    def test_streaming_rate_with_evidence(self, league):
        profiles = ManagerProfileAnalyzer().compute(league, current_season="2025")
        alice = profiles["GUID_A"]
        bob = profiles["GUID_B"]

        assert alice.streaming_adds_per_week == pytest.approx(2.0)  # 8 adds / 4 wks
        assert alice.n_weeks_observed == 4
        assert bob.streaming_adds_per_week == pytest.approx(0.25)

    def test_category_build_win_rates(self, league):
        profiles = ManagerProfileAnalyzer().compute(league, current_season="2025")
        alice = profiles["GUID_A"]

        assert alice.category_build["SOG"] == pytest.approx(1.0)  # won all 4
        assert 0.0 < alice.category_build["G"] < 1.0  # split

    def test_category_strength_sign(self, league):
        profiles = ManagerProfileAnalyzer().compute(league, current_season="2025")

        assert profiles["GUID_A"].category_strength["SOG"] > 0
        assert profiles["GUID_B"].category_strength["SOG"] < 0

    def test_trade_activity(self, league):
        profiles = ManagerProfileAnalyzer().compute(league, current_season="2025")

        assert profiles["GUID_A"].trade_count == 1
        assert "GUID_B" in profiles["GUID_A"].trade_partners

    def test_faab_evidence(self, league):
        profiles = ManagerProfileAnalyzer().compute(league, current_season="2025")

        assert profiles["GUID_A"].n_faab_bids == 8
        assert profiles["GUID_A"].avg_faab_bid == pytest.approx(5.0)


class TestWindowing:
    def test_older_seasons_excluded_from_window(self, session):
        seed_manager(session, "GUID_A", "Alice")
        seed_team_season(session, "2022", "old.t.1", "GUID_A")
        seed_team_season(session, "2025", "t.1", "GUID_A")

        # Heavy activity in 2022 (outside 2-season window of 2025)
        for i in range(20):
            seed_add_transaction(session, "2022", f"old{i}", "old.t.1")
        seed_matchup_week(session, "2022", 1, "old.t.1", "old.t.2",
                          {"G": 5}, {"G": 3})
        # Light activity in-window
        seed_matchup_week(session, "2025", 1, "t.1", "t.2", {"G": 5}, {"G": 3})
        seed_add_transaction(session, "2025", "new0", "t.1")
        session.commit()

        profiles = ManagerProfileAnalyzer().compute(session, current_season="2025")
        alice = profiles["GUID_A"]

        assert alice.n_weeks_observed == 1  # only 2025 (2024 empty, 2022 out)
        assert alice.streaming_adds_per_week == pytest.approx(1.0)


class TestStateless:
    def test_recompute_is_idempotent(self, league):
        analyzer = ManagerProfileAnalyzer()
        first = analyzer.compute(league, current_season="2025")
        second = analyzer.compute(league, current_season="2025")

        assert first == second


class TestSyntheticIsolation:
    def test_synthetic_managers_stay_per_season(self, session):
        seed_manager(session, "2024:3", synthetic=True)
        seed_manager(session, "2025:3", synthetic=True)
        seed_team_season(session, "2024", "s24.t.3", "2024:3")
        seed_team_season(session, "2025", "s25.t.3", "2025:3")
        seed_matchup_week(session, "2024", 1, "s24.t.3", "x", {"G": 5}, {"G": 3})
        seed_matchup_week(session, "2025", 1, "s25.t.3", "x", {"G": 5}, {"G": 3})
        session.commit()

        profiles = ManagerProfileAnalyzer().compute(session, current_season="2025")

        # Two separate profiles — never merged
        assert "2024:3" in profiles and "2025:3" in profiles
        assert profiles["2025:3"].n_weeks_observed == 1
