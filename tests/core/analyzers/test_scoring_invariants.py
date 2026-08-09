"""Invariant suite for the normalized scoring model (H.11, ADR-0001).

The six invariants agreed in the design session:
1. Bonuses (trending, plays-today) can never lower a player's score or rank
2. Penalties (bench) can never raise a player's score
3. Inactive players rank below all non-flagged players  (test_normalized_scoring,
   test_pickup_filters)
4. A scored category without a marginal value raises    (test_category_source)
5. Stated weight ≈ realized influence on a controlled pool
6. Goalie section never interleaves with skaters        (test_pickup_formatters)

Plus a golden-ordering snapshot on a fixed synthetic pool to catch
unintended reshuffles.
"""

import pytest

from fantasy_hockey.config.constants import (
    PLAYS_TODAY_OFFSET,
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
    hits: int = 30,
    games_played: int = 40,
) -> PlayerStats:
    return PlayerStats(
        player_id=pid, player_name=name, team=team, position="C",
        games_played=games_played,
        goals=goals, assists=goals, points=2 * goals,
        shots=goals * 8, hits=hits, blocks=hits // 2,
    )


def _context() -> MatchupContext:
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


def _pool() -> list:
    return [
        _skater(100, "Elite Eddie", goals=20, hits=20),
        _skater(101, "Good Gary", goals=14, hits=40),
        _skater(102, "Mid Mike", goals=10, hits=60),
        _skater(103, "Weak Willy", goals=5, hits=80),
    ]


def _schedules(pool, games=3):
    scheds = {p.player_id: games for p in pool}
    scheds[50] = 3
    return scheds


def _scores(recs) -> dict:
    return {r.player.player_name: r.total_score for r in recs}


def _ranks(recs) -> dict:
    return {r.player.player_name: i for i, r in enumerate(recs)}


class TestBonusesNeverLower:
    def test_plays_today_never_lowers_own_rank_or_others_scores(self):
        analyzer = EnhancedWaiverAnalyzer(playoff_mode=True)
        context = _context()
        pool = _pool()
        # Only Weak Willy's team plays today
        pool[3].team = "MTL"

        base = analyzer.analyze_with_matchup_context(
            available_players=pool,
            matchup_context=context,
            player_schedules=_schedules(pool),
            league_players=context.your_roster,
        )
        boosted = analyzer.analyze_with_matchup_context(
            available_players=pool,
            matchup_context=context,
            player_schedules=_schedules(pool),
            league_players=context.your_roster,
            plays_today_teams={"MTL"},
        )

        base_scores, boosted_scores = _scores(base), _scores(boosted)
        base_ranks, boosted_ranks = _ranks(base), _ranks(boosted)

        # Boosted player: score strictly up, rank never worse
        assert boosted_scores["Weak Willy"] == pytest.approx(
            base_scores["Weak Willy"] + PLAYS_TODAY_OFFSET, abs=1e-9
        )
        assert boosted_ranks["Weak Willy"] <= base_ranks["Weak Willy"]

        # Everyone else's scores untouched
        for name in ("Elite Eddie", "Good Gary", "Mid Mike"):
            assert boosted_scores[name] == pytest.approx(base_scores[name], abs=1e-9)


