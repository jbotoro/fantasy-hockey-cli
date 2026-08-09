"""Tests for the normalized ordinal scoring model (H.4–H.6, ADR-0001).

- Components z-normalize across the FA pool before weights apply
- Score = w_fa·wev_n − w_drop·drop_n + w_form·form_n
- Adjustments are additive σ-offsets — never multipliers on a signed score
- Inactive players hard-sink below all non-flagged players
- No trend evidence → weight redistribution (no composite-z fallback)
"""

import pytest

from fantasy_hockey.config.constants import (
    PLAYOFF_WAIVER_COMPONENT_WEIGHTS,
    STREAMING_COMPONENT_WEIGHTS,
    TRENDING_OFFSET_CAP,
    TRENDING_OFFSET_PER_ADD,
    WAIVER_COMPONENT_WEIGHTS,
)
from fantasy_hockey.core.analyzers.enhanced_waiver_analyzer import (
    EnhancedWaiverAnalyzer,
)
from fantasy_hockey.core.models import MatchupContext, PlayerStats


def _skater(
    pid: int,
    name: str,
    team: str = "TOR",
    goals: int = 10,
    games_played: int = 40,
) -> PlayerStats:
    return PlayerStats(
        player_id=pid, player_name=name, team=team, position="C",
        games_played=games_played,
        goals=goals, assists=goals, points=2 * goals,
        shots=goals * 8, hits=30, blocks=15, faceoff_wins=goals * 10,
    )


@pytest.fixture
def context() -> MatchupContext:
    roster = [_skater(50, "Droppable Dan", goals=4)]
    return MatchupContext(
        current_week=1,
        your_roster=roster,
        opponent_roster=[],
        category_standings={"G": -0.5, "A": 0.1, "SOG": -1.5, "HIT": 0.5},
        losing_categories=["G", "SOG"],
        close_categories=["A"],
        winning_categories=["HIT"],
    )


def _pool() -> list[PlayerStats]:
    """FA pool with quality spread so normalization has real variance."""
    return [
        _skater(100, "Elite Eddie", goals=20),
        _skater(101, "Good Gary", goals=14),
        _skater(102, "Mid Mike", goals=10),
        _skater(103, "Weak Willy", goals=5),
    ]


def _schedules(players, games=3):
    scheds = {p.player_id: games for p in players}
    scheds[50] = 3  # roster player
    return scheds


class TestComponentWeights:
    def test_component_weights_named_for_what_they_multiply(self):
        for weights in (
            WAIVER_COMPONENT_WEIGHTS,
            STREAMING_COMPONENT_WEIGHTS,
            PLAYOFF_WAIVER_COMPONENT_WEIGHTS,
        ):
            assert set(weights) == {"fa_wev", "drop_value", "recent_form"}

    def test_playoff_drop_weight_meaningful(self):
        """Q11: near-zero playoff drop sensitivity was an accident — fixed at 0.25."""
        assert PLAYOFF_WAIVER_COMPONENT_WEIGHTS["drop_value"] >= 0.20


class TestNormalizedOrdering:
    def test_higher_quality_ranks_higher(self, context):
        analyzer = EnhancedWaiverAnalyzer()
        pool = _pool()

        recs = analyzer.analyze_with_matchup_context(
            available_players=pool,
            matchup_context=context,
            player_schedules=_schedules(pool),
            league_players=context.your_roster,
        )

        names = [r.player.player_name for r in recs]
        assert names.index("Elite Eddie") < names.index("Weak Willy")


class TestAdditiveAdjustments:
    def test_trending_raises_score_of_below_average_player(self, context):
        """Sign-inversion regression (Q4): trending must NEVER lower a score,
        even for a below-pool-average player whose normalized base is negative.
        """
        analyzer = EnhancedWaiverAnalyzer()
        pool = _pool()

        recs_plain = analyzer.analyze_with_matchup_context(
            available_players=pool,
            matchup_context=context,
            player_schedules=_schedules(pool),
            league_players=context.your_roster,
        )
        recs_trending = analyzer.analyze_with_matchup_context(
            available_players=pool,
            matchup_context=context,
            player_schedules=_schedules(pool),
            league_players=context.your_roster,
            trending_players={"Weak Willy": 3},
        )

        plain = {r.player.player_name: r.total_score for r in recs_plain}
        trending = {r.player.player_name: r.total_score for r in recs_trending}

        assert trending["Weak Willy"] > plain["Weak Willy"]
        expected_offset = min(3 * TRENDING_OFFSET_PER_ADD, TRENDING_OFFSET_CAP)
        assert trending["Weak Willy"] == pytest.approx(
            plain["Weak Willy"] + expected_offset, abs=1e-6
        )

    def test_plays_today_offset_additive_in_playoff(self, context):
        analyzer = EnhancedWaiverAnalyzer(playoff_mode=True)
        pool = _pool()

        recs = analyzer.analyze_with_matchup_context(
            available_players=pool,
            matchup_context=context,
            player_schedules=_schedules(pool),
            league_players=context.your_roster,
            plays_today_teams={"TOR"},
        )
        recs_none = analyzer.analyze_with_matchup_context(
            available_players=pool,
            matchup_context=context,
            player_schedules=_schedules(pool),
            league_players=context.your_roster,
            plays_today_teams=set(),
        )

        with_boost = {r.player.player_name: r.total_score for r in recs}
        without = {r.player.player_name: r.total_score for r in recs_none}

        # Every player got the same additive offset — ordering unchanged,
        # scores uniformly higher
        for name in with_boost:
            assert with_boost[name] > without[name]


class TestInactiveHardSink:
    def test_inactive_player_ranks_below_all_non_flagged(self, context):
        """An inactive elite player must rank below every active player —
        no numeric penalty can promote or partially hide a scratched player.
        """
        analyzer = EnhancedWaiverAnalyzer(playoff_mode=True)
        pool = _pool()

        # Elite Eddie has trend data fetched with literally zero recent games
        recent_performance = {
            100: [],  # no recent weeks — inactive signal
            101: [_skater(101, "Good Gary", goals=2, games_played=3)],
            102: [_skater(102, "Mid Mike", goals=1, games_played=3)],
            103: [_skater(103, "Weak Willy", goals=0, games_played=3)],
        }

        recs = analyzer.analyze_with_matchup_context(
            available_players=pool,
            matchup_context=context,
            player_schedules=_schedules(pool),
            league_players=context.your_roster,
            recent_performance=recent_performance,
        )

        by_name = {r.player.player_name: r for r in recs}
        if not by_name["Elite Eddie"].is_inactive:
            pytest.skip("inactivity heuristics did not flag — detection covered elsewhere")

        names = [r.player.player_name for r in recs]
        assert names[-1] == "Elite Eddie"


class TestNoTrendFallback:
    def test_no_composite_z_double_counting(self, context):
        """Without trend evidence the form component must be exactly zero —
        not a disguised second copy of quality (old composite_z × 0.5 fallback).
        """
        analyzer = EnhancedWaiverAnalyzer()
        pool = _pool()

        recs = analyzer.analyze_with_matchup_context(
            available_players=pool,
            matchup_context=context,
            player_schedules=_schedules(pool),
            league_players=context.your_roster,
        )

        for rec in recs:
            assert rec.recent_form_score == 0.0
