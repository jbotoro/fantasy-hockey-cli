"""Advanced schedule analysis - back-to-backs, rest advantage, schedule quality."""

from dataclasses import dataclass
from datetime import date, timedelta
from typing import Dict, List, Optional, Tuple

from fantasy_hockey.core.models import PlayerStats
from fantasy_hockey.utils.logger import get_logger

logger = get_logger(__name__)


@dataclass
class ScheduleQuality:
    """Schedule quality metrics for a player/team."""

    team_code: str
    total_games: int

    # Rest metrics
    back_to_backs: int  # Number of B2B sets
    three_in_four: int  # Number of 3-in-4 situations
    rest_days: int  # Total rest days
    avg_rest: float  # Average rest between games

    # Quality score
    quality_score: float  # 0-1, higher = better schedule
    fatigue_factor: float  # 0-1, lower = more fatigued

    # Details
    game_dates: List[date]
    has_heavy_week: bool  # 4+ games
    has_light_week: bool  # 1-2 games


@dataclass
class PlayerScheduleAdvantage:
    """Schedule advantage analysis for a player."""

    player_id: int
    player_name: str
    team: str

    schedule_quality: ScheduleQuality

    # Advantage factors
    rest_advantage: float  # -1 to 1, positive = well-rested
    volume_advantage: float  # 0-1, based on # of games
    overall_advantage: float  # Combined schedule advantage

    recommendation: str  # "Strong pickup", "Average", "Avoid"