class TestPenaltiesNeverRaise:
    def test_slot_conflicted_clone_ranks_below_free_clone(self):
        """Within one run (ordinal scores are only comparable within a run,
        ADR-0001): two stat-identical FAs, one slot-blocked and one free —
        the blocked one must score and rank lower."""

        def _clone(pid: int, name: str, position: str) -> PlayerStats:
            p = _skater(pid, name, goals=10, hits=40)
            p.position = position
            return p

        analyzer = EnhancedWaiverAnalyzer(playoff_mode=True)

        drop_c = _clone(50, "Drop C", "C")
        drop_lw = _clone(51, "Drop LW", "LW")
        # Elite blocker fills the single C slot every day and is drop-protected
        blocker = PlayerStats(
            player_id=52, player_name="Blocker Bob", team="TOR", position="C",
            games_played=40, goals=25, assists=25, points=50, shots=200,
        )
        context = MatchupContext(
            current_week=1,
            your_roster=[drop_c, drop_lw, blocker],
            opponent_roster=[],
            category_standings={"G": -0.5, "A": 0.1, "SOG": -1.5, "HIT": 0.5},
            losing_categories=["G", "SOG"],
            close_categories=["A"],
            winning_categories=["HIT"],
        )

        conflicted = _clone(100, "Conflicted Carl", "C")
        free = _clone(101, "Free Freddy", "LW")
        pool = [conflicted, free]

        daily = {
            "2026-08-08": {"TOR"},
            "2026-08-10": {"TOR"},
            "2026-08-12": {"TOR"},
        }
        schedules = {100: 3, 101: 3, 50: 3, 51: 3, 52: 3}

        recs = analyzer.analyze_with_matchup_context(
            available_players=pool,
            matchup_context=context,
            player_schedules=schedules,
            league_players=context.your_roster,
            daily_schedule=daily,
            roster_positions={"C": 1, "LW": 1},
        )

        by_name = {r.player.player_name: r for r in recs}
        carl = by_name["Conflicted Carl"]
        freddy = by_name["Free Freddy"]

        assert carl.bench_games > 0, "test setup must produce a slot conflict"
        assert freddy.bench_games == 0
        assert carl.total_score < freddy.total_score
        names = [r.player.player_name for r in recs]
        assert names.index("Conflicted Carl") > names.index("Free Freddy")


class TestWeightInfluence:
    def test_form_weight_is_realized_influence(self):
        """Two identical players differing only in form: score gap must equal
        w_form × normalized form gap exactly (ADR-0001's whole point)."""
        from unittest.mock import patch
        from fantasy_hockey.core.analyzers.performance_models import (
            PlayerPerformanceProfile,
        )

        analyzer = EnhancedWaiverAnalyzer()
        context = _context()
        twins = [
            _skater(100, "Twin Hot", goals=10),
            _skater(101, "Twin Cold", goals=10),
        ]

        def mock_analyze(season_stats, recent_weeks, categories):
            trend = 0.8 if season_stats.player_id == 100 else -0.8
            return PlayerPerformanceProfile(
                player_id=season_stats.player_id,
                player_name=season_stats.player_name,
                season_stats=season_stats,
                recent_weeks=[],
                trend_strength=trend,
                sample_confidence=0.8,
                recent_games_count=8,
            )

        with patch.object(
            analyzer.performance_analyzer, "analyze_player", side_effect=mock_analyze
        ):
            recs = analyzer.analyze_with_matchup_context(
                available_players=twins,
                matchup_context=context,
                player_schedules=_schedules(twins),
                league_players=context.your_roster,
                recent_performance={100: [twins[0]], 101: [twins[1]]},
            )

        scores = _scores(recs)
        # Identical quality → identical wev_n and drop_n; forms normalize to ±1
        expected_gap = WAIVER_COMPONENT_WEIGHTS["recent_form"] * 2.0
        assert scores["Twin Hot"] - scores["Twin Cold"] == pytest.approx(
            expected_gap, abs=1e-9
        )


class TestGoldenOrdering:
    def test_fixed_pool_ordering_snapshot(self):
        """Golden snapshot: any unintended reshuffle of this fixed synthetic
        pool is a model change and must be deliberate."""
        analyzer = EnhancedWaiverAnalyzer()
        context = _context()
        pool = [
            _skater(100, "Elite Eddie", goals=20, hits=20),
            _skater(101, "Good Gary", goals=14, hits=40),
            _skater(102, "Mid Mike", goals=10, hits=60),
            _skater(103, "Grinder Gus", goals=6, hits=120),
            _skater(104, "Weak Willy", goals=5, hits=30),
        ]
        schedules = {100: 2, 101: 4, 102: 3, 103: 4, 104: 3, 50: 3}

        recs = analyzer.analyze_with_matchup_context(
            available_players=pool,
            matchup_context=context,
            player_schedules=schedules,
            league_players=context.your_roster,
            trending_players={"Mid Mike": 2},
        )

        names = [r.player.player_name for r in recs]
        assert names == [
            "Elite Eddie",
            "Good Gary",
            "Mid Mike",
            "Grinder Gus",
            "Weak Willy",
        ]
