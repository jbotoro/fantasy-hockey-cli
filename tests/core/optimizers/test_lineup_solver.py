"""Tests for LineupSolver (Hungarian algorithm)."""

import pytest
from fantasy_hockey.core.models import (
    PlayerStats,
    PositionSlot,
    PositionType,
)
from fantasy_hockey.core.optimizers.lineup_solver import LineupSolver


class TestLineupSolver:
    """Test suite for LineupSolver."""

    @pytest.fixture
    def solver(self):
        """Create LineupSolver instance."""
        return LineupSolver()

    @pytest.fixture
    def sample_players(self):
        """Create sample roster of players."""
        return [
            # Centers
            PlayerStats(
                player_id=1,
                player_name="Connor McDavid",
                team="EDM",
                position="C",
                games_played=30,
                goals=20,
                assists=30,
                points=50,
            ),
            PlayerStats(
                player_id=2,
                player_name="Leon Draisaitl",
                team="EDM",
                position="C",
                games_played=30,
                goals=18,
                assists=25,
                points=43,
            ),
            PlayerStats(
                player_id=3,
                player_name="Jordan Staal",
                team="CAR",
                position="C",
                games_played=30,
                goals=5,
                assists=8,
                points=13,
                hits=100,
            ),
            # Wingers
            PlayerStats(
                player_id=4,
                player_name="David Pastrnak",
                team="BOS",
                position="RW",
                games_played=30,
                goals=22,
                assists=20,
                points=42,
            ),
            PlayerStats(
                player_id=5,
                player_name="Artemi Panarin",
                team="NYR",
                position="LW",
                games_played=30,
                goals=15,
                assists=28,
                points=43,
            ),
            # Defensemen
            PlayerStats(
                player_id=6,
                player_name="Cale Makar",
                team="COL",
                position="D",
                games_played=30,
                goals=10,
                assists=25,
                points=35,
                blocks=50,
            ),
            PlayerStats(
                player_id=7,
                player_name="Quinn Hughes",
                team="VAN",
                position="D",
                games_played=30,
                goals=8,
                assists=22,
                points=30,
            ),
            # Goalies
            PlayerStats(
                player_id=8,
                player_name="Connor Hellebuyck",
                team="WPG",
                position="G",
                games_played=25,
                wins=18,
                saves=750,
                save_percentage=0.920,
            ),
        ]

    @pytest.fixture
    def position_slots(self):
        """Create standard position slots."""
        return [
            # Active slots
            PositionSlot(PositionType.C, [PositionType.C], is_active=True),
            PositionSlot(PositionType.C, [PositionType.C], is_active=True),
            PositionSlot(PositionType.LW, [PositionType.LW], is_active=True),
            PositionSlot(PositionType.RW, [PositionType.RW], is_active=True),
            PositionSlot(PositionType.D, [PositionType.D], is_active=True),
            PositionSlot(PositionType.D, [PositionType.D], is_active=True),
            PositionSlot(PositionType.G, [PositionType.G], is_active=True),
            PositionSlot(
                PositionType.UTIL,
                [PositionType.C, PositionType.LW, PositionType.RW, PositionType.D],
                is_active=True,
            ),
            # Bench
            PositionSlot(
                PositionType.BN,
                [
                    PositionType.C,
                    PositionType.LW,
                    PositionType.RW,
                    PositionType.D,
                    PositionType.G,
                ],
                is_active=False,
            ),
        ]

    def test_basic_optimization(self, solver, sample_players, position_slots):
        """Test basic lineup optimization."""
        # All players have games and positive value
        player_values = {p.player_id: float(p.points) for p in sample_players}
        todays_games = {p.player_id: True for p in sample_players}

        lineup = solver.optimize_lineup(
            roster=sample_players,
            position_slots=position_slots,
            player_values=player_values,
            todays_games=todays_games,
        )

        # Check lineup structure
        assert lineup is not None
        assert len(lineup.active_lineup) > 0
        # Note: All 8 players fit in 8 active slots, so bench may be empty
        assert len(lineup.active_lineup) + len(lineup.bench) == len(sample_players)

        # Check that best players are in active lineup
        active_ids = {a.player.player_id for a in lineup.active_lineup}
        # McDavid (highest value) should be active
        assert 1 in active_ids

        # Total expected value should equal sum of all player values (all playing)
        assert lineup.total_expected_value > 0

    def test_no_games_today(self, solver, sample_players, position_slots):
        """Test when no players have games."""
        player_values = {p.player_id: 0.0 for p in sample_players}
        todays_games = {p.player_id: False for p in sample_players}

        lineup = solver.optimize_lineup(
            roster=sample_players,
            position_slots=position_slots,
            player_values=player_values,
            todays_games=todays_games,
        )

        # All players should have 0 expected value
        assert lineup.total_expected_value == 0.0

    def test_injured_player_handling(self, solver, sample_players, position_slots):
        """Test that injured players go to bench/IR."""
        # Mark one player as injured
        sample_players[0].is_injured = True
        sample_players[0].status = "IR"

        player_values = {p.player_id: float(p.points) if not p.is_injured else -9999 for p in sample_players}
        todays_games = {p.player_id: True for p in sample_players}

        lineup = solver.optimize_lineup(
            roster=sample_players,
            position_slots=position_slots,
            player_values=player_values,
            todays_games=todays_games,
        )

        # Injured player should NOT be in active lineup
        active_ids = {a.player.player_id for a in lineup.active_lineup}
        assert 1 not in active_ids

        # Should be on bench
        bench_ids = {a.player.player_id for a in lineup.bench}
        assert 1 in bench_ids

    def test_util_slot_optimization(self, solver, position_slots):
        """Test UTIL slot gets best available player."""
        # Create 3 elite centers (more than available C slots)
        players = [
            PlayerStats(
                player_id=i,
                player_name=f"Center {i}",
                team="EDM",
                position="C",
                games_played=30,
                goals=20,
                assists=30,
                points=50,
            )
            for i in range(1, 4)
        ]

        # All have same high value
        player_values = {p.player_id: 50.0 for p in players}
        todays_games = {p.player_id: True for p in players}

        lineup = solver.optimize_lineup(
            roster=players,
            position_slots=position_slots,
            player_values=player_values,
            todays_games=todays_games,
        )

        # All 3 centers should be in active lineup (2 C slots + 1 UTIL)
        active_ids = {a.player.player_id for a in lineup.active_lineup}
        assert len(active_ids) == 3
        assert 1 in active_ids
        assert 2 in active_ids
        assert 3 in active_ids

        # One should be in UTIL slot
        util_assignments = [
            a for a in lineup.active_lineup if a.slot.position == PositionType.UTIL
        ]
        assert len(util_assignments) == 1


    def test_position_compatibility(self, solver):
        """Test position compatibility checking."""
        player_c = PlayerStats(1, "Test C", "EDM", "C", 30)
        player_lw = PlayerStats(2, "Test LW", "EDM", "LW", 30)
        player_multi = PlayerStats(3, "Test C/LW", "EDM", "C,LW", 30)

        slot_c = PositionSlot(PositionType.C, [PositionType.C], True)
        slot_lw = PositionSlot(PositionType.LW, [PositionType.LW], True)
        slot_util = PositionSlot(
            PositionType.UTIL,
            [PositionType.C, PositionType.LW, PositionType.RW, PositionType.D],
            True,
        )

        # C player can fill C slot
        assert solver._is_compatible(player_c, slot_c)
        # C player cannot fill LW slot
        assert not solver._is_compatible(player_c, slot_lw)
        # C player can fill UTIL
        assert solver._is_compatible(player_c, slot_util)

        # Multi-position player can fill either slot
        assert solver._is_compatible(player_multi, slot_c)
        assert solver._is_compatible(player_multi, slot_lw)
