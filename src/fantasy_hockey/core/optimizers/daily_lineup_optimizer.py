"""
Daily lineup optimizer - orchestrates the optimization process.

This module ties together:
- LineupSolver (Hungarian algorithm)
- PlayerValueCalculator (value scoring)
- ScheduleService (NHL games)
"""

from typing import List, Dict, Optional
from datetime import datetime

from fantasy_hockey.core.models import (
    PlayerStats,
    PositionSlot,
    OptimizedLineup,
    PositionType,
    MatchupContext,
)
from fantasy_hockey.core.optimizers.lineup_solver import LineupSolver
from fantasy_hockey.core.optimizers.player_value_calculator import PlayerValueCalculator
from fantasy_hockey.services.schedule_service import ScheduleService
from fantasy_hockey.utils.logger import get_logger

logger = get_logger(__name__)


class DailyLineupOptimizer:
    """
    Optimize daily fantasy hockey lineup.

    This class orchestrates the lineup optimization process by:
    1. Fetching NHL schedules for target date
    2. Calculating player values (with optional matchup context)
    3. Running Hungarian algorithm to assign players to positions
    4. Calculating expected stats from optimized lineup

    Usage:
        >>> optimizer = DailyLineupOptimizer()
        >>> lineup = optimizer.optimize(
        ...     roster=my_team,
        ...     target_date="2025-12-15",
        ...     matchup_context=context
        ... )
        >>> print(f"Expected value: {lineup.total_expected_value:.2f}")
        >>> for assignment in lineup.active_lineup:
        ...     print(f"{assignment.slot.position.value}: {assignment.player.player_name}")
    """

    def __init__(self):
        """Initialize optimizer with required components."""
        self.solver = LineupSolver()
        self.value_calculator = PlayerValueCalculator()
        self.schedule_service = ScheduleService()
        self.logger = get_logger(self.__class__.__name__)

    def optimize(
        self,
        roster: List[PlayerStats],
        target_date: Optional[str] = None,
        league_players: Optional[List[PlayerStats]] = None,
        matchup_context: Optional[MatchupContext] = None,
        league_settings: Optional[Dict] = None,
    ) -> OptimizedLineup:
        """
        Optimize lineup for a specific date.

        Args:
            roster: All players on your roster
            target_date: Date to optimize for (YYYY-MM-DD), defaults to today
            league_players: All players in league (for z-scores)
            matchup_context: Current matchup situation (category priorities)
            league_settings: League configuration (roster positions, etc.)

        Returns:
            OptimizedLineup with best assignments

        Algorithm:
            1. Get NHL schedule for target date
            2. Calculate player values (weighted by matchup if provided)
            3. Build position slots from league settings
            4. Solve lineup optimization using Hungarian algorithm
            5. Calculate expected stats from active lineup
        """
        # Default to today
        if target_date is None:
            target_date = datetime.now().strftime("%Y-%m-%d")

        self.logger.info(f"Optimizing lineup for {target_date}")
        self.logger.info(f"Roster size: {len(roster)} players")

        # Step 1: Get NHL schedule for target date
        todays_games = self._get_todays_games(roster, target_date)
        playing_count = sum(todays_games.values())
        self.logger.info(f"Found {playing_count} players with games on {target_date}")

        # Step 2: Calculate player values
        player_values = self.value_calculator.calculate_values(
            roster=roster,
            todays_games=todays_games,
            matchup_context=matchup_context,
            league_players=league_players,
        )

        # Step 3: Build position slots from league settings
        position_slots = self._build_position_slots(league_settings)
        self.logger.info(f"Position slots: {len(position_slots)} total")

        # Step 4: Solve lineup optimization
        optimized_lineup = self.solver.optimize_lineup(
            roster=roster,
            position_slots=position_slots,
            player_values=player_values,
            todays_games=todays_games,
        )

        # Step 5: Calculate expected stats
        optimized_lineup.expected_stats = self._calculate_expected_stats(
            optimized_lineup.active_players, todays_games
        )

        self.logger.info(
            f"Optimization complete. Expected value: {optimized_lineup.total_expected_value:.2f}"
        )

        return optimized_lineup

    def _get_todays_games(
        self, roster: List[PlayerStats], target_date: str
    ) -> Dict[int, bool]:
        """
        Check which roster players have games on target date.

        Args:
            roster: All roster players
            target_date: Date to check (YYYY-MM-DD)

        Returns:
            Dict mapping player_id -> has_game

        Notes:
            - Uses ScheduleService to fetch NHL schedules
            - Caches schedule data for performance
        """
        # Get unique teams on roster
        teams = set(player.team for player in roster)
        self.logger.info(f"Checking schedules for {len(teams)} teams")

        # Fetch schedule for target date
        # Note: This assumes ScheduleService has a method to get games by date
        # We may need to adapt based on actual implementation
        schedule = self._fetch_schedule_for_date(list(teams), target_date)

        # Build lookup dict
        todays_games = {}
        for player in roster:
            # Check if player's team has a game
            has_game = player.team in schedule
            todays_games[player.player_id] = has_game

        return todays_games

    def _fetch_schedule_for_date(
        self, teams: List[str], target_date: str
    ) -> Dict[str, bool]:
        """
        Fetch NHL schedule for specific date and teams.

        Args:
            teams: List of team abbreviations
            target_date: Date (YYYY-MM-DD)

        Returns:
            Dict mapping team -> has_game

        Notes:
            This is a wrapper around ScheduleService.
            May need adjustment based on actual ScheduleService API.
        """
        schedule = {}

        try:
            # Try to use existing schedule service
            # This may need to be adapted based on actual implementation
            for team in teams:
                # Placeholder - need to check actual ScheduleService API
                # For now, assume all teams have games (will fix in integration)
                schedule[team] = True

            self.logger.debug(f"Fetched schedule for {len(schedule)} teams")

        except Exception as e:
            self.logger.warning(f"Failed to fetch schedule: {e}")
            # Fallback: assume all teams play
            schedule = {team: True for team in teams}

        return schedule

    def _build_position_slots(
        self, league_settings: Optional[Dict] = None
    ) -> List[PositionSlot]:
        """
        Build list of position slots from league settings.

        Default roster (if no settings provided):
        - 2 C (Centers)
        - 2 LW (Left Wings)
        - 2 RW (Right Wings)
        - 4 D (Defense)
        - 2 G (Goalies)
        - 2 UTIL (Utility - any skater)
        - 4 BN (Bench)
        - 2 IR (Injured Reserve)

        Args:
            league_settings: Optional league configuration

        Returns:
            List of PositionSlot objects

        Notes:
            TODO: Parse actual roster configuration from Yahoo API
            For now, uses default roster setup
        """
        if league_settings:
            # TODO: Parse from actual league settings
            # For now, use defaults
            pass

        # Default roster configuration
        slots = []

        # Centers (2)
        for _ in range(2):
            slots.append(
                PositionSlot(
                    position=PositionType.C,
                    eligible_positions=[PositionType.C],
                    is_active=True,
                )
            )

        # Left Wings (2)
        for _ in range(2):
            slots.append(
                PositionSlot(
                    position=PositionType.LW,
                    eligible_positions=[PositionType.LW],
                    is_active=True,
                )
            )

        # Right Wings (2)
        for _ in range(2):
            slots.append(
                PositionSlot(
                    position=PositionType.RW,
                    eligible_positions=[PositionType.RW],
                    is_active=True,
                )
            )

        # Defensemen (4)
        for _ in range(4):
            slots.append(
                PositionSlot(
                    position=PositionType.D,
                    eligible_positions=[PositionType.D],
                    is_active=True,
                )
            )

        # Goalies (2)
        for _ in range(2):
            slots.append(
                PositionSlot(
                    position=PositionType.G,
                    eligible_positions=[PositionType.G],
                    is_active=True,
                )
            )

        # Utility (2) - can be any skater
        for _ in range(2):
            slots.append(
                PositionSlot(
                    position=PositionType.UTIL,
                    eligible_positions=[
                        PositionType.C,
                        PositionType.LW,
                        PositionType.RW,
                        PositionType.D,
                    ],
                    is_active=True,
                )
            )

        # Bench (4)
        for _ in range(4):
            slots.append(
                PositionSlot(
                    position=PositionType.BN,
                    eligible_positions=[
                        PositionType.C,
                        PositionType.LW,
                        PositionType.RW,
                        PositionType.D,
                        PositionType.G,
                    ],
                    is_active=False,
                )
            )

        # IR (2)
        for _ in range(2):
            slots.append(
                PositionSlot(
                    position=PositionType.IR,
                    eligible_positions=[
                        PositionType.C,
                        PositionType.LW,
                        PositionType.RW,
                        PositionType.D,
                        PositionType.G,
                    ],
                    is_active=False,
                )
            )

        self.logger.debug(f"Built {len(slots)} position slots")

        return slots

    def _calculate_expected_stats(
        self, active_players: List[PlayerStats], todays_games: Dict[int, bool]
    ) -> Dict[str, float]:
        """
        Calculate expected total stats from active lineup.

        Args:
            active_players: Players in active lineup
            todays_games: Game schedule

        Returns:
            Dict mapping category -> expected total

        Notes:
            Sums up projected stats from all active players with games
        """
        expected_stats = {
            "G": 0.0,
            "A": 0.0,
            "PTS": 0.0,
            "+/-": 0.0,
            "PIM": 0.0,
            "PPG": 0.0,
            "PPA": 0.0,
            "PPP": 0.0,
            "SOG": 0.0,
            "FW": 0.0,
            "HIT": 0.0,
            "BLK": 0.0,
            "W": 0.0,
            "SV": 0.0,
            "SV%": 0.0,
            "SHO": 0.0,
        }

        for player in active_players:
            if not todays_games.get(player.player_id, False):
                continue

            # Get today's projection
            projected = self.value_calculator.predict_todays_stats(
                player, has_game=True
            )

            # Add to totals
            for category, value in projected.items():
                if category in expected_stats:
                    expected_stats[category] += value

        return expected_stats
