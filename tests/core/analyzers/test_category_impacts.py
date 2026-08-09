"""Tests for z-based Category Impacts (H.8, CONTEXT.md glossary).

Category Impact = z × marginal value — judgment metric for reasoning text and
thresholds. Raw stat units are display-only (Projected Stats). Under raw units
SOG (~3/game) posted impacts ~20× larger than G (~0.3/game), so "Strong in
categories you need" effectively meant "shoots a lot".
"""

import pytest

from fantasy_hockey.config.constants import SWING_Z_THRESHOLD
from fantasy_hockey.core.analyzers.enhanced_waiver_analyzer import (
    EnhancedWaiverAnalyzer,
)
from fantasy_hockey.core.models import MatchupContext, PlayerStats


def _skater(pid: int = 1, name: str = "Test") -> PlayerStats:
    return PlayerStats(
        player_id=pid, player_name=name, team="TOR", position="C",
        games_played=40, goals=12, assists=12, points=24,
        shots=120, hits=40, blocks=20,
    )


def _context(standings: dict) -> MatchupContext:
    losing = [c for c, s in standings.items() if s < -0.25]
    close = [c for c, s in standings.items() if abs(s) <= 0.25]
    winning = [c for c, s in standings.items() if s > 0.25]
    return MatchupContext(
        current_week=1,
        your_roster=[],
        opponent_roster=[],
        category_standings=standings,
        losing_categories=losing,
        close_categories=close,
        winning_categories=winning,
    )


class TestZBasedImpacts:
    def test_impacts_are_z_times_marginal(self):
        analyzer = EnhancedWaiverAnalyzer()
        context = _context({"G": -0.5, "SOG": -0.5})
        player_z = {"G": 1.2, "SOG": 0.4}
        marginals = {"G": 3.0, "SOG": 3.0}

        impacts = analyzer._calculate_category_impacts(
            _skater(), player_z, marginals, context
        )

        assert impacts["G"] == pytest.approx(1.2 * 3.0)
        assert impacts["SOG"] == pytest.approx(0.4 * 3.0)

    def test_volume_stats_do_not_dominate(self):
        """A strong goal scorer must out-impact a mediocre shooter, even though
        raw SOG counts dwarf raw goal counts."""
        analyzer = EnhancedWaiverAnalyzer()
        context = _context({"G": -0.5, "SOG": -0.5})
        player_z = {"G": 2.0, "SOG": 0.3}
        marginals = {"G": 3.0, "SOG": 3.0}

        impacts = analyzer._calculate_category_impacts(
            _skater(), player_z, marginals, context
        )

        assert impacts["G"] > impacts["SOG"]


class TestSwingCount:
    def test_requires_meaningful_z_in_swing_state(self):
        """Only z ≥ threshold in a LOSING_CLOSE or TIED category counts."""
        analyzer = EnhancedWaiverAnalyzer()
        context = _context({"G": -0.5, "A": -0.5, "HIT": 0.1})
        player_z = {"G": 0.8, "A": 0.2, "HIT": 0.6}

        count = analyzer._count_swing_impacts(player_z, context)

        # G: swing (losing_close) + z 0.8 ✓; A: swing but z 0.2 ✗;
        # HIT: swing (tied) + z 0.6 ✓
        assert count == 2

    def test_non_swing_states_excluded(self):
        """LOSING_HUGE and WINNING_BIG are not swing categories no matter the z."""
        analyzer = EnhancedWaiverAnalyzer()
        context = _context({"G": -3.0, "BLK": 2.5})
        player_z = {"G": 2.0, "BLK": 2.0}

        count = analyzer._count_swing_impacts(player_z, context)

        assert count == 0

    def test_threshold_constant(self):
        assert SWING_Z_THRESHOLD == 0.5


class TestReasoningScale:
    def test_elite_reason_can_fire_for_goals(self):
        """Under raw units, goals could barely ever trigger '⭐ Elite producer'.
        Under z-based impacts an elite goal-scorer z triggers it."""
        analyzer = EnhancedWaiverAnalyzer()
        context = _context({"G": -0.5})
        impacts = {"G": 2.5 * 3.0}  # elite z × losing_close marginal

        _, reasons = analyzer._build_reasoning(
            _skater(), 3, False, False, context, impacts,
        )

        assert any("Elite G producer" in r for r in reasons)

    def test_strong_in_needed_categories_uses_unified_threshold(self):
        """One z-scale threshold for both modes — playoff amplification comes
        from amplified marginals, not from a second threshold constant."""
        regular = EnhancedWaiverAnalyzer(playoff_mode=False)
        playoff = EnhancedWaiverAnalyzer(playoff_mode=True)
        context = _context({"G": -0.5})
        impacts = {"G": 1.0}  # z 0.33 × marginal 3.0 — modest but real

        _, regular_reasons = regular._build_reasoning(
            _skater(), 3, False, False, context, impacts,
        )
        _, playoff_reasons = playoff._build_reasoning(
            _skater(), 3, False, False, context, impacts,
        )

        regular_strong = [r for r in regular_reasons if "Strong in" in r]
        playoff_strong = [r for r in playoff_reasons if "Strong in" in r]
        assert bool(regular_strong) == bool(playoff_strong)
