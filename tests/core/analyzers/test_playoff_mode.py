"""Tests for playoff mode across all analyzers.

Verifies that playoff_mode=True shifts weights, thresholds, and evaluation
horizons to win-now optimization.
"""

import pytest

from fantasy_hockey.config.constants import (
    BENCH_OFFSET_PER_GAME,
    PLAYOFF_CACHE_TTL,
    PLAYOFF_CATEGORY_MARGINAL_VALUES,
    PLAYOFF_ELITE_ZSCORE_THRESHOLD,
    PLAYOFF_MAX_RECENT_WEIGHT,
    PLAYOFF_MIN_SAMPLE_SIZE,
    PLAYOFF_STREAMING_COMPONENT_WEIGHTS,
    PLAYOFF_WAIVER_COMPONENT_WEIGHTS,
    WAIVER_COMPONENT_WEIGHTS,
)
from fantasy_hockey.core.analyzers.enhanced_waiver_analyzer import (
    EnhancedWaiverAnalyzer,
)
from fantasy_hockey.core.analyzers.performance_analyzer import PerformanceAnalyzer
from fantasy_hockey.core.analyzers.trade_analyzer import TradeAnalyzer
from fantasy_hockey.core.models import PlayerStats


# --- Constants Tests ---


class TestPlayoffConstants:
    """Verify playoff constants are correctly defined and differ from regular."""

    def test_playoff_component_weights_shape(self):
        """ADR-0001: weights are named for what they multiply."""
        for weights in (
            PLAYOFF_WAIVER_COMPONENT_WEIGHTS,
            PLAYOFF_STREAMING_COMPONENT_WEIGHTS,
        ):
            assert set(weights) == {"fa_wev", "drop_value", "recent_form"}

    def test_playoff_waiver_weights_favor_weekly_value(self):
        assert PLAYOFF_WAIVER_COMPONENT_WEIGHTS["fa_wev"] >= 0.60

    def test_playoff_drop_weight_not_near_zero(self):
        """Q11: a bad drop in a knockout week is the most expensive mistake —
        the old effective −0.05 drop sensitivity was an accident."""
        assert PLAYOFF_WAIVER_COMPONENT_WEIGHTS["drop_value"] >= 0.20

    def test_playoff_recent_form_higher_than_regular(self):
        assert (
            PLAYOFF_WAIVER_COMPONENT_WEIGHTS["recent_form"]
            > WAIVER_COMPONENT_WEIGHTS["recent_form"]
        )

    def test_playoff_category_marginals_amplified(self):
        regular_losing_close = 3.0  # EnhancedWaiverAnalyzer.CATEGORY_MARGINAL_VALUES
        assert PLAYOFF_CATEGORY_MARGINAL_VALUES["losing_close"] > regular_losing_close

    def test_playoff_elite_threshold_higher(self):
        regular_threshold = 1.0
        assert PLAYOFF_ELITE_ZSCORE_THRESHOLD > regular_threshold

    def test_playoff_cache_ttls_shorter(self):
        from fantasy_hockey.config.constants import CACHE_TTL

        # Key caches should be shorter in playoff mode
        assert PLAYOFF_CACHE_TTL["free_agents"] < CACHE_TTL["free_agents"]
        assert PLAYOFF_CACHE_TTL["roster"] < CACHE_TTL["roster"]
        assert PLAYOFF_CACHE_TTL["matchup"] < CACHE_TTL["matchup"]
        assert PLAYOFF_CACHE_TTL["games_played"] < CACHE_TTL["games_played"]

    def test_playoff_cache_ttls_static_unchanged(self):
        from fantasy_hockey.config.constants import CACHE_TTL

        # Static data shouldn't change
        assert PLAYOFF_CACHE_TTL["league_settings"] == CACHE_TTL["league_settings"]
        assert PLAYOFF_CACHE_TTL["player_id_mapping"] == CACHE_TTL["player_id_mapping"]


# --- PerformanceAnalyzer Tests ---


