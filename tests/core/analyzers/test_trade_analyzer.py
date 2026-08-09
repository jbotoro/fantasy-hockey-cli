"""Tests for TradeAnalyzer playoff schedule weighting."""

import pytest
from datetime import date, timedelta

from fantasy_hockey.core.models import PlayerStats
from fantasy_hockey.core.analyzers.trade_analyzer import TradeAnalyzer
from fantasy_hockey.core.analyzers.multi_week_planner import (
    MultiWeekSchedule,
    WeekSchedule,
)


@pytest.fixture
def analyzer() -> TradeAnalyzer:
    return TradeAnalyzer()


def _make_player(
    player_id: int, name: str, team: str, goals: int = 10, assists: int = 15,
    points: int = 25, shots: int = 80, hits: int = 30, blocks: int = 20,
    games: int = 40, ppg: int = 2, ppa: int = 3,
) -> PlayerStats:
    return PlayerStats(
        player_id=player_id,
        player_name=name,
        position="C",
        team=team,
        games_played=games,
        goals=goals,
        assists=assists,
        points=points,
        plus_minus=5,
        pim=10,
        ppg=ppg,
        ppa=ppa,
        shots=shots,
        hits=hits,
        blocks=blocks,
        faceoff_wins=100,
    )


def _make_schedule(team_games_by_week: dict[str, list[int]]) -> MultiWeekSchedule:
    """Build a MultiWeekSchedule from {team: [games_wk1, games_wk2, ...]}."""
    num_weeks = max(len(v) for v in team_games_by_week.values())
    weeks = []
    total_by_team: dict[str, int] = {}

    for i in range(num_weeks):
        team_games = {}
        for team, game_list in team_games_by_week.items():
            g = game_list[i] if i < len(game_list) else 0
            team_games[team] = g
            total_by_team[team] = total_by_team.get(team, 0) + g

        weeks.append(WeekSchedule(
            week_number=i + 1,
            start_date=date(2026, 3, 2) + timedelta(weeks=i),
            end_date=date(2026, 3, 8) + timedelta(weeks=i),
            team_games=team_games,
            team_back_to_backs={},
            total_games=sum(team_games.values()),
            avg_games_per_team=sum(team_games.values()) / max(len(team_games), 1),
            heavy_weeks=[t for t, g in team_games.items() if g >= 4],
            light_weeks=[t for t, g in team_games.items() if g <= 2],
            strength_score=0.5,
        ))

    avg_by_team = {t: g / num_weeks for t, g in total_by_team.items()}

    return MultiWeekSchedule(
        weeks=weeks,
        total_weeks=num_weeks,
        total_games_by_team=total_by_team,
        avg_games_by_team=avg_by_team,
        back_to_backs_by_team={},
        best_schedules=sorted(total_by_team.items(), key=lambda x: -x[1])[:3],
        worst_schedules=sorted(total_by_team.items(), key=lambda x: x[1])[:3],
    )


