"""Tests for σ-based standing and exclusive matchup states (H.3, ADR-0004).

Standing = (yours − theirs) / pool σ of weekly team totals, sign-flipped for
inverted stats. Six mutually exclusive states derived from σ bands.
"""

import pytest

from fantasy_hockey.config.constants import (
    STANDING_BIG_MAX_SIGMA,
    STANDING_CLOSE_MAX_SIGMA,
    STANDING_TIED_MAX_SIGMA,
)
from fantasy_hockey.core.models import MatchupState, PlayerStats, matchup_state
from fantasy_hockey.core.analyzers.waiver_models import create_matchup_context


class TestMatchupStateBands:
    @pytest.mark.parametrize(
        "standing, expected",
        [
            (0.0, MatchupState.TIED),
            (0.2, MatchupState.TIED),
            (-0.2, MatchupState.TIED),
            (-0.5, MatchupState.LOSING_CLOSE),
            (0.5, MatchupState.WINNING_CLOSE),
            (-1.5, MatchupState.LOSING_BIG),
            (1.5, MatchupState.WINNING_BIG),
            (-3.0, MatchupState.LOSING_HUGE),
            (3.0, MatchupState.WINNING_BIG),
        ],
    )
    def test_state_bands(self, standing: float, expected: MatchupState):
        assert matchup_state(standing) == expected

    def test_bands_are_ordered(self):
        assert STANDING_TIED_MAX_SIGMA < STANDING_CLOSE_MAX_SIGMA < STANDING_BIG_MAX_SIGMA

    def test_every_standing_maps_to_exactly_one_state(self):
        # Sweep a range of standings; each must produce a valid state
        for i in range(-40, 41):
            standing = i / 10.0
            state = matchup_state(standing)
            assert isinstance(state, MatchupState)


def _goalie(pid: int, name: str, team: str, sv_pct: float) -> PlayerStats:
    return PlayerStats(
        player_id=pid, player_name=name, team=team, position="G",
        games_played=30, wins=15, saves=750, shutouts=2,
        gaa=2.8, save_percentage=sv_pct,
    )


def _skater(pid: int, name: str, team: str, goals: int) -> PlayerStats:
    return PlayerStats(
        player_id=pid, player_name=name, team=team, position="C",
        games_played=40, goals=goals, assists=goals, points=2 * goals,
        shots=goals * 8, hits=30, blocks=15,
    )


class TestSigmaBasedStanding:
    def test_sv_pct_large_gap_not_classified_tied(self):
        """An .890 vs .920 SV% gap is massive — must NOT be tied/close.

        Under the old (yours−theirs)/(yours+theirs) formula this computed to
        ~0.017 and was permanently classified TIED.
        """
        your_roster = [
            _goalie(1, "Your G1", "TOR", 0.888),
            _goalie(2, "Your G2", "TOR", 0.892),
        ]
        opp_roster = [
            _goalie(3, "Opp G1", "BOS", 0.918),
            _goalie(4, "Opp G2", "BOS", 0.922),
        ]

        context = create_matchup_context(
            current_week=1,
            your_roster=your_roster,
            opponent_roster=opp_roster,
            your_projections={"SV%": 0.890},
            opponent_projections={"SV%": 0.920},
            categories=["SV%"],
        )

        assert "SV%" not in context.close_categories
        assert "SV%" in context.losing_categories

    def test_small_counting_gap_classified_close(self):
        """A sub-1-goal gap on ~12 weekly goals (Poisson σ ≈ 3.5) is tied."""
        your_roster = [_skater(i, f"Y{i}", "TOR", goals=6 + i % 5) for i in range(1, 11)]
        opp_roster = [_skater(i + 20, f"O{i}", "BOS", goals=7 + i % 5) for i in range(1, 11)]

        context = create_matchup_context(
            current_week=1,
            your_roster=your_roster,
            opponent_roster=opp_roster,
            your_projections={"G": 12.0},
            opponent_projections={"G": 12.8},
            categories=["G"],
        )

        assert "G" in context.close_categories

    def test_large_counting_gap_not_close(self):
        """A 12-goal gap on ~12 weekly goals is a blowout, not close."""
        your_roster = [_skater(i, f"Y{i}", "TOR", goals=6 + i % 5) for i in range(1, 11)]
        opp_roster = [_skater(i + 20, f"O{i}", "BOS", goals=7 + i % 5) for i in range(1, 11)]

        context = create_matchup_context(
            current_week=1,
            your_roster=your_roster,
            opponent_roster=opp_roster,
            your_projections={"G": 6.0},
            opponent_projections={"G": 18.0},
            categories=["G"],
        )

        assert "G" in context.losing_categories
        assert context.category_standings["G"] < -2.0

    def test_gaa_inversion_lower_is_winning(self):
        """Lower GAA is better — a lower GAA must classify as winning."""
        your_roster = [
            _goalie(1, "Your G1", "TOR", 0.920),
            _goalie(2, "Your G2", "TOR", 0.915),
        ]
        opp_roster = [
            _goalie(3, "Opp G1", "BOS", 0.900),
            _goalie(4, "Opp G2", "BOS", 0.895),
        ]
        # Vary GAA within pool so σ > 0
        your_roster[0].gaa = 2.20
        your_roster[1].gaa = 2.30
        opp_roster[0].gaa = 3.10
        opp_roster[1].gaa = 3.20

        context = create_matchup_context(
            current_week=1,
            your_roster=your_roster,
            opponent_roster=opp_roster,
            your_projections={"GAA": 2.25},
            opponent_projections={"GAA": 3.15},
            categories=["GAA"],
        )

        assert "GAA" in context.winning_categories
        assert context.category_standings["GAA"] > 0

    def test_zero_sigma_defaults_to_tied(self):
        """Identical pools (σ=0) can't be classified — default to tied/close."""
        your_roster = [_skater(1, "Y1", "TOR", goals=10)]
        opp_roster = [_skater(2, "O1", "BOS", goals=10)]

        context = create_matchup_context(
            current_week=1,
            your_roster=your_roster,
            opponent_roster=opp_roster,
            your_projections={"G": 10.0},
            opponent_projections={"G": 10.0},
            categories=["G"],
        )

        assert context.category_standings["G"] == 0.0
        assert "G" in context.close_categories

    def test_lists_are_mutually_exclusive(self):
        your_roster = [_skater(i, f"Y{i}", "TOR", goals=4 + i) for i in range(1, 11)]
        opp_roster = [_skater(i + 20, f"O{i}", "BOS", goals=5 + i) for i in range(1, 11)]

        context = create_matchup_context(
            current_week=1,
            your_roster=your_roster,
            opponent_roster=opp_roster,
            your_projections={"G": 10.0, "A": 40.0, "PTS": 30.0},
            opponent_projections={"G": 30.0, "A": 10.0, "PTS": 31.0},
            categories=["G", "A", "PTS"],
        )

        losing = set(context.losing_categories)
        close = set(context.close_categories)
        winning = set(context.winning_categories)

        assert not (losing & close)
        assert not (losing & winning)
        assert not (close & winning)
        assert losing | close | winning == {"G", "A", "PTS"}
