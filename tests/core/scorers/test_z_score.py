"""Tests for ZScoreCalculator — z-score computation, ranking, and comparison."""

import pytest
from fantasy_hockey.core.models import PlayerStats
from fantasy_hockey.core.scorers.z_score import ZScoreCalculator


class TestZScoreCalculator:
    """Test suite for ZScoreCalculator."""

    @pytest.fixture
    def calc(self) -> ZScoreCalculator:
        return ZScoreCalculator()

    @pytest.fixture
    def skater_pool(
        self, elite_skater: PlayerStats, average_skater: PlayerStats, depth_skater: PlayerStats
    ) -> list[PlayerStats]:
        """Pool of 3 skaters for z-score normalization."""
        return [elite_skater, average_skater, depth_skater]

    @pytest.fixture
    def goalie_pool(
        self, starter_goalie: PlayerStats, backup_goalie: PlayerStats
    ) -> list[PlayerStats]:
        """Pool of 2 goalies for z-score normalization."""
        return [starter_goalie, backup_goalie]

    # --- calculate_z_scores ---

    def test_z_scores_elite_player_positive(
        self, calc: ZScoreCalculator, skater_pool: list[PlayerStats]
    ) -> None:
        """Elite player should have positive z-scores for most categories."""
        z_scores = calc.calculate_z_scores(skater_pool, by_position=True)
        elite_z = z_scores[1]  # player_id=1
        assert elite_z["G"] > 0, "Elite player should have positive goals z-score"
        assert elite_z["A"] > 0, "Elite player should have positive assists z-score"
        assert elite_z["PTS"] > 0, "Elite player should have positive points z-score"

    def test_z_scores_depth_player_negative_for_scoring(
        self, calc: ZScoreCalculator, skater_pool: list[PlayerStats]
    ) -> None:
        """Depth player should have negative scoring z-scores but positive physical."""
        z_scores = calc.calculate_z_scores(skater_pool, by_position=True)
        depth_z = z_scores[3]  # player_id=3
        assert depth_z["G"] < 0, "Depth player should have negative goals z-score"
        assert depth_z["HIT"] > 0, "Depth player should have positive hits z-score"
        assert depth_z["BLK"] > 0, "Depth player should have positive blocks z-score"

    def test_z_scores_empty_players_returns_empty(
        self, calc: ZScoreCalculator
    ) -> None:
        """Empty player list should return empty dict."""
        assert calc.calculate_z_scores([]) == {}

    def test_z_scores_by_position_separates_skaters_goalies(
        self, calc: ZScoreCalculator, elite_skater: PlayerStats, starter_goalie: PlayerStats
    ) -> None:
        """Skaters and goalies should be scored in separate pools."""
        z_scores = calc.calculate_z_scores(
            [elite_skater, starter_goalie], by_position=True
        )
        # Both should have z-scores, but in different category sets
        skater_z = z_scores[elite_skater.player_id]
        goalie_z = z_scores[starter_goalie.player_id]
        # Skater should NOT have goalie categories (W, GAA, etc.)
        assert "W" not in skater_z or skater_z.get("W", 0) == 0.0
        # Goalie should NOT have skater categories
        assert "G" not in goalie_z or goalie_z.get("G", 0) == 0.0

    def test_z_scores_gaa_inverted(
        self, calc: ZScoreCalculator, goalie_pool: list[PlayerStats]
    ) -> None:
        """GAA is inverted: lower GAA should produce HIGHER z-score."""
        z_scores = calc.calculate_z_scores(goalie_pool, by_position=True)
        starter_z = z_scores[10]  # GAA=2.10
        backup_z = z_scores[11]   # GAA=3.20
        assert starter_z["GAA"] > backup_z["GAA"], "Lower GAA should have higher z-score"

    # --- calculate_z_scores_per_game ---

    def test_per_game_z_scores_fair_for_ir_players(
        self, calc: ZScoreCalculator, elite_skater: PlayerStats,
        average_skater: PlayerStats, depth_skater: PlayerStats,
    ) -> None:
        """Per-game z-scores should normalize by GP, making IR players comparable."""
        # Create an "IR player" with half the games but same per-game rate as elite
        ir_player = PlayerStats(
            player_id=50,
            player_name="IR Star",
            team="NJD",
            position="C",
            games_played=10,
            goals=6,       # 0.6 GPG (close to elite's 25/40=0.625)
            assists=10,    # 1.0 APG (same as elite's 40/40=1.0)
            points=16,
            shots=40,
            hits=5,
            blocks=3,
        )
        # Use a larger pool so z-scores are more stable
        pool = [elite_skater, average_skater, depth_skater, ir_player]
        z_scores = calc.calculate_z_scores_per_game(pool, by_position=True)
        elite_z = z_scores[1]
        ir_z = z_scores[50]
        # With similar per-game rates, IR player's goals z-score should be
        # close to elite's (within 0.5 std dev)
        assert abs(elite_z.get("G", 0) - ir_z.get("G", 0)) < 0.5

    def test_per_game_z_scores_skips_zero_gp(
        self, calc: ZScoreCalculator
    ) -> None:
        """Players with 0 GP should be excluded from per-game z-scores."""
        player_with_games = PlayerStats(
            player_id=1, player_name="Active", team="TOR",
            position="C", games_played=20, goals=10,
        )
        player_no_games = PlayerStats(
            player_id=2, player_name="Ghost", team="TOR",
            position="C", games_played=0,
        )
        z_scores = calc.calculate_z_scores_per_game([player_with_games, player_no_games])
        assert 2 not in z_scores

    # --- calculate_composite_score ---

    def test_composite_score_equal_weights(self, calc: ZScoreCalculator) -> None:
        """Composite with no weights should be simple average."""
        z = {"G": 2.0, "A": 1.0, "PTS": 0.0}
        assert calc.calculate_composite_score(z) == pytest.approx(1.0)

    def test_composite_score_with_weights(self, calc: ZScoreCalculator) -> None:
        """Weighted composite should respect category weights."""
        z = {"G": 2.0, "A": 0.0}
        weights = {"G": 3.0, "A": 1.0}
        # (2.0*3 + 0.0*1) / (3+1) = 6/4 = 1.5
        assert calc.calculate_composite_score(z, weights) == pytest.approx(1.5)

    def test_composite_score_empty_returns_zero(self, calc: ZScoreCalculator) -> None:
        assert calc.calculate_composite_score({}) == 0.0

    # --- rank_players ---

    def test_rank_players_descending_order(
        self, calc: ZScoreCalculator, skater_pool: list[PlayerStats]
    ) -> None:
        """Rankings should be sorted descending by composite score."""
        z_scores = calc.calculate_z_scores(skater_pool, by_position=True)
        rankings = calc.rank_players(z_scores)
        scores = [score for _, score in rankings]
        assert scores == sorted(scores, reverse=True)

    def test_rank_players_elite_first(
        self, calc: ZScoreCalculator, skater_pool: list[PlayerStats]
    ) -> None:
        """Elite player should rank first overall."""
        z_scores = calc.calculate_z_scores(skater_pool, by_position=True)
        rankings = calc.rank_players(z_scores)
        assert rankings[0][0] == 1  # elite_skater player_id

    # --- identify_category_needs ---

    def test_identify_category_needs_sorted_by_deficit(
        self, calc: ZScoreCalculator
    ) -> None:
        """Category needs should be sorted by largest deficit first."""
        team_z = {"G": -1.5, "A": 0.5, "HIT": -0.5}
        needs = calc.identify_category_needs(team_z)
        categories = [cat for cat, _ in needs]
        assert categories[0] == "G"  # Largest deficit (-1.5 from 0)
