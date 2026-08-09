"""Tests for PlayerValueCalculator risk-adjusted valuation."""

import pytest

from fantasy_hockey.core.models import MatchupContext, PlayerStats
from fantasy_hockey.core.optimizers.player_value_calculator import (
    PlayerValueCalculator,
)


@pytest.fixture
def calculator() -> PlayerValueCalculator:
    return PlayerValueCalculator()


@pytest.fixture
def matchup_context() -> MatchupContext:
    return MatchupContext(
        winning_categories=["G", "A", "PTS"],
        close_categories=["SOG", "HIT"],
        losing_categories=["BLK", "PPP"],
    )


@pytest.fixture
def consistent_skater() -> PlayerStats:
    """Low-variance player: steady producer."""
    return PlayerStats(
        player_id=1,
        player_name="Steady Steve",
        position="C",
        team="TOR",
        games_played=40,
        goals=15,
        assists=20,
        points=35,
        plus_minus=5,
        pim=10,
        ppg=3,
        ppa=5,
        shots=100,
        hits=40,
        blocks=30,
        faceoff_wins=200,
    )


@pytest.fixture
def volatile_skater() -> PlayerStats:
    """High-variance player: boom-or-bust."""
    return PlayerStats(
        player_id=2,
        player_name="Volatile Vic",
        position="C",
        team="MTL",
        games_played=40,
        goals=15,
        assists=20,
        points=35,
        plus_minus=5,
        pim=10,
        ppg=3,
        ppa=5,
        shots=100,
        hits=40,
        blocks=30,
        faceoff_wins=200,
    )


@pytest.fixture
def low_variance() -> dict[str, float]:
    return {"G": 0.1, "A": 0.1, "PTS": 0.1, "SOG": 0.1, "HIT": 0.1, "BLK": 0.1, "PPP": 0.1}


@pytest.fixture
def high_variance() -> dict[str, float]:
    return {"G": 0.8, "A": 0.8, "PTS": 0.8, "SOG": 0.8, "HIT": 0.8, "BLK": 0.8, "PPP": 0.8}


class TestVarianceAdjustment:
    """Tests for _apply_variance_adjustment."""

    def test_winning_category_penalizes_high_variance(
        self, calculator: PlayerValueCalculator
    ):
        """High variance in winning category should reduce value (protect lead)."""
        ctx = MatchupContext(winning_categories=["G"])
        raw_z = 1.0

        adjusted_low = calculator._apply_variance_adjustment(raw_z, "G", 0.1, ctx)
        adjusted_high = calculator._apply_variance_adjustment(raw_z, "G", 0.8, ctx)

        assert adjusted_low > adjusted_high
        assert adjusted_low == pytest.approx(1.0 / 1.1, rel=1e-6)
        assert adjusted_high == pytest.approx(1.0 / 1.8, rel=1e-6)

    def test_losing_category_boosts_high_variance(
        self, calculator: PlayerValueCalculator
    ):
        """High variance in losing category should increase value (need upside)."""
        ctx = MatchupContext(losing_categories=["BLK"])
        raw_z = 1.0

        adjusted_low = calculator._apply_variance_adjustment(raw_z, "BLK", 0.1, ctx)
        adjusted_high = calculator._apply_variance_adjustment(raw_z, "BLK", 0.8, ctx)

        assert adjusted_high > adjusted_low
        assert adjusted_low == pytest.approx(1.1, rel=1e-6)
        assert adjusted_high == pytest.approx(1.8, rel=1e-6)

    def test_close_category_no_adjustment(
        self, calculator: PlayerValueCalculator
    ):
        """Close categories should not be adjusted by variance."""
        ctx = MatchupContext(close_categories=["SOG"])
        raw_z = 1.5

        adjusted = calculator._apply_variance_adjustment(raw_z, "SOG", 0.8, ctx)

        assert adjusted == raw_z

    def test_uncategorized_category_no_adjustment(
        self, calculator: PlayerValueCalculator
    ):
        """Category not in any matchup list should not be adjusted."""
        ctx = MatchupContext(
            winning_categories=["G"],
            losing_categories=["BLK"],
            close_categories=["SOG"],
        )
        raw_z = 1.0

        adjusted = calculator._apply_variance_adjustment(raw_z, "HIT", 0.5, ctx)

        assert adjusted == raw_z

    def test_zero_variance_winning_no_penalty(
        self, calculator: PlayerValueCalculator
    ):
        """Zero variance in winning category = maximum consistency = no penalty."""
        ctx = MatchupContext(winning_categories=["G"])
        raw_z = 1.0

        adjusted = calculator._apply_variance_adjustment(raw_z, "G", 0.0, ctx)

        assert adjusted == raw_z  # 1.0 / (1.0 + 0.0) = 1.0


