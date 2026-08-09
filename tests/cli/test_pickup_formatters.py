"""Tests for pickup output formatting (H.9 goalie split, H.10 tier display)."""

import io

import pytest
from rich.console import Console

from fantasy_hockey.cli.formatters.pickups import (
    TIER_ELITE,
    TIER_MARGINAL,
    TIER_STRONG,
    TIER_WATCH,
    assign_tiers,
    render_recommendations_table,
    split_by_position,
)
from fantasy_hockey.core.analyzers.waiver_models import (
    EnhancedWaiverRecommendation,
)
from fantasy_hockey.core.models import PlayerStats


def _rec(
    pid: int,
    name: str,
    position: str = "C",
    score: float = 0.0,
    is_inactive: bool = False,
) -> EnhancedWaiverRecommendation:
    player = PlayerStats(
        player_id=pid, player_name=name, team="TOR", position=position,
        games_played=40, goals=10, assists=10, points=20,
    )
    return EnhancedWaiverRecommendation(
        player=player,
        base_value=0.0,
        schedule_score=3.0,
        recent_form_score=0.0,
        category_alignment_score=0.0,
        opponent_target_score=0.0,
        total_score=score,
        games_this_week=3,
        is_hot_streak=False,
        is_cold_streak=False,
        trend_direction="stable",
        trend_acceleration=0.0,
        consistency_score=0.5,
        category_impacts={},
        best_drop_candidate=None,
        drop_candidate_value=0.0,
        net_value_gain=0.0,
        primary_reason="test",
        detailed_reasoning=[],
        is_inactive=is_inactive,
    )


class TestSplitByPosition:
    def test_goalies_and_skaters_separate(self):
        recs = [
            _rec(1, "Skater One", "C", 2.0),
            _rec(2, "Goalie One", "G", 1.5),
            _rec(3, "Skater Two", "D", 1.0),
            _rec(4, "Goalie Two", "G", 0.5),
        ]

        skaters, goalies = split_by_position(recs)

        assert [r.player.player_name for r in skaters] == ["Skater One", "Skater Two"]
        assert [r.player.player_name for r in goalies] == ["Goalie One", "Goalie Two"]

    def test_multi_position_skater_stays_in_skater_section(self):
        recs = [_rec(1, "Flex Guy", "C,LW", 1.0)]

        skaters, goalies = split_by_position(recs)

        assert len(skaters) == 1
        assert len(goalies) == 0


class TestTiers:
    def test_tiers_by_sigma_band(self):
        # mean 0, std ≈ 1.275 → z ≈ [1.18, 0.39, 0.0, −1.57]
        recs = [
            _rec(1, "A", score=1.5),
            _rec(2, "B", score=0.5),
            _rec(3, "C", score=0.0),
            _rec(4, "D", score=-2.0),
        ]

        tiers = assign_tiers(recs)

        assert tiers[1] == TIER_ELITE
        assert tiers[2] == TIER_STRONG
        assert tiers[3] == TIER_MARGINAL
        assert tiers[4] == TIER_WATCH

    def test_inactive_always_watch_list(self):
        recs = [
            _rec(1, "Elite But Out", score=5.0, is_inactive=True),
            _rec(2, "B", score=0.5),
            _rec(3, "C", score=-0.5),
        ]

        tiers = assign_tiers(recs)

        assert tiers[1] == TIER_WATCH


class TestRenderSections:
    def _render(self, recs) -> str:
        buffer = io.StringIO()
        console = Console(file=buffer, width=140)
        render_recommendations_table(console, recs)
        return buffer.getvalue()

    def test_goalie_section_rendered_separately(self):
        recs = [
            _rec(1, "Skater One", "C", 2.0),
            _rec(2, "Goalie One", "G", 3.0),  # higher score than skater
        ]

        output = self._render(recs)

        assert "Skater" in output
        assert "Goalie" in output
        # Goalie section comes after skaters despite higher score — never interleaved
        assert output.index("Skater One") < output.index("Goalie One")

    def test_no_goalie_section_without_goalies(self):
        recs = [_rec(1, "Skater One", "C", 2.0)]

        output = self._render(recs)

        assert "Goalie Pickups" not in output

    def test_headline_shows_tier_not_raw_score(self):
        """H.10: the table headline is rank + tier; the ordinal score number
        lives only in the detail panel."""
        recs = [
            _rec(1, "A", score=1.5),
            _rec(2, "B", score=0.5),
            _rec(3, "C", score=-0.5),
        ]

        output = self._render(recs)

        assert "Tier" in output
        assert "1.50" not in output  # raw score not in headline table