class TestScheduleWeightedContribution:
    """Tests for _calculate_schedule_weighted_contribution."""

    def test_more_games_means_higher_contribution(self, analyzer: TradeAnalyzer):
        """Player on team with more games contributes more."""
        heavy = _make_player(1, "Heavy", "TOR")
        light = _make_player(2, "Light", "MTL")

        # Use explicit z-scores to isolate schedule effect
        z_scores = {1: {"G": 1.0}, 2: {"G": 1.0}}

        schedule = _make_schedule({"TOR": [4, 4, 4], "MTL": [2, 2, 2]})

        heavy_contrib = analyzer._calculate_schedule_weighted_contribution(
            [heavy], "G", z_scores, schedule
        )
        light_contrib = analyzer._calculate_schedule_weighted_contribution(
            [light], "G", z_scores, schedule
        )

        assert heavy_contrib > light_contrib
        assert heavy_contrib == pytest.approx(light_contrib * 2, rel=1e-6)

    def test_later_weeks_weighted_higher(self, analyzer: TradeAnalyzer):
        """Same games but in later weeks should be worth more."""
        player = _make_player(1, "Test", "TOR")
        z_scores = {1: {"G": 1.0}}

        # 3 games in week 1 only
        early_schedule = _make_schedule({"TOR": [3, 0, 0]})
        # 3 games in week 3 only
        late_schedule = _make_schedule({"TOR": [0, 0, 3]})

        early_val = analyzer._calculate_schedule_weighted_contribution(
            [player], "G", z_scores, early_schedule
        )
        late_val = analyzer._calculate_schedule_weighted_contribution(
            [player], "G", z_scores, late_schedule
        )

        # Week 3 weight = 1.15^2 = 1.3225, so late > early
        assert late_val > early_val
        expected_ratio = analyzer.WEEK_IMPORTANCE_DECAY ** 2
        assert late_val == pytest.approx(early_val * expected_ratio, rel=1e-6)

    def test_zero_games_week_contributes_nothing(self, analyzer: TradeAnalyzer):
        """Player with 0 games in a week should contribute 0 for that week."""
        player = _make_player(1, "Test", "TOR")
        z_scores = {1: {"G": 1.5}}

        schedule = _make_schedule({"TOR": [0]})

        contrib = analyzer._calculate_schedule_weighted_contribution(
            [player], "G", z_scores, schedule
        )

        assert contrib == 0.0

    def test_team_not_in_schedule_contributes_nothing(self, analyzer: TradeAnalyzer):
        """Player whose team isn't in schedule data contributes 0."""
        player = _make_player(1, "Test", "TOR")
        z_scores = {1: {"G": 1.0}}

        schedule = _make_schedule({"MTL": [3, 3]})

        contrib = analyzer._calculate_schedule_weighted_contribution(
            [player], "G", z_scores, schedule
        )

        assert contrib == 0.0


class TestScheduleAdjustedValue:
    """Tests for schedule-adjusted trade evaluation."""

    def test_favors_heavy_schedule_player(self, analyzer: TradeAnalyzer):
        """Trading for a player with better playoff schedule should be positive."""
        give = _make_player(1, "Give", "MTL")
        receive = _make_player(2, "Receive", "TOR")

        # Equal z-scores, only schedule differs
        z_scores = {
            1: {"G": 1.0, "A": 0.8, "PTS": 0.9},
            2: {"G": 1.0, "A": 0.8, "PTS": 0.9},
        }

        # TOR has way more games than MTL
        schedule = _make_schedule({"TOR": [4, 4, 4], "MTL": [2, 2, 2]})

        value = analyzer._calculate_schedule_adjusted_value(
            players_out=[give],
            players_in=[receive],
            z_scores=z_scores,
            categories=["G", "A", "PTS"],
            schedule=schedule,
        )

        # Equal players but TOR has 2x the games, so receiving TOR is better
        assert value > 0

    def test_no_schedule_data_no_adjusted_value(self, analyzer: TradeAnalyzer):
        """Without schedule_data, schedule_adjusted_value should be None."""
        give = _make_player(1, "Give", "MTL")
        receive = _make_player(2, "Receive", "TOR")
        roster = [give, _make_player(3, "Filler", "BOS")]

        result = analyzer.evaluate_trade(
            players_out=[give],
            players_in=[receive],
            your_roster=roster,
            schedule_data=None,
        )

        assert result.schedule_adjusted_value is None

    def test_evaluate_trade_includes_schedule_value(self, analyzer: TradeAnalyzer):
        """evaluate_trade populates schedule_adjusted_value when schedule provided."""
        give = _make_player(1, "Give", "MTL")
        receive = _make_player(2, "Receive", "TOR")
        roster = [give, _make_player(3, "Filler", "BOS")]

        schedule = _make_schedule({
            "TOR": [4, 4, 4],
            "MTL": [2, 2, 2],
            "BOS": [3, 3, 3],
        })

        result = analyzer.evaluate_trade(
            players_out=[give],
            players_in=[receive],
            your_roster=roster,
            schedule_data=schedule,
        )

        assert result.schedule_adjusted_value is not None
        # Should mention schedule in reasoning
        schedule_reasons = [
            r for r in result.reasoning if "Schedule-adjusted" in r
        ]
        assert len(schedule_reasons) == 1