class TestContextualValueWithVariance:
    """Tests for _calculate_contextual_value with variance data."""

    def test_winning_prefers_consistent_player(
        self,
        calculator: PlayerValueCalculator,
        consistent_skater: PlayerStats,
        volatile_skater: PlayerStats,
        low_variance: dict,
        high_variance: dict,
    ):
        """In all-winning matchup, consistent player should score higher."""
        all_winning = MatchupContext(
            winning_categories=["G", "A", "PTS", "SOG", "HIT", "BLK", "PPP"]
        )
        z_scores = {"G": 1.0, "A": 1.0, "PTS": 1.0, "SOG": 1.0, "HIT": 1.0, "BLK": 1.0, "PPP": 1.0}

        consistent_val = calculator._calculate_contextual_value(
            consistent_skater, z_scores, all_winning, low_variance
        )
        volatile_val = calculator._calculate_contextual_value(
            volatile_skater, z_scores, all_winning, high_variance
        )

        assert consistent_val > volatile_val

    def test_losing_prefers_volatile_player(
        self,
        calculator: PlayerValueCalculator,
        consistent_skater: PlayerStats,
        volatile_skater: PlayerStats,
        low_variance: dict,
        high_variance: dict,
    ):
        """In losing categories, volatile player should score higher."""
        ctx = MatchupContext(losing_categories=["G", "A", "PTS", "SOG", "HIT", "BLK", "PPP"])
        z_scores = {"G": 1.0, "A": 1.0, "PTS": 1.0, "SOG": 1.0, "HIT": 1.0, "BLK": 1.0, "PPP": 1.0}

        consistent_val = calculator._calculate_contextual_value(
            consistent_skater, z_scores, ctx, low_variance
        )
        volatile_val = calculator._calculate_contextual_value(
            volatile_skater, z_scores, ctx, high_variance
        )

        assert volatile_val > consistent_val

    def test_no_variance_data_matches_original_behavior(
        self,
        calculator: PlayerValueCalculator,
        consistent_skater: PlayerStats,
        matchup_context: MatchupContext,
    ):
        """Without variance data, contextual value is unchanged."""
        z_scores = {"G": 1.0, "A": 0.5, "PTS": 0.8}

        value_without = calculator._calculate_contextual_value(
            consistent_skater, z_scores, matchup_context, None
        )
        value_empty = calculator._calculate_contextual_value(
            consistent_skater, z_scores, matchup_context, {}
        )

        assert value_without == value_empty


class TestCalculateValuesIntegration:
    """Integration tests for calculate_values with variance_data."""

    def test_variance_data_changes_rankings(
        self,
        calculator: PlayerValueCalculator,
        consistent_skater: PlayerStats,
        volatile_skater: PlayerStats,
        low_variance: dict,
        high_variance: dict,
    ):
        """Variance data should affect relative player rankings.

        Uses _calculate_contextual_value directly with known z-scores
        to isolate variance effect from z-score calculation.
        """
        ctx = MatchupContext(
            winning_categories=["G", "A", "PTS", "SOG", "HIT", "BLK", "PPP"]
        )
        z_scores = {
            "G": 1.0, "A": 1.0, "PTS": 1.0, "SOG": 1.0,
            "HIT": 1.0, "BLK": 1.0, "PPP": 1.0,
        }

        consistent_val = calculator._calculate_contextual_value(
            consistent_skater, z_scores, ctx, low_variance
        )
        volatile_val = calculator._calculate_contextual_value(
            volatile_skater, z_scores, ctx, high_variance
        )

        # With identical z-scores, low-variance player wins in all-winning matchup
        assert consistent_val > volatile_val

    def test_no_variance_data_backward_compatible(
        self,
        calculator: PlayerValueCalculator,
        consistent_skater: PlayerStats,
        matchup_context: MatchupContext,
    ):
        """Calling without variance_data produces same result as before."""
        roster = [consistent_skater]
        games = {1: True}

        values_no_var = calculator.calculate_values(roster, games, matchup_context)
        values_none_var = calculator.calculate_values(
            roster, games, matchup_context, variance_data=None
        )

        assert values_no_var == values_none_var
