"""Tests for CategoryScorer — stat projection, comparison, and per-game calculations."""

import pytest
from fantasy_hockey.core.models import PlayerStats
from fantasy_hockey.core.scorers.category_scorer import CategoryScorer


class TestCategoryScorer:
    """Test suite for CategoryScorer."""

    @pytest.fixture
    def scorer(self) -> CategoryScorer:
        return CategoryScorer()

    @pytest.fixture
    def skater_scorer(self) -> CategoryScorer:
        return CategoryScorer(categories=["G", "A", "PTS", "SOG", "HIT"])

    # --- project_stats ---

    def test_project_stats_counting_stats_per_game(
        self, scorer: CategoryScorer, elite_skater: PlayerStats
    ) -> None:
        """Counting stats should scale linearly with games."""
        proj = scorer.project_stats(elite_skater, games=4, use_per_game=True)
        # elite_skater: 25 goals / 40 GP = 0.625 GPG * 4 games = 2.5
        assert proj["G"] == pytest.approx(2.5)
        # 40 assists / 40 GP = 1.0 APG * 4 = 4.0
        assert proj["A"] == pytest.approx(4.0)

    def test_project_stats_rate_stats_unchanged(
        self, scorer: CategoryScorer, starter_goalie: PlayerStats
    ) -> None:
        """Rate stats (GAA, SV%) should stay the same regardless of games projected."""
        proj = scorer.project_stats(starter_goalie, games=3, use_per_game=True)
        assert proj["GAA"] == pytest.approx(2.10)
        assert proj["SV%"] == pytest.approx(0.930)

    def test_project_stats_zero_games_played_returns_zeroes(
        self, scorer: CategoryScorer
    ) -> None:
        """Player with 0 GP should return all zeroes."""
        player = PlayerStats(
            player_id=99, player_name="Ghost", team="NYR",
            position="C", games_played=0,
        )
        proj = scorer.project_stats(player, games=4)
        assert all(v == 0.0 for v in proj.values())

    def test_project_stats_ppp_derived_from_components(
        self, scorer: CategoryScorer, elite_skater: PlayerStats
    ) -> None:
        """PPP should be derived from PPG + PPA, not a raw field."""
        proj = scorer.project_stats(elite_skater, games=4, use_per_game=True)
        # elite_skater: ppg=8, ppa=12, GP=40 → PPP/G = 20/40 = 0.5 * 4 = 2.0
        assert proj["PPP"] == pytest.approx(2.0)

    # --- compare_categories ---

    def test_compare_categories_higher_is_better(
        self, skater_scorer: CategoryScorer
    ) -> None:
        """Team with higher counting stats wins the category."""
        team1 = {"G": 10, "A": 15, "PTS": 25, "SOG": 100, "HIT": 50}
        team2 = {"G": 8, "A": 20, "PTS": 28, "SOG": 90, "HIT": 60}
        result = skater_scorer.compare_categories(team1, team2)
        assert result["G"] == "team1"
        assert result["A"] == "team2"
        assert result["PTS"] == "team2"
        assert result["HIT"] == "team2"

    def test_compare_categories_gaa_lower_is_better(self) -> None:
        """GAA: lower value should win."""
        scorer = CategoryScorer(categories=["GAA"])
        team1 = {"GAA": 2.50}
        team2 = {"GAA": 3.00}
        result = scorer.compare_categories(team1, team2)
        assert result["GAA"] == "team1"

    def test_compare_categories_tie(self, skater_scorer: CategoryScorer) -> None:
        """Equal values should result in a tie."""
        team1 = {"G": 10, "A": 10, "PTS": 20, "SOG": 80, "HIT": 50}
        team2 = {"G": 10, "A": 10, "PTS": 20, "SOG": 80, "HIT": 50}
        result = skater_scorer.compare_categories(team1, team2)
        assert all(v == "tie" for v in result.values())

    # --- calculate_category_wins ---

    def test_calculate_category_wins_counts(
        self, skater_scorer: CategoryScorer
    ) -> None:
        """Should return correct win/loss/tie counts."""
        team1 = {"G": 10, "A": 15, "PTS": 25, "SOG": 100, "HIT": 50}
        team2 = {"G": 8, "A": 20, "PTS": 28, "SOG": 90, "HIT": 50}
        t1_wins, t2_wins, ties = skater_scorer.calculate_category_wins(team1, team2)
        # team1 wins: G, SOG (2)
        # team2 wins: A, PTS (2)
        # ties: HIT (1)
        assert t1_wins == 2
        assert t2_wins == 2
        assert ties == 1

    # --- calculate_per_game_categories ---

    def test_per_game_categories_divides_by_gp(
        self, scorer: CategoryScorer, elite_skater: PlayerStats
    ) -> None:
        """Per-game stats should divide counting stats by GP."""
        per_game = scorer.calculate_per_game_categories([elite_skater])
        player_pg = per_game[elite_skater.player_id]
        assert player_pg["G"] == pytest.approx(25 / 40)
        assert player_pg["A"] == pytest.approx(40 / 40)

    def test_per_game_categories_rate_stats_unchanged(
        self, scorer: CategoryScorer, starter_goalie: PlayerStats
    ) -> None:
        """Rate stats should pass through unchanged in per-game mode."""
        per_game = scorer.calculate_per_game_categories([starter_goalie])
        goalie_pg = per_game[starter_goalie.player_id]
        assert goalie_pg["GAA"] == pytest.approx(2.10)
        assert goalie_pg["SV%"] == pytest.approx(0.930)

    def test_per_game_skips_zero_gp_players(self, scorer: CategoryScorer) -> None:
        """Players with 0 GP should be excluded from per-game calculations."""
        player = PlayerStats(
            player_id=99, player_name="Ghost", team="NYR",
            position="C", games_played=0,
        )
        per_game = scorer.calculate_per_game_categories([player])
        assert 99 not in per_game
