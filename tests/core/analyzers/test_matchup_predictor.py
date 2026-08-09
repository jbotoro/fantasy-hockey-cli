"""Tests for MatchupPredictor — projection, goalie fallback, and confidence."""

import pytest
from fantasy_hockey.core.models import PlayerStats
from fantasy_hockey.core.analyzers.matchup_predictor import MatchupPredictor
from fantasy_hockey.config.constants import LEAGUE_AVG_GAA, LEAGUE_AVG_SV_PCT


class TestMatchupPredictor:
    """Test suite for MatchupPredictor."""

    @pytest.fixture
    def predictor(self) -> MatchupPredictor:
        return MatchupPredictor()

    @pytest.fixture
    def categories(self) -> list[str]:
        return ["G", "A", "PTS", "SOG", "HIT", "W", "GAA", "SV%"]

    # --- Bug #3: Goalie fallback ---

    def test_goalie_fallback_when_no_goalie_data(
        self, predictor: MatchupPredictor, categories: list[str]
    ) -> None:
        """When a team has no goalie projections, should use league-average fallback."""
        # Team with only skaters (no goalies)
        skater = PlayerStats(
            player_id=1, player_name="Skater", team="TOR",
            position="C", games_played=40, goals=20, assists=20,
            points=40, shots=100, hits=30,
        )
        schedule = {1: 3}

        proj = predictor._project_team_stats(
            roster=[skater], schedule=schedule, categories=categories
        )

        # Should fall back to league averages, NOT 0
        assert proj["GAA"] == pytest.approx(LEAGUE_AVG_GAA)
        assert proj["SV%"] == pytest.approx(LEAGUE_AVG_SV_PCT)

    def test_goalie_stats_projected_when_data_exists(
        self, predictor: MatchupPredictor, starter_goalie: PlayerStats,
        categories: list[str],
    ) -> None:
        """When goalie data exists, should use actual weighted projection."""
        schedule = {starter_goalie.player_id: 2}

        proj = predictor._project_team_stats(
            roster=[starter_goalie], schedule=schedule, categories=categories
        )

        # Should use goalie's actual rate stats, not fallback
        assert proj["GAA"] == pytest.approx(2.10)
        assert proj["SV%"] == pytest.approx(0.930)

    def test_goalie_fallback_not_zero_for_opponent(
        self, predictor: MatchupPredictor, categories: list[str]
    ) -> None:
        """Bug #3 regression: opponent goalie stats should never be 0 when no data."""
        # Simulate opponent with no goalie in schedule
        opponent_skater = PlayerStats(
            player_id=100, player_name="Opp Skater", team="BOS",
            position="C", games_played=40, goals=15, assists=20,
            points=35, shots=90, hits=40,
        )
        opponent_goalie = PlayerStats(
            player_id=101, player_name="Opp Goalie", team="BOS",
            position="G", games_played=25, wins=12,
            gaa=2.80, save_percentage=0.910, saves=600, goals_against=70,
        )

        # Schedule with 0 games for goalie (e.g., rest of week)
        schedule = {100: 3, 101: 0}

        proj = predictor._project_team_stats(
            roster=[opponent_skater, opponent_goalie],
            schedule=schedule,
            categories=categories,
        )

        # SV% of 0.0 would be disastrously wrong
        assert proj["SV%"] > 0.800, "SV% should never be 0 — fallback expected"
        assert proj["GAA"] > 0, "GAA should never be 0 — fallback expected"

    # --- Matchup analyze ---

    def test_analyze_returns_correct_structure(
        self, predictor: MatchupPredictor, sample_roster: list[PlayerStats],
        sample_schedule: dict[int, int],
    ) -> None:
        """analyze() should return a MatchupPrediction with expected fields."""
        categories = ["G", "A", "PTS", "SOG", "HIT"]
        prediction = predictor.analyze(
            team_roster=sample_roster,
            opponent_roster=sample_roster,
            team_schedule=sample_schedule,
            opponent_schedule=sample_schedule,
            league_players=sample_roster,
            week=1,
            categories=categories,
        )

        assert prediction.week == 1
        assert prediction.projected_wins + prediction.projected_losses + prediction.projected_ties == len(categories)
        assert 0.0 <= prediction.confidence <= 1.0
        for cat in categories:
            assert cat in prediction.category_predictions

    def test_analyze_same_team_all_ties(
        self, predictor: MatchupPredictor, sample_roster: list[PlayerStats],
        sample_schedule: dict[int, int],
    ) -> None:
        """Same team vs itself should tie every category."""
        categories = ["G", "A", "PTS"]
        prediction = predictor.analyze(
            team_roster=sample_roster,
            opponent_roster=sample_roster,
            team_schedule=sample_schedule,
            opponent_schedule=sample_schedule,
            league_players=sample_roster,
            week=1,
            categories=categories,
        )
        assert prediction.projected_ties == len(categories)

    # --- Confidence ---

    def test_margin_confidence_zero_zero_returns_50(
        self, predictor: MatchupPredictor
    ) -> None:
        """Both 0 should return 50% confidence (coin flip)."""
        assert predictor._calculate_margin_confidence(0, 0, "G") == pytest.approx(0.50)

    def test_margin_confidence_large_margin_high_confidence(
        self, predictor: MatchupPredictor
    ) -> None:
        """Large margin should produce high confidence."""
        conf = predictor._calculate_margin_confidence(100, 20, "G")
        assert conf > 0.80

    def test_margin_confidence_rate_stats_amplified(
        self, predictor: MatchupPredictor
    ) -> None:
        """SV% and GAA should have amplified margins (small diffs matter more)."""
        # Same margin for rate vs counting stat
        rate_conf = predictor._calculate_margin_confidence(0.920, 0.900, "SV%")
        counting_conf = predictor._calculate_margin_confidence(0.920, 0.900, "G")
        assert rate_conf > counting_conf

    def test_margin_confidence_clamped(
        self, predictor: MatchupPredictor
    ) -> None:
        """Confidence should be clamped between 0.50 and 0.95."""
        conf = predictor._calculate_margin_confidence(1000, 1, "G")
        assert conf <= 0.95
        conf = predictor._calculate_margin_confidence(50, 50, "G")
        assert conf >= 0.50
