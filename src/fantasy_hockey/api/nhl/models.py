"""Pydantic models for NHL API responses."""

from datetime import date, datetime
from typing import List, Optional

from pydantic import BaseModel, Field


class NHLPlayer(BaseModel):
    """NHL player information."""

    id: int
    first_name: str = Field(alias="firstName")
    last_name: str = Field(alias="lastName")
    sweater_number: Optional[int] = Field(default=None, alias="sweaterNumber")
    position_code: Optional[str] = Field(default=None, alias="positionCode")
    headshot: Optional[str] = None

    class Config:
        populate_by_name = True


class GameByDate(BaseModel):
    """Game information."""

    id: int
    season: int
    game_type: int = Field(alias="gameType")
    game_date: str = Field(alias="gameDate")
    venue: Optional[dict] = None
    home_team: dict = Field(alias="homeTeam")
    away_team: dict = Field(alias="awayTeam")
    game_state: str = Field(alias="gameState")

    class Config:
        populate_by_name = True


class PlayerSeasonStats(BaseModel):
    """Player season statistics."""

    season: int
    game_type_id: int = Field(alias="gameTypeId")
    league_abbreviation: str = Field(alias="leagueAbbrev")
    games_played: int = Field(default=0, alias="gamesPlayed")

    # Skater stats
    goals: Optional[int] = None
    assists: Optional[int] = None
    points: Optional[int] = None
    plus_minus: Optional[int] = Field(default=None, alias="plusMinus")
    pim: Optional[int] = None
    power_play_goals: Optional[int] = Field(default=None, alias="powerPlayGoals")
    power_play_points: Optional[int] = Field(default=None, alias="powerPlayPoints")
    short_handed_goals: Optional[int] = Field(default=None, alias="shortHandedGoals")
    shots: Optional[int] = None

    # Goalie stats
    wins: Optional[int] = None
    losses: Optional[int] = None
    ties: Optional[int] = None
    ot_losses: Optional[int] = Field(default=None, alias="otLosses")
    saves: Optional[int] = None
    goals_against: Optional[int] = Field(default=None, alias="goalsAgainst")
    goals_against_avg: Optional[float] = Field(default=None, alias="goalsAgainstAvg")
    save_pctg: Optional[float] = Field(default=None, alias="savePctg")
    shutouts: Optional[int] = None

    class Config:
        populate_by_name = True


class GameLog(BaseModel):
    """Player game log entry."""

    game_id: int = Field(alias="gameId")
    game_date: str = Field(alias="gameDate")
    home_road: str = Field(alias="homeRoadFlag")
    team_abbrev: str = Field(alias="teamAbbrev")
    opponent_abbrev: str = Field(alias="opponentAbbrev")
    goals: Optional[int] = None
    assists: Optional[int] = None
    points: Optional[int] = None
    plus_minus: Optional[int] = Field(default=None, alias="plusMinus")
    pim: Optional[int] = None
    shots: Optional[int] = None
    toi: Optional[str] = None  # Time on ice

    class Config:
        populate_by_name = True
