"""Lineup optimizer - set optimal daily lineups to maximize category wins."""

from datetime import date
from typing import Dict, List, Optional, Set, Tuple

from fantasy_hockey.core.analyzers.base import BaseAnalyzer
from fantasy_hockey.core.models import PlayerStats
from fantasy_hockey.core.scorers.category_scorer import CategoryScorer
from fantasy_hockey.core.scorers.z_score import ZScoreCalculator


class LineupOptimizer(BaseAnalyzer):
    """Optimize daily lineups to maximize expected category performance."""

    def __init__(self):
        """Initialize lineup optimizer."""
        super().__init__("LineupOptimizer")
        self.z_score_calc = ZScoreCalculator()
        self.category_scorer = CategoryScorer()

    def analyze(
        self,
        roster: List[PlayerStats],
        game_schedule: Dict[int, bool],  # {player_id: is_playing_today}
        roster_positions: Dict[str, int],  # {position: count} e.g., {"C": 2, "LW": 2}
        league_players: List[PlayerStats] = None,
        use_projections: bool = True,
    ) -> Dict[str, List[PlayerStats]]:
        """
        Optimize lineup for a given day.

        Args:
            roster: Team roster
            game_schedule: Whether each player has a game today
            roster_positions: Roster position requirements
            league_players: All league players (for z-score context)
            use_projections: Use projected values vs raw stats

        Returns:
            Dictionary mapping roster position to list of players
        """
        self.log_analysis_start(
            roster_size=len(roster),
            playing_today=sum(game_schedule.values()),
        )

        # Calculate player values
        if league_players and use_projections:
            z_scores = self.z_score_calc.calculate_z_scores(
                league_players, by_position=True
            )
            player_values = {
                player.player_id: self.z_score_calc.calculate_composite_score(
                    z_scores.get(player.player_id, {})
                )
                for player in roster
            }
        else:
            # Use simple stat-based values
            player_values = self._calculate_simple_values(roster)

        # Optimize lineup using greedy algorithm
        optimal_lineup = self._optimize_greedy(
            roster, game_schedule, roster_positions, player_values
        )

        self.log_analysis_complete(sum(len(p) for p in optimal_lineup.values()))
        return optimal_lineup

    def _optimize_greedy(
        self,
        roster: List[PlayerStats],
        game_schedule: Dict[int, bool],
        roster_positions: Dict[str, int],
        player_values: Dict[int, float],
    ) -> Dict[str, List[PlayerStats]]:
        """
        Greedy lineup optimization - fill positions with best available players.

        Args:
            roster: Team roster
            game_schedule: Game schedule
            roster_positions: Position requirements
            player_values: Player value scores

        Returns:
            Optimized lineup by position
        """
        lineup = {pos: [] for pos in roster_positions.keys()}
        lineup["BN"] = []  # Bench

        # Sort players by value (descending)
        sorted_players = sorted(
            roster, key=lambda p: player_values.get(p.player_id, 0), reverse=True
        )

        # Track filled positions
        position_counts = {pos: 0 for pos in roster_positions.keys()}

        # First pass: Assign players with games to active positions
        for player in sorted_players:
            if not game_schedule.get(player.player_id, False):
                continue  # Skip players without games

            # Try to assign to a position
            assigned = False

            # Check if player's position has open slots
            if player.position in position_counts:
                if position_counts[player.position] < roster_positions[player.position]:
                    lineup[player.position].append(player)
                    position_counts[player.position] += 1
                    assigned = True

            # If not assigned, try UTIL if available
            if not assigned and "UTIL" in position_counts:
                if position_counts["UTIL"] < roster_positions.get("UTIL", 0):
                    lineup["UTIL"].append(player)
                    position_counts["UTIL"] += 1
                    assigned = True

            # If still not assigned, bench them
            if not assigned:
                lineup["BN"].append(player)

        # Second pass: Bench all players without games
        for player in sorted_players:
            if not game_schedule.get(player.player_id, False):
                lineup["BN"].append(player)

        return lineup

    def optimize_weekly(
        self,
        roster: List[PlayerStats],
        week_schedule: Dict[date, Dict[int, bool]],  # {date: {player_id: playing}}
        roster_positions: Dict[str, int],
        league_players: List[PlayerStats] = None,
    ) -> Dict[date, Dict[str, List[PlayerStats]]]:
        """
        Optimize lineups for an entire week.

        Args:
            roster: Team roster
            week_schedule: Schedule for each day of the week
            roster_positions: Roster position requirements
            league_players: All league players (for z-scores)

        Returns:
            Dictionary mapping date to optimal lineup for that day
        """
        self.log_analysis_start(days=len(week_schedule))

        weekly_lineups = {}

        for day, daily_schedule in week_schedule.items():
            daily_lineup = self.analyze(
                roster, daily_schedule, roster_positions, league_players
            )
            weekly_lineups[day] = daily_lineup

        self.log_analysis_complete(len(weekly_lineups))
        return weekly_lineups

    def _calculate_simple_values(
        self, roster: List[PlayerStats]
    ) -> Dict[int, float]:
        """Calculate simple player values based on per-game stats."""
        values = {}

        for player in roster:
            if player.games_played == 0:
                values[player.player_id] = 0.0
                continue

            # Simple value: points per game + other contributions
            ppg = player.points / player.games_played if player.games_played > 0 else 0
            shots_pg = (
                player.shots / player.games_played if player.games_played > 0 else 0
            )

            # Goalie value
            if player.position == "G":
                win_rate = (
                    player.wins / player.games_played if player.games_played > 0 else 0
                )
                sv_pct = player.save_percentage or 0
                value = win_rate * 10 + sv_pct * 5
            else:
                # Skater value
                value = ppg * 2 + shots_pg * 0.1

            values[player.player_id] = value

        return values

    def suggest_lineup_changes(
        self,
        current_lineup: Dict[str, List[PlayerStats]],
        optimal_lineup: Dict[str, List[PlayerStats]],
    ) -> List[Dict[str, str]]:
        """
        Suggest changes from current to optimal lineup.

        Args:
            current_lineup: Current lineup
            optimal_lineup: Optimal lineup

        Returns:
            List of suggested changes
        """
        changes = []

        # Find players in different positions
        current_active = set()
        optimal_active = set()

        for pos, players in current_lineup.items():
            if pos != "BN":
                current_active.update(p.player_id for p in players)

        for pos, players in optimal_lineup.items():
            if pos != "BN":
                optimal_active.update(p.player_id for p in players)

        # Players to bench
        to_bench = current_active - optimal_active
        # Players to activate
        to_activate = optimal_active - current_active

        # Find the players by ID
        all_players = {}
        for players in current_lineup.values():
            for p in players:
                all_players[p.player_id] = p

        for player_id in to_bench:
            if player_id in all_players:
                changes.append(
                    {
                        "action": "bench",
                        "player": all_players[player_id].player_name,
                        "reason": "not playing or lower value",
                    }
                )

        for player_id in to_activate:
            if player_id in all_players:
                changes.append(
                    {
                        "action": "activate",
                        "player": all_players[player_id].player_name,
                        "reason": "playing and higher value",
                    }
                )

        return changes

    def calculate_lineup_value(
        self, lineup: Dict[str, List[PlayerStats]], player_values: Dict[int, float]
    ) -> float:
        """
        Calculate total value of a lineup.

        Args:
            lineup: Lineup by position
            player_values: Player value scores

        Returns:
            Total lineup value
        """
        total_value = 0.0

        for position, players in lineup.items():
            if position == "BN":  # Bench doesn't count
                continue

            for player in players:
                total_value += player_values.get(player.player_id, 0.0)

        return total_value

    def get_position_coverage(
        self, lineup: Dict[str, List[PlayerStats]], roster_positions: Dict[str, int]
    ) -> Dict[str, Dict[str, int]]:
        """
        Analyze how well positions are covered.

        Args:
            lineup: Current lineup
            roster_positions: Position requirements

        Returns:
            Position coverage analysis
        """
        coverage = {}

        for position, required in roster_positions.items():
            filled = len(lineup.get(position, []))
            coverage[position] = {
                "required": required,
                "filled": filled,
                "empty": max(0, required - filled),
            }

        return coverage
