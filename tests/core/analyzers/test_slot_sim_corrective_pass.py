"""Tests for the slot-simulation corrective pass (H.7).

The simulated roster move must be the recommended roster move: if the final
MVOR drop candidate differs from the preliminary one used for slot simulation,
the analyzer redoes slot-sim → WEV → MVOR exactly once with the final
candidate — no fixpoint loop.
"""

from unittest.mock import patch

from fantasy_hockey.core.analyzers.enhanced_waiver_analyzer import (
    EnhancedWaiverAnalyzer,
)
from fantasy_hockey.core.models import MatchupContext, PlayerStats


def _skater(pid: int, name: str, goals: int = 10) -> PlayerStats:
    return PlayerStats(
        player_id=pid, player_name=name, team="TOR", position="C",
        games_played=40, goals=goals, assists=goals, points=2 * goals,
        shots=goals * 8, hits=30, blocks=15,
    )


def _context() -> MatchupContext:
    roster = [_skater(50, "Drop A", goals=4), _skater(51, "Drop B", goals=5)]
    return MatchupContext(
        current_week=1,
        your_roster=roster,
        opponent_roster=[],
        category_standings={"G": -0.5, "A": 0.1},
        losing_categories=["G"],
        close_categories=["A"],
    )


class TestCorrectivePass:
    def test_slot_sim_rerun_when_final_drop_differs(self):
        """Force prelim ≠ final drop; the slot sim must re-run with the final."""
        analyzer = EnhancedWaiverAnalyzer()
        context = _context()
        fa = _skater(100, "FA Guy", goals=12)

        mvor_results = {
            # keyed by call order: first (prelim) returns Drop A, later Drop B
        }
        call_log = {"mvor_calls": 0, "slot_sim_drops": []}

        def fake_mvor(player, wev, roster, roster_z, schedules, marginals, ctx):
            call_log["mvor_calls"] += 1
            if call_log["mvor_calls"] == 1:
                return ("Drop A", 0.1, 0.5, 0.0, False, None)
            return ("Drop B", 0.2, 0.4, 0.0, False, None)

        def fake_slot_sim(fa_player, drop_name, roster, daily_schedule, roster_positions):
            call_log["slot_sim_drops"].append(drop_name)
            return 2, 1, None

        with patch.object(analyzer, "_calculate_mvor", side_effect=fake_mvor), \
             patch.object(analyzer, "_simulate_startable_games", side_effect=fake_slot_sim):
            result = analyzer._resolve_drop_and_slots(
                player=fa,
                player_z={"G": 1.0, "A": 0.5},
                games=3,
                weekly_value=1.0,
                matchup_context=context,
                roster_z_scores={},
                player_schedules={100: 3, 50: 3, 51: 3},
                category_marginal_values={"G": 3.0, "A": 2.5},
                daily_schedule={"2026-08-08": {"TOR"}},
                roster_positions={"C": 2, "BN": 2},
            )

        # Slot sim ran twice: once with prelim (Drop A), once with final (Drop B)
        assert call_log["slot_sim_drops"] == ["Drop A", "Drop B"]
        # Exactly one corrective pass: prelim + final + corrective = 3 MVOR calls
        assert call_log["mvor_calls"] == 3
        # The returned drop candidate is the final one
        assert result[5] == "Drop B"

    def test_no_rerun_when_drop_candidate_stable(self):
        """Same drop candidate both passes → slot sim runs exactly once."""
        analyzer = EnhancedWaiverAnalyzer()
        context = _context()
        fa = _skater(100, "FA Guy", goals=12)

        call_log = {"slot_sim_drops": []}

        def fake_mvor(player, wev, roster, roster_z, schedules, marginals, ctx):
            return ("Drop A", 0.1, 0.5, 0.0, False, None)

        def fake_slot_sim(fa_player, drop_name, roster, daily_schedule, roster_positions):
            call_log["slot_sim_drops"].append(drop_name)
            return 2, 1, None

        with patch.object(analyzer, "_calculate_mvor", side_effect=fake_mvor), \
             patch.object(analyzer, "_simulate_startable_games", side_effect=fake_slot_sim):
            result = analyzer._resolve_drop_and_slots(
                player=fa,
                player_z={"G": 1.0, "A": 0.5},
                games=3,
                weekly_value=1.0,
                matchup_context=context,
                roster_z_scores={},
                player_schedules={100: 3, 50: 3, 51: 3},
                category_marginal_values={"G": 3.0, "A": 2.5},
                daily_schedule={"2026-08-08": {"TOR"}},
                roster_positions={"C": 2, "BN": 2},
            )

        assert call_log["slot_sim_drops"] == ["Drop A"]
        assert result[5] == "Drop A"

    def test_no_compatible_drop_neutral_economics(self):
        """No compatible drop candidate → drop value and MVOR are neutral 0.0,
        never −inf poisoning the score."""
        analyzer = EnhancedWaiverAnalyzer()
        context = MatchupContext(
            current_week=1,
            your_roster=[],  # nothing to drop
            opponent_roster=[],
            category_standings={"G": -0.5},
            losing_categories=["G"],
        )
        fa = _skater(100, "FA Guy", goals=12)

        result = analyzer._resolve_drop_and_slots(
            player=fa,
            player_z={"G": 1.0},
            games=3,
            weekly_value=1.0,
            matchup_context=context,
            roster_z_scores={},
            player_schedules={100: 3},
            category_marginal_values={"G": 3.0},
            daily_schedule=None,
            roster_positions=None,
        )

        (_wev, _eff, _startable, _bench, _warn,
         drop_candidate, drop_wev, mvor, *_rest) = result

        assert drop_candidate is None
        assert drop_wev == 0.0
        assert mvor == 0.0
