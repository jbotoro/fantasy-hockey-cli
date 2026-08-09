"""Data models for MoneyPuck advanced stats."""

from dataclasses import dataclass
from typing import Optional


@dataclass
class MoneyPuckSkaterStats:
    """MoneyPuck advanced stats for a skater."""

    player_name: str
    team: str
    position: str
    games_played: int
    goals: int
    ixG: float  # Individual expected goals
    shots: int
    icf: float  # Individual Corsi For (shot attempts)

    @property
    def ixg_per_game(self) -> float:
        """Expected goals per game."""
        if self.games_played == 0:
            return 0.0
        return self.ixG / self.games_played

    @property
    def goals_per_game(self) -> float:
        """Actual goals per game."""
        if self.games_played == 0:
            return 0.0
        return self.goals / self.games_played

    @property
    def finishing_luck(self) -> float:
        """Goals above expected (positive = lucky, negative = unlucky)."""
        return self.goals - self.ixG


@dataclass
class MoneyPuckGoalieStats:
    """MoneyPuck advanced stats for a goalie."""

    player_name: str
    team: str
    games_played: int
    shots_against: int
    goals_against: int
    expected_goals_against: float  # xGA
    gsax: float  # Goals Saved Above Expected (positive = good)

    @property
    def gsax_per_60(self) -> float:
        """GSAx per 60 minutes (estimated, ~60 min per game)."""
        if self.games_played == 0:
            return 0.0
        return self.gsax / self.games_played

    @property
    def actual_sv_pct(self) -> float:
        """Actual save percentage."""
        if self.shots_against == 0:
            return 0.0
        return 1.0 - (self.goals_against / self.shots_against)

    @property
    def expected_sv_pct(self) -> float:
        """Expected save percentage based on shot quality."""
        if self.shots_against == 0:
            return 0.0
        return 1.0 - (self.expected_goals_against / self.shots_against)
