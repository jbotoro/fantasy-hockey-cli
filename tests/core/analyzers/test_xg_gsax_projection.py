"""Tests for xG blending and GSAx goalie projection in PerformanceAnalyzer."""

import pytest

from fantasy_hockey.core.analyzers.performance_analyzer import PerformanceAnalyzer
from fantasy_hockey.config.constants import (
    GSAX_MIN_GAMES,
    GSAX_SV_PCT_CEILING,
    GSAX_SV_PCT_FLOOR,
    LEAGUE_AVG_SV_PCT,
    XG_BLEND_ACTUAL_WEIGHT,
    XG_BLEND_XG_WEIGHT,
)
from fantasy_hockey.core.models import PlayerStats
from fantasy_hockey.services.moneypuck_models import (
    MoneyPuckGoalieStats,
    MoneyPuckSkaterStats,
)


@pytest.fixture
def analyzer() -> PerformanceAnalyzer:
    return PerformanceAnalyzer()


# --- xG Blending Tests ---


class TestXgBlending:
    """Tests for _apply_xg_blending."""

    def test_overperformer_regresses_down(self, analyzer: PerformanceAnalyzer):
        """Player with goals >> ixG should have blended rate lower than actual."""
        weighted = {"G": 0.60, "A": 0.40, "PTS": 1.00}
        xg_data = MoneyPuckSkaterStats(
            player_name="Lucky", team="TOR", position="C",
            games_played=40, goals=24, ixG=16.0, shots=150, icf=200.0,
        )
        # ixG/GP = 0.40, actual = 0.60
        # blended = 0.60 * 0.5 + 0.40 * 0.5 = 0.50

        result = analyzer._apply_xg_blending(weighted, xg_data)

        assert result["G"] == pytest.approx(0.50, rel=1e-6)
        assert result["G"] < 0.60  # Regressed down from actual

    def test_underperformer_regresses_up(self, analyzer: PerformanceAnalyzer):
        """Player with goals << ixG should have blended rate higher than actual."""
        weighted = {"G": 0.30, "A": 0.50, "PTS": 0.80}
        xg_data = MoneyPuckSkaterStats(
            player_name="Unlucky", team="MTL", position="C",
            games_played=40, goals=12, ixG=20.0, shots=160, icf=220.0,
        )
        # ixG/GP = 0.50, actual = 0.30
        # blended = 0.30 * 0.5 + 0.50 * 0.5 = 0.40

        result = analyzer._apply_xg_blending(weighted, xg_data)

        assert result["G"] == pytest.approx(0.40, rel=1e-6)
        assert result["G"] > 0.30  # Regressed up from actual

    def test_no_change_when_aligned(self, analyzer: PerformanceAnalyzer):
        """Player with goals == ixG should see no change."""
        weighted = {"G": 0.50}
        xg_data = MoneyPuckSkaterStats(
            player_name="Steady", team="BOS", position="C",
            games_played=40, goals=20, ixG=20.0, shots=150, icf=200.0,
        )

        result = analyzer._apply_xg_blending(weighted, xg_data)

        assert result["G"] == pytest.approx(0.50, rel=1e-6)

    def test_zero_games_no_blending(self, analyzer: PerformanceAnalyzer):
        """Zero games played should skip blending."""
        weighted = {"G": 0.50}
        xg_data = MoneyPuckSkaterStats(
            player_name="New", team="TOR", position="C",
            games_played=0, goals=0, ixG=0.0, shots=0, icf=0.0,
        )

        result = analyzer._apply_xg_blending(weighted, xg_data)

        assert result["G"] == 0.50  # Unchanged

    def test_other_categories_unchanged(self, analyzer: PerformanceAnalyzer):
        """Only G category should be affected by xG blending."""
        weighted = {"G": 0.50, "A": 0.40, "PTS": 0.90, "SOG": 3.0}
        xg_data = MoneyPuckSkaterStats(
            player_name="Test", team="TOR", position="C",
            games_played=40, goals=20, ixG=16.0, shots=150, icf=200.0,
        )

        result = analyzer._apply_xg_blending(weighted, xg_data)

        assert result["A"] == 0.40
        assert result["PTS"] == 0.90
        assert result["SOG"] == 3.0

    def test_blending_formula_uses_weights(self, analyzer: PerformanceAnalyzer):
        """Verify the exact blending formula."""
        actual_gpg = 0.70
        ixg_per_game = 0.30

        weighted = {"G": actual_gpg}
        xg_data = MoneyPuckSkaterStats(
            player_name="Test", team="TOR", position="C",
            games_played=50, goals=35, ixG=15.0, shots=200, icf=300.0,
        )

        result = analyzer._apply_xg_blending(weighted, xg_data)

        expected = actual_gpg * XG_BLEND_ACTUAL_WEIGHT + ixg_per_game * XG_BLEND_XG_WEIGHT
        assert result["G"] == pytest.approx(expected, rel=1e-6)


# --- GSAx Projection Tests ---


