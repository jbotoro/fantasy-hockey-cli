"""Multi-week planning analyzer for playoff and schedule optimization.

This module provides tools for planning across multiple weeks:
- Schedule calendar views
- Back-to-back and heavy week identification
- Schedule strength scoring
- Playoff-favorable schedule analysis
"""

from dataclasses import dataclass
from datetime import date, timedelta
from typing import Dict, List, Optional, Tuple
from collections import defaultdict

from fantasy_hockey.core.models import PlayerStats
from fantasy_hockey.services.schedule_service import ScheduleService
from fantasy_hockey.utils.logger import get_logger

logger = get_logger(__name__)


@dataclass
class WeekSchedule:
    """Schedule information for a single week."""

    week_number: int
    start_date: date
    end_date: date

    # Team-level schedule
    team_games: Dict[str, int]  # {team_abbrev: game_count}
    team_back_to_backs: Dict[str, int]  # {team_abbrev: b2b_count}

    # Summary metrics
    total_games: int
    avg_games_per_team: float
    heavy_weeks: List[str]  # Teams with 4+ games
    light_weeks: List[str]  # Teams with 0-2 games

    # Strength rating
    strength_score: float  # 0-1, higher = more games available


@dataclass
class MultiWeekSchedule:
    """Schedule information spanning multiple weeks."""

    weeks: List[WeekSchedule]
    total_weeks: int

    # Aggregated metrics
    total_games_by_team: Dict[str, int]
    avg_games_by_team: Dict[str, float]
    back_to_backs_by_team: Dict[str, int]

    # Best/worst schedules
    best_schedules: List[Tuple[str, int]]  # Top teams by total games
    worst_schedules: List[Tuple[str, int]]  # Bottom teams by total games


@dataclass
class PlayerScheduleAnalysis:
    """Schedule analysis for a specific player."""

    player: PlayerStats
    team_abbrev: str

    # Week-by-week games
    games_by_week: List[int]
    total_games: int
    avg_games_per_week: float

    # Schedule quality
    schedule_strength: float  # 0-1, higher = more favorable
    schedule_rating: str  # "Excellent", "Good", "Average", "Poor"

    # Flags
    has_heavy_weeks: bool  # Has any 4+ game weeks
    has_light_weeks: bool  # Has any 0-2 game weeks
    back_to_back_count: int

    # Comparison to league average
    games_vs_average: float  # Difference from league average


@dataclass
class RosterPlanningRecommendation:
    """Recommendation for multi-week roster planning."""

    player: PlayerStats
    schedule_analysis: PlayerScheduleAnalysis

    # Value metrics
    base_value: float  # Player's base z-score value
    schedule_adjusted_value: float  # Value × schedule strength

    # Recommendation
    recommendation: str  # "PRIORITY", "FAVORABLE", "HOLD", "STREAM", "AVOID"
    reasoning: List[str]