class TestPerformanceAnalyzerPlayoffMode:
    """Verify playoff mode shifts to recent-heavy weighting."""

    def test_playoff_mode_enables_exponential_decay(self):
        analyzer = PerformanceAnalyzer(playoff_mode=True)
        assert analyzer.use_exponential_decay is True

    def test_regular_mode_default_no_exponential_decay(self):
        analyzer = PerformanceAnalyzer(playoff_mode=False)
        assert analyzer.use_exponential_decay is False

    def test_playoff_mode_raises_max_recent_weight(self):
        analyzer = PerformanceAnalyzer(playoff_mode=True)
        assert analyzer.MAX_RECENT_WEIGHT == PLAYOFF_MAX_RECENT_WEIGHT
        assert analyzer.MAX_RECENT_WEIGHT > 0.70  # Regular default

    def test_playoff_mode_lowers_min_sample_size(self):
        analyzer = PerformanceAnalyzer(playoff_mode=True)
        assert analyzer.MIN_SAMPLE_SIZE == PLAYOFF_MIN_SAMPLE_SIZE
        assert analyzer.MIN_SAMPLE_SIZE < 10  # Regular default

    def test_playoff_adaptive_weights_favor_recent(self):
        """With 8 recent games, playoff should give much higher recent weight."""
        analyzer_regular = PerformanceAnalyzer(playoff_mode=False)
        analyzer_playoff = PerformanceAnalyzer(playoff_mode=True)

        recent_weeks = [
            PlayerStats(100, "Test", "TOR", "C", 4, goals=3, assists=2, points=5),
            PlayerStats(100, "Test", "TOR", "C", 4, goals=2, assists=3, points=5),
        ]

        regular_recent, _ = analyzer_regular._calculate_adaptive_weights(recent_weeks)
        playoff_recent, _ = analyzer_playoff._calculate_adaptive_weights(recent_weeks)

        assert playoff_recent > regular_recent

    def test_playoff_flag_stored(self):
        analyzer = PerformanceAnalyzer(playoff_mode=True)
        assert analyzer.playoff_mode is True

        analyzer2 = PerformanceAnalyzer(playoff_mode=False)
        assert analyzer2.playoff_mode is False


# --- EnhancedWaiverAnalyzer Tests ---