class TestGsaxProjection:
    """Tests for _apply_gsax_projection."""

    @pytest.fixture
    def goalie_stats(self) -> PlayerStats:
        return PlayerStats(
            player_id=1,
            player_name="Test Goalie",
            position="G",
            team="TOR",
            games_played=40,
            save_percentage=0.910,
        )

    def test_positive_gsax_projects_above_average(
        self, analyzer: PerformanceAnalyzer, goalie_stats: PlayerStats
    ):
        """Goalie with positive GSAx should project SV% above league average."""
        weighted = {"SV%": 0.910, "GAA": 2.80}
        gsax = MoneyPuckGoalieStats(
            player_name="Elite", team="TOR",
            games_played=40, shots_against=1000, goals_against=75,
            expected_goals_against=90.0, gsax=15.0,
        )

        result = analyzer._apply_gsax_projection(goalie_stats, weighted, gsax)

        assert result["SV%"] > LEAGUE_AVG_SV_PCT

    def test_negative_gsax_projects_below_average(
        self, analyzer: PerformanceAnalyzer, goalie_stats: PlayerStats
    ):
        """Goalie with negative GSAx should project SV% below league average."""
        weighted = {"SV%": 0.900, "GAA": 3.20}
        gsax = MoneyPuckGoalieStats(
            player_name="Bad", team="TOR",
            games_played=40, shots_against=1000, goals_against=110,
            expected_goals_against=95.0, gsax=-15.0,
        )

        result = analyzer._apply_gsax_projection(goalie_stats, weighted, gsax)

        assert result["SV%"] < LEAGUE_AVG_SV_PCT

    def test_zero_gsax_projects_league_average(
        self, analyzer: PerformanceAnalyzer, goalie_stats: PlayerStats
    ):
        """Goalie with 0 GSAx should project exactly league average."""
        weighted = {"SV%": 0.920}
        gsax = MoneyPuckGoalieStats(
            player_name="Average", team="TOR",
            games_played=40, shots_against=1000, goals_against=90,
            expected_goals_against=90.0, gsax=0.0,
        )

        result = analyzer._apply_gsax_projection(goalie_stats, weighted, gsax)

        assert result["SV%"] == pytest.approx(LEAGUE_AVG_SV_PCT, rel=1e-6)

    def test_sv_pct_clamped_to_ceiling(
        self, analyzer: PerformanceAnalyzer, goalie_stats: PlayerStats
    ):
        """Projected SV% should not exceed GSAX_SV_PCT_CEILING."""
        weighted = {"SV%": 0.920}
        gsax = MoneyPuckGoalieStats(
            player_name="Superhuman", team="TOR",
            games_played=40, shots_against=500, goals_against=20,
            expected_goals_against=60.0, gsax=40.0,  # Unrealistically high
        )

        result = analyzer._apply_gsax_projection(goalie_stats, weighted, gsax)

        assert result["SV%"] <= GSAX_SV_PCT_CEILING

    def test_sv_pct_clamped_to_floor(
        self, analyzer: PerformanceAnalyzer, goalie_stats: PlayerStats
    ):
        """Projected SV% should not go below GSAX_SV_PCT_FLOOR."""
        weighted = {"SV%": 0.880}
        gsax = MoneyPuckGoalieStats(
            player_name="Terrible", team="TOR",
            games_played=40, shots_against=500, goals_against=100,
            expected_goals_against=60.0, gsax=-40.0,  # Very bad
        )

        result = analyzer._apply_gsax_projection(goalie_stats, weighted, gsax)

        assert result["SV%"] >= GSAX_SV_PCT_FLOOR

    def test_low_sample_size_dampened(
        self, analyzer: PerformanceAnalyzer, goalie_stats: PlayerStats
    ):
        """GSAx adjustment should be dampened for <GSAX_MIN_GAMES."""
        weighted_full = {"SV%": 0.910}
        weighted_small = {"SV%": 0.910}

        full_sample = MoneyPuckGoalieStats(
            player_name="Full", team="TOR",
            games_played=40, shots_against=1000, goals_against=75,
            expected_goals_against=90.0, gsax=15.0,
        )
        small_sample = MoneyPuckGoalieStats(
            player_name="Small", team="TOR",
            games_played=5, shots_against=125, goals_against=10,
            expected_goals_against=12.0, gsax=2.0,
        )

        result_full = analyzer._apply_gsax_projection(
            goalie_stats, weighted_full, full_sample
        )
        result_small = analyzer._apply_gsax_projection(
            goalie_stats, weighted_small, small_sample
        )

        # Small sample gets dampened — adjustment should be smaller per GSAx unit
        full_adjustment = abs(result_full["SV%"] - LEAGUE_AVG_SV_PCT)
        small_adjustment = abs(result_small["SV%"] - LEAGUE_AVG_SV_PCT)

        # With 5 games out of min 10, dampening = 0.5
        # full: 15/1000 = 0.015, small: (2/125) * 0.5 = 0.008
        assert full_adjustment > small_adjustment

    def test_skater_not_affected(self, analyzer: PerformanceAnalyzer):
        """Skater stats should pass through unchanged."""
        skater = PlayerStats(
            player_id=2, player_name="Skater", position="C",
            team="TOR", games_played=40,
        )
        weighted = {"G": 0.50, "A": 0.40}
        gsax = MoneyPuckGoalieStats(
            player_name="Goalie", team="TOR",
            games_played=40, shots_against=1000, goals_against=80,
            expected_goals_against=90.0, gsax=10.0,
        )

        result = analyzer._apply_gsax_projection(skater, weighted, gsax)

        assert result["G"] == 0.50
        assert result["A"] == 0.40

    def test_zero_shots_no_error(
        self, analyzer: PerformanceAnalyzer, goalie_stats: PlayerStats
    ):
        """Zero shots against should return unchanged projections."""
        weighted = {"SV%": 0.910}
        gsax = MoneyPuckGoalieStats(
            player_name="NoData", team="TOR",
            games_played=0, shots_against=0, goals_against=0,
            expected_goals_against=0.0, gsax=0.0,
        )

        result = analyzer._apply_gsax_projection(goalie_stats, weighted, gsax)

        assert result["SV%"] == 0.910  # Unchanged
