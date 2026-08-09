"""
Lineup optimization using the Hungarian algorithm (linear sum assignment).

The problem: Assign N players to M position slots to maximize total value.
Constraint: Each player can only fill compatible positions.
Solution: Hungarian algorithm via scipy.optimize.linear_sum_assignment
"""

import numpy as np
from scipy.optimize import linear_sum_assignment
from typing import List, Dict, Tuple
from datetime import datetime

from fantasy_hockey.core.models import (
    PlayerStats,
    PositionSlot,
    OptimizedLineup,
    LineupSlotAssignment,
    PositionType,
)
from fantasy_hockey.utils.logger import get_logger

logger = get_logger(__name__)


class LineupSolver:
    """
    Optimize lineup using Hungarian algorithm.

    The Hungarian algorithm solves the assignment problem:
    - Given N workers and M tasks
    - Each worker has a different cost/value for each task
    - Assign workers to tasks to minimize cost (or maximize value)

    In our case:
    - Workers = Players
    - Tasks = Position slots
    - Value = Player's expected production for the day

    Example:
        >>> solver = LineupSolver()
        >>> lineup = solver.optimize_lineup(
        ...     roster=my_roster,
        ...     position_slots=league_slots,
        ...     player_values={1001: 2.5, 1002: 1.8, ...},
        ...     todays_games={1001: True, 1002: False, ...}
        ... )
    """

    def __init__(self):
        self.logger = get_logger(self.__class__.__name__)

    def optimize_lineup(
        self,
        roster: List[PlayerStats],
        position_slots: List[PositionSlot],
        player_values: Dict[int, float],
        todays_games: Dict[int, bool],
    ) -> OptimizedLineup:
        """
        Optimize lineup for a single day using Hungarian algorithm.

        Args:
            roster: All players on the roster
            position_slots: All available position slots (C, LW, RW, D, G, UTIL, BN, IR)
            player_values: Expected value for each player today (player_id -> value)
            todays_games: Which players have games today (player_id -> is_playing)

        Returns:
            OptimizedLineup with best assignments

        Algorithm:
            1. Separate active slots from bench/IR
            2. Build cost matrix (rows=players, columns=active_slots)
            3. Run Hungarian algorithm to find optimal assignment
            4. Assign unassigned players to bench
            5. Generate reasoning and notes
        """
        self.logger.info(f"Optimizing lineup for {len(roster)} players")

        # Separate active slots from bench/IR
        active_slots = [s for s in position_slots if s.is_active]
        bench_slots = [s for s in position_slots if not s.is_active]

        self.logger.info(
            f"Position slots: {len(active_slots)} active, {len(bench_slots)} bench/IR"
        )

        # Build cost matrix (rows=players, columns=active_slots)
        cost_matrix = self._build_cost_matrix(roster, active_slots, player_values)

        # Solve assignment problem (maximize value = minimize negative value)
        self.logger.info("Running Hungarian algorithm...")
        row_indices, col_indices = linear_sum_assignment(cost_matrix, maximize=True)

        # Build lineup from assignments
        active_lineup = []
        assigned_player_ids = set()

        for player_idx, slot_idx in zip(row_indices, col_indices):
            player = roster[player_idx]
            slot = active_slots[slot_idx]
            value = player_values.get(player.player_id, 0.0)
            is_playing = todays_games.get(player.player_id, False)

            # Skip if this is an invalid assignment (cost was -99999)
            if cost_matrix[player_idx, slot_idx] <= -99999:
                self.logger.debug(
                    f"Skipping invalid assignment: {player.player_name} -> {slot.position.value}"
                )
                continue

            assignment = LineupSlotAssignment(
                slot=slot,
                player=player,
                expected_value=value,
                is_playing_today=is_playing,
                reasoning=self._generate_assignment_reasoning(
                    player, slot, value, is_playing
                ),
            )

            active_lineup.append(assignment)
            assigned_player_ids.add(player.player_id)

        self.logger.info(f"Active lineup: {len(active_lineup)} players assigned")

        # Remaining players go to bench
        bench_lineup = []
        for player in roster:
            if player.player_id not in assigned_player_ids:
                # Assign to appropriate bench slot (BN, IR, IR+)
                bench_slot = self._find_bench_slot(player, bench_slots)

                assignment = LineupSlotAssignment(
                    slot=bench_slot,
                    player=player,
                    expected_value=player_values.get(player.player_id, 0.0),
                    is_playing_today=todays_games.get(player.player_id, False),
                    reasoning=self._generate_bench_reasoning(player, bench_slot),
                )
                bench_lineup.append(assignment)

        self.logger.info(f"Bench: {len(bench_lineup)} players")

        # Calculate total expected value
        total_value = sum(a.expected_value for a in active_lineup)

        # Generate optimization notes
        notes = self._generate_optimization_notes(
            active_lineup, bench_lineup, todays_games
        )

        return OptimizedLineup(
            date=datetime.now().strftime("%Y-%m-%d"),
            active_lineup=active_lineup,
            bench=bench_lineup,
            total_expected_value=total_value,
            expected_stats={},  # Will be filled by value calculator
            optimization_notes=notes,
        )

    def _build_cost_matrix(
        self,
        roster: List[PlayerStats],
        active_slots: List[PositionSlot],
        player_values: Dict[int, float],
    ) -> np.ndarray:
        """
        Build cost matrix for Hungarian algorithm.

        Matrix[i, j] = value if player i can fill slot j, else -99999

        Args:
            roster: All players
            active_slots: Active position slots
            player_values: Expected value per player

        Returns:
            2D numpy array (n_players x n_slots)
        """
        n_players = len(roster)
        n_slots = len(active_slots)

        cost_matrix = np.zeros((n_players, n_slots))

        for i, player in enumerate(roster):
            for j, slot in enumerate(active_slots):
                # Check position compatibility
                if self._is_compatible(player, slot):
                    # Compatible - use player's expected value
                    cost_matrix[i, j] = player_values.get(player.player_id, 0.0)
                else:
                    # Incompatible - set to very negative (won't be assigned)
                    cost_matrix[i, j] = -99999

        self.logger.debug(
            f"Cost matrix built: {n_players} players x {n_slots} slots"
        )

        return cost_matrix

    def _is_compatible(self, player: PlayerStats, slot: PositionSlot) -> bool:
        """
        Check if a player can be assigned to a position slot.

        Handles:
        - Single position players (C, LW, RW, D, G)
        - Multi-position players (C/LW, C/RW, etc.)
        - UTIL slot (can be any skater: C, LW, RW, D)
        - BN slot (can be anyone)
        - IR slots (only injured players)

        Args:
            player: Player to check
            slot: Position slot to check

        Returns:
            True if player can fill this slot
        """
        # IR slots only for injured players
        if slot.position in [PositionType.IR, PositionType.IR_PLUS]:
            return player.is_injured

        # Can't put injured players in active lineup
        if player.is_injured:
            return False

        # BN (bench) can hold anyone
        if slot.position == PositionType.BN:
            return True

        # UTIL slot can hold any skater (not goalies)
        if slot.position == PositionType.UTIL:
            return player.position != "G"

        # Regular position check using slot's can_assign method
        return slot.can_assign(player.position)

    def _find_bench_slot(
        self, player: PlayerStats, bench_slots: List[PositionSlot]
    ) -> PositionSlot:
        """
        Find appropriate bench slot for unassigned player.

        Priority:
        1. IR/IR+ for injured players
        2. BN for healthy players

        Args:
            player: Player to assign
            bench_slots: Available bench slots

        Returns:
            Best bench slot for this player
        """
        # Injured players go to IR/IR+
        if player.is_injured:
            for slot in bench_slots:
                if slot.position in [PositionType.IR, PositionType.IR_PLUS]:
                    return slot

        # Everyone else goes to BN
        for slot in bench_slots:
            if slot.position == PositionType.BN:
                return slot

        # Fallback (shouldn't happen)
        self.logger.warning(f"No suitable bench slot found for {player.player_name}")
        return bench_slots[0]

    def _generate_assignment_reasoning(
        self,
        player: PlayerStats,
        slot: PositionSlot,
        value: float,
        is_playing: bool,
    ) -> str:
        """Generate human-readable reasoning for assignment."""
        if not is_playing:
            return f"Not playing today ({value:.2f} value)"

        if slot.position == PositionType.UTIL:
            return f"Assigned to UTIL slot (optimized positioning, {value:.2f} value)"

        return f"Playing today ({value:.2f} value)"

    def _generate_bench_reasoning(
        self, player: PlayerStats, slot: PositionSlot
    ) -> str:
        """Generate reasoning for benching a player."""
        if player.is_injured:
            status = player.status or "Injured"
            return f"Injured - {status}"

        return "Benched (lower value than active players)"

    def _generate_optimization_notes(
        self,
        active_lineup: List[LineupSlotAssignment],
        bench: List[LineupSlotAssignment],
        todays_games: Dict[int, bool],
    ) -> List[str]:
        """
        Generate notes about the optimization.

        Args:
            active_lineup: Active assignments
            bench: Bench assignments
            todays_games: Game schedule

        Returns:
            List of human-readable notes
        """
        notes = []

        # Count players playing today
        active_playing = sum(1 for a in active_lineup if a.is_playing_today)
        bench_playing = sum(1 for a in bench if a.is_playing_today)

        if bench_playing > 0:
            bench_playing_names = [
                a.player.player_name for a in bench if a.is_playing_today
            ]
            notes.append(
                f"⚠️  {bench_playing} player(s) on bench have games today: {', '.join(bench_playing_names)}"
            )

        notes.append(f"✓ {active_playing} active players with games today")

        # Check UTIL slot usage
        util_slots = [
            a for a in active_lineup if a.slot.position == PositionType.UTIL
        ]
        if util_slots:
            util_names = [a.player.player_name for a in util_slots]
            notes.append(f"✓ UTIL slots optimized ({len(util_slots)} filled): {', '.join(util_names)}")

        # Check IR slots
        ir_count = sum(1 for a in bench if a.player.is_injured)
        if ir_count > 0:
            ir_names = [a.player.player_name for a in bench if a.player.is_injured]
            notes.append(f"ℹ️  {ir_count} player(s) on IR: {', '.join(ir_names)}")

        return notes