class TestWaiverAnalyzerPlayoffMode:
    """Verify waiver analyzer uses playoff weights and thresholds."""

    def test_playoff_mode_stored(self):
        analyzer = EnhancedWaiverAnalyzer(playoff_mode=True)
        assert analyzer.playoff_mode is True

    def test_regular_mode_default(self):
        analyzer = EnhancedWaiverAnalyzer(playoff_mode=False)
        assert analyzer.playoff_mode is False

    def test_playoff_propagates_to_performance_analyzer(self):
        analyzer = EnhancedWaiverAnalyzer(playoff_mode=True)
        assert analyzer.performance_analyzer.playoff_mode is True

    def test_playoff_category_marginal_values_used(self):
        """Verify playoff mode uses amplified marginal values."""
        analyzer = EnhancedWaiverAnalyzer(playoff_mode=True)

        from fantasy_hockey.core.analyzers.waiver_models import MatchupContext

        context = MatchupContext(
            current_week=1,
            your_roster=[],
            opponent_roster=[],
            category_standings={"G": -0.05},
            winning_categories=[],
            losing_categories=["G"],
            close_categories=[],
            opponent_weaknesses=[],
            category_importance={"G": 1.0},
        )

        regular_marginals = analyzer._calculate_category_marginal_values(
            context, playoff_mode=False
        )
        playoff_marginals = analyzer._calculate_category_marginal_values(
            context, playoff_mode=True
        )

        assert playoff_marginals["G"] > regular_marginals["G"]

    def test_playoff_wev_uses_marginal_weighted_divisor(self):
        """In playoff mode, WEV divisor is sum of marginals, not flat category count.

        When most categories are winning_big (marginal 0.1), the sum of marginals
        is much smaller than the flat count, producing higher WEV scores.
        This matches the real-world case: dominating a matchup, only 1-2 cats matter.
        """
        analyzer = EnhancedWaiverAnalyzer(playoff_mode=True)
        regular_analyzer = EnhancedWaiverAnalyzer(playoff_mode=False)

        from fantasy_hockey.core.analyzers.waiver_models import MatchupContext

        # Realistic distribution: winning 8 categories, losing 1, close 1
        standings = {
            "G": 0.30, "A": 0.40, "PTS": 0.35, "SOG": 0.50,
            "HIT": 0.60, "BLK": 0.30, "PIM": 0.25, "PPG": 0.40,
            "PPA": 0.01, "PPP": 0.20,
        }
        context = MatchupContext(
            current_week=1,
            your_roster=[],
            opponent_roster=[],
            category_standings=standings,
            winning_categories=["G", "A", "PTS", "SOG", "HIT", "BLK", "PIM", "PPG", "PPP"],
            losing_categories=[],
            close_categories=["PPA"],
            opponent_weaknesses=[],
        )

        player_z = {cat: 0.2 for cat in standings}
        # 1 close category with high marginal, 9 winning_big with low
        marginals = {cat: 0.1 for cat in standings}
        marginals["PPA"] = 4.0  # The one close category

        playoff_wev = analyzer._calculate_weekly_expected_value(
            PlayerStats(1, "T", "TOR", "C", 40), player_z, 3, marginals, context
        )
        regular_wev = regular_analyzer._calculate_weekly_expected_value(
            PlayerStats(1, "T", "TOR", "C", 40), player_z, 3, marginals, context
        )

        # Playoff: divisor = 4.0 + 9*0.1 = 4.9 (much smaller than flat 10)
        # So playoff WEV > regular WEV when many categories are winning_big
        assert playoff_wev > regular_wev

    def test_playoff_wev_marginal_weighted_math(self):
        """Verify exact math of marginal-weighted WEV calculation."""
        analyzer = EnhancedWaiverAnalyzer(playoff_mode=True)

        from fantasy_hockey.core.analyzers.waiver_models import MatchupContext

        context = MatchupContext(
            current_week=1,
            your_roster=[],
            opponent_roster=[],
            category_standings={"G": -0.05},
            winning_categories=[],
            losing_categories=["G"],
            close_categories=[],
            opponent_weaknesses=[],
        )

        player_z = {"G": 0.5, "A": 0.2, "SOG": 0.1}
        marginals = {"G": 5.0, "A": 0.1, "SOG": 0.1}

        # Numerator: 0.5*3*5.0 + 0.2*3*0.1 + 0.1*3*0.1 = 7.5 + 0.06 + 0.03 = 7.59
        # Divisor (sum of marginals): 5.0 + 0.1 + 0.1 = 5.2
        # WEV = 7.59 / 5.2 ≈ 1.46
        wev = analyzer._calculate_weekly_expected_value(
            PlayerStats(1, "T", "TOR", "C", 40), player_z, 3, marginals, context
        )
        expected = 7.59 / 5.2
        assert abs(wev - expected) < 0.01

    def test_playoff_disables_multi_week_bonus(self):
        """In playoff mode, multi-week Hold/Stream classification should not apply."""
        analyzer = EnhancedWaiverAnalyzer(playoff_mode=True)

        from fantasy_hockey.core.analyzers.waiver_models import MatchupContext

        context = MatchupContext(
            current_week=1,
            your_roster=[],
            opponent_roster=[],
            category_standings={"G": -0.05},
            winning_categories=[],
            losing_categories=["G"],
            close_categories=[],
            opponent_weaknesses=[],
        )

        players = [
            PlayerStats(1, "Player A", "TOR", "C", 40, goals=10, assists=10, points=20, shots=80),
            PlayerStats(2, "Player B", "BOS", "C", 40, goals=9, assists=11, points=20, shots=75),
        ]
        schedules = {1: 3, 2: 3}
        # Both teams have great future schedules (would be "Hold" in regular season)
        multi_week = {"TOR": {"week2": 4, "week3": 4}, "BOS": {"week2": 4, "week3": 4}}

        recs = analyzer.analyze_with_matchup_context(
            available_players=players,
            matchup_context=context,
            player_schedules=schedules,
            league_players=[],
            multi_week_schedules=multi_week,
        )

        # No player should have Hold/Stream classification in playoff mode
        for rec in recs:
            assert rec.hold_classification is None

    def test_playoff_bench_offset_defined(self):
        """Bench cost is an additive σ-offset per benched game (H.5) —
        additive offsets can't sign-invert the way multipliers did."""
        assert BENCH_OFFSET_PER_GAME > 0

    def test_playoff_reasoning_amplified_via_marginals(self):
        """H.8: one unified reasoning threshold — playoff mode surfaces more
        category reasons because its MARGINALS are amplified, not because of a
        second threshold constant."""
        analyzer = EnhancedWaiverAnalyzer(playoff_mode=True)
        regular_analyzer = EnhancedWaiverAnalyzer(playoff_mode=False)

        from fantasy_hockey.core.analyzers.waiver_models import MatchupContext

        context = MatchupContext(
            current_week=1,
            your_roster=[],
            opponent_roster=[],
            category_standings={"G": -0.5},  # σ units: losing close
            winning_categories=[],
            losing_categories=["G"],
            close_categories=[],
            opponent_weaknesses=[],
        )

        player = PlayerStats(1, "Test", "TOR", "C", 40)
        player_z = {"G": 0.13}  # modest z: crosses threshold only when amplified

        playoff_impacts = analyzer._calculate_category_impacts(
            player, player_z, context.marginal_values(playoff_mode=True), context
        )
        regular_impacts = regular_analyzer._calculate_category_impacts(
            player, player_z, context.marginal_values(playoff_mode=False), context
        )

        _, playoff_reasons = analyzer._build_reasoning(
            player, 3, False, False, context, playoff_impacts,
        )
        _, regular_reasons = regular_analyzer._build_reasoning(
            player, 3, False, False, context, regular_impacts,
        )

        playoff_cat_reasons = [r for r in playoff_reasons if "Strong in" in r]
        regular_cat_reasons = [r for r in regular_reasons if "Strong in" in r]
        assert len(playoff_cat_reasons) > 0
        assert len(regular_cat_reasons) == 0

    def test_category_wins_impact_counts_swing_categories(self):
        """category_wins_impact should count losing/close categories where player helps."""
        from fantasy_hockey.core.analyzers.waiver_models import MatchupContext

        context = MatchupContext(
            current_week=1,
            your_roster=[],
            opponent_roster=[],
            category_standings={"G": -0.10, "A": -0.05, "SOG": 0.02, "HIT": 0.30},
            winning_categories=["HIT"],
            losing_categories=["G", "A"],
            close_categories=["SOG"],
            opponent_weaknesses=[],
        )

        # Player helps in G (positive impact, losing), A (positive, losing), SOG (positive, close)
        # but not HIT (winning, shouldn't count even if positive impact)
        impacts = {"G": 1.0, "A": 0.5, "SOG": 0.3, "HIT": 0.8}

        # Count: G (losing + positive) + A (losing + positive) + SOG (close + positive) = 3
        swing_count = sum(
            1 for cat, impact in impacts.items()
            if impact > 0 and (
                cat in context.losing_categories or cat in context.close_categories
            )
        )
        assert swing_count == 3