class AdvancedScheduleAnalyzer:
    """
    Analyze schedule quality and rest advantages.

    Detects:
    - Back-to-back games (fatigue risk)
    - 3-in-4 nights (heavy workload)
    - Rest advantage (extra recovery)
    - Schedule quality (balanced vs compressed)
    """

    # Quality thresholds
    QUALITY_WEIGHTS = {
        'total_games': 0.40,      # More games = better
        'rest_quality': 0.30,     # Good rest = better
        'fatigue_penalty': 0.30,  # B2Bs/3-in-4 = worse
    }

    def __init__(self):
        """Initialize advanced schedule analyzer."""
        self.logger = get_logger(__name__)

    def analyze_team_schedule(
        self,
        team_code: str,
        game_dates: List[date]
    ) -> ScheduleQuality:
        """
        Analyze schedule quality for a team.

        Args:
            team_code: NHL team code
            game_dates: List of game dates

        Returns:
            ScheduleQuality object
        """
        if not game_dates:
            return ScheduleQuality(
                team_code=team_code,
                total_games=0,
                back_to_backs=0,
                three_in_four=0,
                rest_days=0,
                avg_rest=0.0,
                quality_score=0.0,
                fatigue_factor=1.0,
                game_dates=[],
                has_heavy_week=False,
                has_light_week=True
            )

        # Sort dates
        sorted_dates = sorted(game_dates)
        total_games = len(sorted_dates)

        # Count back-to-backs
        back_to_backs = self._count_back_to_backs(sorted_dates)

        # Count 3-in-4 situations
        three_in_four = self._count_three_in_four(sorted_dates)

        # Calculate rest days
        rest_days, avg_rest = self._calculate_rest(sorted_dates)

        # Calculate fatigue factor
        fatigue_factor = self._calculate_fatigue_factor(
            back_to_backs, three_in_four, total_games
        )

        # Calculate quality score
        quality_score = self._calculate_quality_score(
            total_games, avg_rest, fatigue_factor
        )

        # Determine heavy/light week
        has_heavy_week = total_games >= 4
        has_light_week = total_games <= 2

        return ScheduleQuality(
            team_code=team_code,
            total_games=total_games,
            back_to_backs=back_to_backs,
            three_in_four=three_in_four,
            rest_days=rest_days,
            avg_rest=avg_rest,
            quality_score=quality_score,
            fatigue_factor=fatigue_factor,
            game_dates=sorted_dates,
            has_heavy_week=has_heavy_week,
            has_light_week=has_light_week
        )

    def analyze_player_advantage(
        self,
        player: PlayerStats,
        schedule_quality: ScheduleQuality
    ) -> PlayerScheduleAdvantage:
        """
        Analyze schedule advantage for a specific player.

        Args:
            player: Player stats
            schedule_quality: Team schedule quality

        Returns:
            PlayerScheduleAdvantage object
        """
        # Rest advantage (-1 to 1)
        # Positive = well-rested, negative = fatigued
        rest_advantage = self._calculate_rest_advantage(schedule_quality)

        # Volume advantage (0-1)
        # Based on number of games
        volume_advantage = min(schedule_quality.total_games / 5.0, 1.0)

        # Overall advantage
        # Combine rest + volume + quality
        overall_advantage = (
            rest_advantage * 0.30 +
            volume_advantage * 0.40 +
            schedule_quality.quality_score * 0.30
        )

        # Generate recommendation
        recommendation = self._generate_recommendation(overall_advantage)

        return PlayerScheduleAdvantage(
            player_id=player.player_id,
            player_name=player.player_name,
            team=player.team,
            schedule_quality=schedule_quality,
            rest_advantage=rest_advantage,
            volume_advantage=volume_advantage,
            overall_advantage=overall_advantage,
            recommendation=recommendation
        )

    def _count_back_to_backs(self, dates: List[date]) -> int:
        """Count back-to-back game sets."""
        count = 0
        for i in range(len(dates) - 1):
            if (dates[i + 1] - dates[i]).days == 1:
                count += 1
        return count

    def _count_three_in_four(self, dates: List[date]) -> int:
        """Count 3-in-4 night situations."""
        count = 0
        for i in range(len(dates) - 2):
            # Check if 3 games within 4 days
            if (dates[i + 2] - dates[i]).days <= 3:
                count += 1
        return count

    def _calculate_rest(self, dates: List[date]) -> Tuple[int, float]:
        """
        Calculate rest days between games.

        Returns:
            Tuple of (total_rest_days, average_rest)
        """
        if len(dates) <= 1:
            return 0, 0.0

        rest_periods = []
        for i in range(len(dates) - 1):
            days_between = (dates[i + 1] - dates[i]).days - 1  # Subtract game days
            rest_periods.append(max(0, days_between))

        total_rest = sum(rest_periods)
        avg_rest = total_rest / len(rest_periods) if rest_periods else 0.0

        return total_rest, avg_rest

    def _calculate_fatigue_factor(
        self, back_to_backs: int, three_in_four: int, total_games: int
    ) -> float:
        """
        Calculate fatigue factor (0-1, lower = more fatigued).

        Heavy B2Bs and 3-in-4s reduce this score.
        """
        if total_games == 0:
            return 1.0

        # Penalty for back-to-backs (each B2B reduces by 0.1)
        b2b_penalty = back_to_backs * 0.10

        # Penalty for 3-in-4 (each reduces by 0.05)
        three_in_four_penalty = three_in_four * 0.05

        # Total penalty
        total_penalty = b2b_penalty + three_in_four_penalty

        # Fatigue factor (capped at 0-1)
        fatigue_factor = max(0.0, min(1.0, 1.0 - total_penalty))

        return fatigue_factor

    def _calculate_quality_score(
        self, total_games: int, avg_rest: float, fatigue_factor: float
    ) -> float:
        """
        Calculate overall schedule quality score (0-1).

        Higher = better schedule quality.
        """
        # Normalize games (0-1 scale, peak at 4 games)
        games_score = min(total_games / 4.0, 1.0)

        # Rest quality (0-1 scale, 1.5+ days avg = excellent)
        rest_score = min(avg_rest / 1.5, 1.0)

        # Combine factors
        quality = (
            games_score * self.QUALITY_WEIGHTS['total_games'] +
            rest_score * self.QUALITY_WEIGHTS['rest_quality'] +
            fatigue_factor * self.QUALITY_WEIGHTS['fatigue_penalty']
        )

        return quality

    def _calculate_rest_advantage(self, schedule: ScheduleQuality) -> float:
        """
        Calculate rest advantage (-1 to 1).

        Positive = well-rested (good rest, no B2Bs)
        Negative = fatigued (B2Bs, 3-in-4s)
        """
        if schedule.total_games == 0:
            return 0.0

        # Start with fatigue factor (0-1)
        base = schedule.fatigue_factor

        # Adjust based on rest quality
        if schedule.avg_rest >= 2.0:
            # Excellent rest
            base += 0.3
        elif schedule.avg_rest >= 1.5:
            # Good rest
            base += 0.1
        elif schedule.avg_rest < 1.0:
            # Poor rest
            base -= 0.2

        # Convert to -1 to 1 scale
        # 0.5 = neutral, > 0.5 = advantage, < 0.5 = disadvantage
        rest_advantage = (base - 0.5) * 2.0

        return max(-1.0, min(1.0, rest_advantage))

    def _generate_recommendation(self, overall_advantage: float) -> str:
        """Generate recommendation based on overall advantage."""
        if overall_advantage >= 0.6:
            return "🌟 Excellent schedule - strong pickup"
        elif overall_advantage >= 0.4:
            return "✅ Good schedule - solid option"
        elif overall_advantage >= 0.2:
            return "⚠️  Average schedule - consider other factors"
        elif overall_advantage >= 0.0:
            return "⚠️  Below average schedule"
        else:
            return "❌ Poor schedule - avoid if possible"

    def compare_schedules(
        self,
        player1: PlayerStats,
        player2: PlayerStats,
        schedule1: ScheduleQuality,
        schedule2: ScheduleQuality
    ) -> str:
        """
        Compare two players' schedules.

        Returns:
            Comparison string
        """
        adv1 = self.analyze_player_advantage(player1, schedule1)
        adv2 = self.analyze_player_advantage(player2, schedule2)

        if adv1.overall_advantage > adv2.overall_advantage + 0.1:
            return f"{player1.player_name} has better schedule"
        elif adv2.overall_advantage > adv1.overall_advantage + 0.1:
            return f"{player2.player_name} has better schedule"
        else:
            return "Similar schedule quality"
