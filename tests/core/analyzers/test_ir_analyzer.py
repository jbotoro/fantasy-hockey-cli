"""Tests for IRSlotAnalyzer — quality floors, keep scores, and Bug #7 regression."""

import pytest
from fantasy_hockey.core.models import PlayerStats
from fantasy_hockey.core.analyzers.ir_analyzer import (
    IRSlotAnalyzer,
    ELITE_PPG_THRESHOLD,
    ELITE_GPG_THRESHOLD,
    QUALITY_FLOOR_IR_MINIMAL,
)


class TestIRSlotAnalyzer:
    """Test suite for IRSlotAnalyzer."""

    @pytest.fixture
    def analyzer(self) -> IRSlotAnalyzer:
        return IRSlotAnalyzer()

    @pytest.fixture
    def league_players(
        self, elite_skater: PlayerStats, average_skater: PlayerStats,
        depth_skater: PlayerStats, starter_goalie: PlayerStats,
    ) -> list[PlayerStats]:
        """League context for z-score normalization."""
        return [elite_skater, average_skater, depth_skater, starter_goalie]

    # --- Bug #7: Depth players should NOT get elite quality floor ---

    def test_depth_ir_player_not_rated_elite(
        self, analyzer: IRSlotAnalyzer, depth_ir_player: PlayerStats,
        league_players: list[PlayerStats],
    ) -> None:
        """Bug #7 regression: McNabb-like depth D should NOT be rated 'Elite'."""
        analysis = analyzer.analyze_ir_slots(
            roster=[depth_ir_player],
            league_players=league_players,
            free_agents=[],
        )

        ir_player_analysis = analysis.ir_players[0]
        # Quality score should be BELOW elite threshold (35)
        assert ir_player_analysis.quality_score < 35, (
            f"Depth player got quality_score={ir_player_analysis.quality_score}, "
            f"should not be rated Elite (< 35)"
        )

    def test_elite_ir_player_gets_quality_floor(
        self, analyzer: IRSlotAnalyzer, elite_ir_player: PlayerStats,
        league_players: list[PlayerStats],
    ) -> None:
        """Elite IR player (Hughes-like) should still get quality floor protection."""
        # Verify the player actually qualifies as elite
        ppg = elite_ir_player.points / elite_ir_player.games_played
        assert ppg >= ELITE_PPG_THRESHOLD, (
            f"Test fixture broken: elite_ir_player PPG={ppg} < threshold={ELITE_PPG_THRESHOLD}"
        )

        analysis = analyzer.analyze_ir_slots(
            roster=[elite_ir_player],
            league_players=league_players,
            free_agents=[],
        )

        ir_player_analysis = analysis.ir_players[0]
        # Elite player should get quality floor boost
        assert ir_player_analysis.quality_score >= QUALITY_FLOOR_IR_MINIMAL

    def test_quality_floor_production_gate_thresholds(
        self, analyzer: IRSlotAnalyzer
    ) -> None:
        """Verify the production thresholds are sensible."""
        # Elite forward: 0.9 PPG = top-line forward territory
        assert ELITE_PPG_THRESHOLD == 0.9
        # Elite scorer: 0.4 GPG = ~33 goals in 82 games
        assert ELITE_GPG_THRESHOLD == 0.4

    # --- Keep score components ---

    def test_timeline_score_dtd_highest(self, analyzer: IRSlotAnalyzer) -> None:
        """DTD players should get maximum timeline score (returning soon)."""
        score = analyzer._calculate_timeline_score(days_until_return=3)
        assert score == 30.0

    def test_timeline_score_longterm_zero(self, analyzer: IRSlotAnalyzer) -> None:
        """Long-term injuries (>35 days) should get zero timeline score."""
        score = analyzer._calculate_timeline_score(days_until_return=60)
        assert score == 0.0

    @pytest.mark.parametrize("days,expected_min", [
        (3, 25),
        (10, 20),
        (21, 10),
    ])
    def test_timeline_score_decreases_with_days(
        self, analyzer: IRSlotAnalyzer, days: int, expected_min: float
    ) -> None:
        """Timeline score should decrease as days until return increases."""
        score = analyzer._calculate_timeline_score(days)
        assert score >= expected_min

    # --- Recommendation mapping ---

    @pytest.mark.parametrize("score,expected", [
        (90, "HOLD"),
        (70, "PROBABLY HOLD"),
        (50, "EVALUATE"),
        (30, "CONSIDER DROP"),
        (10, "DROP"),
    ])
    def test_recommendation_from_keep_score(
        self, analyzer: IRSlotAnalyzer, score: int, expected: str
    ) -> None:
        """Keep score should map to correct recommendation string."""
        assert analyzer._get_recommendation(score) == expected

    # --- Full analysis ---

    def test_analyze_ir_slots_basic_structure(
        self, analyzer: IRSlotAnalyzer, elite_ir_player: PlayerStats,
        league_players: list[PlayerStats],
    ) -> None:
        """Full IR analysis should return correct structure."""
        analysis = analyzer.analyze_ir_slots(
            roster=[elite_ir_player],
            league_players=league_players,
        )

        assert analysis.total_ir_slots == 2
        assert analysis.used_ir_slots == 1
        assert analysis.available_ir_slots == 1
        assert len(analysis.ir_players) == 1

        ir_p = analysis.ir_players[0]
        assert ir_p.player.player_id == elite_ir_player.player_id
        assert 0 <= ir_p.keep_score <= 100
        assert ir_p.recommendation in [
            "HOLD", "PROBABLY HOLD", "EVALUATE", "CONSIDER DROP", "DROP"
        ]
        assert len(ir_p.reasoning) > 0

    def test_healthy_player_in_ir_slot_zero_days(
        self, analyzer: IRSlotAnalyzer, league_players: list[PlayerStats],
    ) -> None:
        """Player with status=NA in IR slot should have 0 days to return."""
        healthy_in_ir = PlayerStats(
            player_id=30, player_name="Healthy IR", team="TOR",
            position="C", games_played=25, goals=10, assists=15,
            points=25, status="NA", selected_position="IR",
        )
        analysis = analyzer.analyze_ir_slots(
            roster=[healthy_in_ir],
            league_players=league_players,
        )

        assert analysis.ir_players[0].days_until_return == 0