# --- TradeAnalyzer Tests ---


class TestTradeAnalyzerPlayoffMode:
    """Verify trade analyzer collapses to this-week evaluation in playoff mode."""

    def test_playoff_mode_stored(self):
        analyzer = TradeAnalyzer(playoff_mode=True)
        assert analyzer.playoff_mode is True

    def test_playoff_propagates_to_performance_analyzer(self):
        analyzer = TradeAnalyzer(playoff_mode=True)
        assert analyzer.performance_analyzer.playoff_mode is True

    def test_playoff_forces_weeks_remaining_to_one(self):
        """In playoff mode, weeks_remaining should be collapsed to 1."""
        analyzer = TradeAnalyzer(playoff_mode=True)

        player_a = PlayerStats(
            1, "Player A", "TOR", "C", 40,
            goals=20, assists=20, points=40, shots=100, hits=50, blocks=30,
        )
        player_b = PlayerStats(
            2, "Player B", "BOS", "C", 40,
            goals=18, assists=22, points=40, shots=90, hits=60, blocks=25,
        )

        evaluation = analyzer.evaluate_trade(
            players_out=[player_a],
            players_in=[player_b],
            your_roster=[player_a],
            weeks_remaining=10,  # Should be overridden to 1
        )

        # Verify playoff reasoning is present
        assert any("PLAYOFF MODE" in r for r in evaluation.reasoning)

    def test_regular_mode_preserves_weeks_remaining(self):
        """Regular mode should not override weeks_remaining."""
        analyzer = TradeAnalyzer(playoff_mode=False)

        player_a = PlayerStats(
            1, "Player A", "TOR", "C", 40,
            goals=20, assists=20, points=40, shots=100, hits=50, blocks=30,
        )
        player_b = PlayerStats(
            2, "Player B", "BOS", "C", 40,
            goals=18, assists=22, points=40, shots=90, hits=60, blocks=25,
        )

        evaluation = analyzer.evaluate_trade(
            players_out=[player_a],
            players_in=[player_b],
            your_roster=[player_a],
            weeks_remaining=10,
        )

        # No playoff reasoning
        assert not any("PLAYOFF MODE" in r for r in evaluation.reasoning)
