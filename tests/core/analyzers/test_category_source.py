"""Tests for league-category source of truth (ADR-0002).

Covers:
- ZScoreCalculator restricted to configured categories (including PPG/PPA/FW)
- FW mapping to faceoff_wins (was silently dropped)
- Analyzer scoring exactly the context's categories
- Fail-loud marginal lookup for unknown categories
- Unified MIN_GAMES_PLAYED constant
"""

import pytest

from fantasy_hockey.config.constants import MIN_GAMES_PLAYED
from fantasy_hockey.core.analyzers.enhanced_waiver_analyzer import (
    EnhancedWaiverAnalyzer,
)
from fantasy_hockey.core.analyzers.waiver_models import MatchupContext
from fantasy_hockey.core.models import PlayerStats
from fantasy_hockey.core.scorers.z_score import ZScoreCalculator
from fantasy_hockey.utils.exceptions import AnalysisError


def _skater(
    player_id: int,
    name: str,
    goals: int = 10,
    ppg: int = 3,
    faceoff_wins: int = 100,
    games_played: int = 40,
) -> PlayerStats:
    return PlayerStats(
        player_id=player_id,
        player_name=name,
        team="TOR",
        position="C",
        games_played=games_played,
        goals=goals,
        assists=goals + 5,
        points=2 * goals + 5,
        ppg=ppg,
        ppa=ppg,
        shots=goals * 8,
        hits=30,
        blocks=15,
        faceoff_wins=faceoff_wins,
    )


@pytest.fixture
def fa_pool() -> list[PlayerStats]:
    return [
        _skater(100, "FA One", goals=15, ppg=5, faceoff_wins=300),
        _skater(101, "FA Two", goals=8, ppg=2, faceoff_wins=150),
        _skater(102, "FA Three", goals=4, ppg=0, faceoff_wins=50),
    ]


@pytest.fixture
def context_four_cats() -> MatchupContext:
    roster_player = _skater(50, "Roster Guy", goals=5, ppg=1, faceoff_wins=80)
    return MatchupContext(
        current_week=1,
        your_roster=[roster_player],
        opponent_roster=[],
        category_standings={"G": -0.08, "A": 0.05, "PPG": -0.20, "FW": -0.03},
        winning_categories=["A"],
        losing_categories=["G", "PPG"],
        close_categories=["FW"],
        opponent_weaknesses=[],
    )


class TestZScoreCategoryRestriction:
    def test_custom_categories_restrict_output_keys(self, fa_pool):
        calc = ZScoreCalculator(categories=["G", "PPG", "FW"])
        z_scores = calc.calculate_z_scores_per_game(fa_pool, by_position=True)

        for player_z in z_scores.values():
            assert set(player_z.keys()) == {"G", "PPG", "FW"}

    def test_fw_maps_to_faceoff_wins_and_scores_nonzero(self, fa_pool):
        calc = ZScoreCalculator(categories=["FW"])
        z_scores = calc.calculate_z_scores_per_game(fa_pool, by_position=True)

        # Players have different FW rates, so z-scores must differ from zero
        fw_values = [z["FW"] for z in z_scores.values()]
        assert any(abs(v) > 0.1 for v in fw_values)

    def test_ppg_ppa_map_to_stat_fields(self, fa_pool):
        calc = ZScoreCalculator(categories=["PPG", "PPA"])
        z_scores = calc.calculate_z_scores_per_game(fa_pool, by_position=True)

        ppg_values = [z["PPG"] for z in z_scores.values()]
        assert any(abs(v) > 0.1 for v in ppg_values)


class TestAnalyzerCategorySource:
    def test_scores_exactly_context_categories(self, fa_pool, context_four_cats):
        analyzer = EnhancedWaiverAnalyzer()
        recs = analyzer.analyze_with_matchup_context(
            available_players=fa_pool,
            matchup_context=context_four_cats,
            player_schedules={100: 3, 101: 3, 102: 3, 50: 3},
            league_players=context_four_cats.your_roster,
        )

        assert recs, "Expected recommendations from valid FA pool"
        for rec in recs:
            assert set(rec.category_impacts.keys()) == {"G", "A", "PPG", "FW"}

    def test_wev_raises_on_missing_marginal_value(self, context_four_cats):
        analyzer = EnhancedWaiverAnalyzer()
        player = _skater(200, "Mystery Cat")

        with pytest.raises(AnalysisError):
            analyzer._calculate_weekly_expected_value(
                player,
                {"G": 1.0, "SHP": 0.5},  # SHP has no marginal value
                games=3,
                category_marginal_values={"G": 3.0},
                matchup_context=context_four_cats,
            )


class TestMinGamesUnified:
    def test_constant_value(self):
        assert MIN_GAMES_PLAYED == 10

    def test_analyzer_filters_below_unified_threshold(self, context_four_cats):
        analyzer = EnhancedWaiverAnalyzer()
        thin_sample = [
            _skater(300, "Nine Games", games_played=9),
            _skater(301, "Ten Games A", games_played=10),
            _skater(302, "Ten Games B", games_played=10),
        ]

        recs = analyzer.analyze_with_matchup_context(
            available_players=thin_sample,
            matchup_context=context_four_cats,
            player_schedules={300: 3, 301: 3, 302: 3, 50: 3},
            league_players=context_four_cats.your_roster,
        )

        names = {rec.player.player_name for rec in recs}
        assert "Nine Games" not in names
        assert "Ten Games A" in names