class MultiWeekPlanner:
    """Analyzer for multi-week schedule planning."""

    # Schedule strength thresholds
    HEAVY_WEEK_THRESHOLD = 4  # 4+ games = heavy
    LIGHT_WEEK_THRESHOLD = 2  # 0-2 games = light

    # Schedule rating thresholds (games above average)
    EXCELLENT_THRESHOLD = 2.0  # 2+ games above average
    GOOD_THRESHOLD = 1.0  # 1+ games above average
    POOR_THRESHOLD = -1.0  # 1+ games below average

    def __init__(self):
        """Initialize multi-week planner."""
        self.schedule_service = ScheduleService()

    def get_multi_week_schedule(
        self,
        weeks: int = 4,
        start_date: Optional[date] = None
    ) -> MultiWeekSchedule:
        """
        Get schedule information for multiple weeks.

        Args:
            weeks: Number of weeks to analyze
            start_date: Start date (defaults to today)

        Returns:
            MultiWeekSchedule with detailed information
        """
        if start_date is None:
            start_date = date.today()

        logger.info(f"Fetching {weeks}-week schedule starting {start_date}")

        week_schedules = []
        total_games_by_team = defaultdict(int)
        back_to_backs_by_team = defaultdict(int)

        # Fetch schedule for each week
        for week_num in range(weeks):
            week_start = start_date + timedelta(days=week_num * 7)
            week_end = week_start + timedelta(days=6)

            # Get games for this week (all 32 NHL teams)
            team_games = self.schedule_service.get_all_teams_games(
                start_date=week_start,
                end_date=week_end
            )

            # Estimate back-to-backs (simplified - could be enhanced with actual game dates)
            team_back_to_backs = {}
            for team, games in team_games.items():
                # Rough estimate: ~30% of teams with 4+ games have 1 B2B
                if games >= 4:
                    team_back_to_backs[team] = 1
                else:
                    team_back_to_backs[team] = 0

            # Calculate metrics
            total_games = sum(team_games.values())
            avg_games = total_games / len(team_games) if team_games else 0

            heavy_weeks = [
                team for team, games in team_games.items()
                if games >= self.HEAVY_WEEK_THRESHOLD
            ]

            light_weeks = [
                team for team, games in team_games.items()
                if games <= self.LIGHT_WEEK_THRESHOLD
            ]

            # Calculate strength score (based on game availability)
            # Normalized to 0-1 scale (3 games/week = 0.5, 4+ = 1.0)
            if avg_games > 0:
                strength_score = min(avg_games / 4.0, 1.0)
            else:
                strength_score = 0.0

            week_schedule = WeekSchedule(
                week_number=week_num + 1,
                start_date=week_start,
                end_date=week_end,
                team_games=team_games,
                team_back_to_backs=team_back_to_backs,
                total_games=total_games,
                avg_games_per_team=avg_games,
                heavy_weeks=heavy_weeks,
                light_weeks=light_weeks,
                strength_score=strength_score
            )

            week_schedules.append(week_schedule)

            # Accumulate totals
            for team, games in team_games.items():
                total_games_by_team[team] += games
                back_to_backs_by_team[team] += team_back_to_backs.get(team, 0)

        # Calculate averages
        avg_games_by_team = {
            team: total / weeks
            for team, total in total_games_by_team.items()
        }

        # Find best and worst schedules
        sorted_teams = sorted(
            total_games_by_team.items(),
            key=lambda x: x[1],
            reverse=True
        )

        best_schedules = sorted_teams[:5]  # Top 5
        worst_schedules = sorted_teams[-5:]  # Bottom 5

        return MultiWeekSchedule(
            weeks=week_schedules,
            total_weeks=weeks,
            total_games_by_team=dict(total_games_by_team),
            avg_games_by_team=avg_games_by_team,
            back_to_backs_by_team=dict(back_to_backs_by_team),
            best_schedules=best_schedules,
            worst_schedules=worst_schedules
        )

    def analyze_player_schedule(
        self,
        player: PlayerStats,
        multi_week_schedule: MultiWeekSchedule
    ) -> PlayerScheduleAnalysis:
        """
        Analyze a player's schedule over multiple weeks.

        Args:
            player: Player to analyze
            multi_week_schedule: Multi-week schedule data

        Returns:
            PlayerScheduleAnalysis with schedule evaluation
        """
        team = player.team

        # Get games by week
        games_by_week = []
        for week in multi_week_schedule.weeks:
            games = week.team_games.get(team, 0)
            games_by_week.append(games)

        total_games = sum(games_by_week)
        avg_games = total_games / len(games_by_week) if games_by_week else 0

        # Calculate league average
        league_avg = sum(multi_week_schedule.avg_games_by_team.values()) / len(multi_week_schedule.avg_games_by_team)
        games_vs_average = avg_games - league_avg

        # Check for heavy/light weeks
        has_heavy_weeks = any(games >= self.HEAVY_WEEK_THRESHOLD for games in games_by_week)
        has_light_weeks = any(games <= self.LIGHT_WEEK_THRESHOLD for games in games_by_week)

        # Get back-to-backs
        back_to_back_count = multi_week_schedule.back_to_backs_by_team.get(team, 0)

        # Calculate schedule strength (0-1)
        # Based on games vs average, normalized
        if games_vs_average >= self.EXCELLENT_THRESHOLD:
            schedule_strength = 1.0
            schedule_rating = "Excellent"
        elif games_vs_average >= self.GOOD_THRESHOLD:
            schedule_strength = 0.75
            schedule_rating = "Good"
        elif games_vs_average >= self.POOR_THRESHOLD:
            schedule_strength = 0.5
            schedule_rating = "Average"
        else:
            schedule_strength = 0.25
            schedule_rating = "Poor"

        return PlayerScheduleAnalysis(
            player=player,
            team_abbrev=team,
            games_by_week=games_by_week,
            total_games=total_games,
            avg_games_per_week=avg_games,
            schedule_strength=schedule_strength,
            schedule_rating=schedule_rating,
            has_heavy_weeks=has_heavy_weeks,
            has_light_weeks=has_light_weeks,
            back_to_back_count=back_to_back_count,
            games_vs_average=games_vs_average
        )

    def generate_roster_recommendations(
        self,
        roster: List[PlayerStats],
        free_agents: List[PlayerStats],
        multi_week_schedule: MultiWeekSchedule,
        player_values: Dict[int, float],
        top_n: int = 10
    ) -> List[RosterPlanningRecommendation]:
        """
        Generate roster planning recommendations based on schedules.

        Args:
            roster: Current roster
            free_agents: Available free agents
            multi_week_schedule: Multi-week schedule data
            player_values: Dict of {player_id: z_score_value}
            top_n: Number of recommendations to return

        Returns:
            List of roster planning recommendations
        """
        recommendations = []

        # Analyze all players (roster + free agents)
        all_players = roster + free_agents

        for player in all_players:
            # Get player's base value
            base_value = player_values.get(player.player_id, 0.0)

            # Analyze schedule
            schedule_analysis = self.analyze_player_schedule(
                player, multi_week_schedule
            )

            # Calculate schedule-adjusted value
            schedule_adjusted_value = base_value * (1.0 + schedule_analysis.schedule_strength * 0.5)

            # Make recommendation
            recommendation, reasoning = self._make_roster_recommendation(
                player=player,
                schedule_analysis=schedule_analysis,
                base_value=base_value,
                is_rostered=player in roster
            )

            recommendations.append(RosterPlanningRecommendation(
                player=player,
                schedule_analysis=schedule_analysis,
                base_value=base_value,
                schedule_adjusted_value=schedule_adjusted_value,
                recommendation=recommendation,
                reasoning=reasoning
            ))

        # Sort by schedule-adjusted value
        recommendations.sort(key=lambda x: x.schedule_adjusted_value, reverse=True)

        return recommendations[:top_n]

    def _make_roster_recommendation(
        self,
        player: PlayerStats,
        schedule_analysis: PlayerScheduleAnalysis,
        base_value: float,
        is_rostered: bool
    ) -> Tuple[str, List[str]]:
        """Make a roster recommendation based on schedule."""
        reasoning = []

        # Schedule assessment
        if schedule_analysis.schedule_rating == "Excellent":
            reasoning.append(f"🔥 {schedule_analysis.schedule_rating} schedule (+{schedule_analysis.games_vs_average:.1f} games)")
        elif schedule_analysis.schedule_rating == "Good":
            reasoning.append(f"✅ {schedule_analysis.schedule_rating} schedule (+{schedule_analysis.games_vs_average:.1f} games)")
        elif schedule_analysis.schedule_rating == "Poor":
            reasoning.append(f"⚠️ {schedule_analysis.schedule_rating} schedule ({schedule_analysis.games_vs_average:.1f} games)")
        else:
            reasoning.append(f"➡️ {schedule_analysis.schedule_rating} schedule")

        # Heavy weeks
        if schedule_analysis.has_heavy_weeks:
            heavy_count = sum(1 for g in schedule_analysis.games_by_week if g >= self.HEAVY_WEEK_THRESHOLD)
            reasoning.append(f"📅 {heavy_count} heavy week(s) with 4+ games")

        # Total games
        reasoning.append(f"🎮 {schedule_analysis.total_games} games over {len(schedule_analysis.games_by_week)} weeks")

        # Make recommendation
        if base_value > 1.0 and schedule_analysis.schedule_rating in ["Excellent", "Good"]:
            recommendation = "PRIORITY"
            reasoning.append("⭐ Elite player with favorable schedule")
        elif base_value > 0.5 and schedule_analysis.schedule_rating == "Excellent":
            recommendation = "FAVORABLE"
            reasoning.append("💡 Good player with excellent schedule")
        elif schedule_analysis.schedule_rating == "Poor" and not is_rostered:
            recommendation = "AVOID"
            reasoning.append("❌ Unfavorable schedule - look elsewhere")
        elif schedule_analysis.total_games <= 6 and not is_rostered:
            recommendation = "STREAM"
            reasoning.append("🔄 Limited games - streaming candidate only")
        else:
            recommendation = "HOLD"
            reasoning.append("➡️ Reasonable schedule")

        return recommendation, reasoning
