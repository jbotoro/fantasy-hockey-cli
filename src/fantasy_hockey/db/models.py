"""SQLAlchemy database models for fantasy hockey data."""

from datetime import datetime
from typing import List, Optional

from sqlalchemy import (
    Boolean,
    Column,
    Date,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.ext.declarative import declarative_base
from sqlalchemy.orm import relationship, Mapped

Base = declarative_base()


class Player(Base):
    """Player model - stores hockey player information."""

    __tablename__ = "players"

    id = Column(Integer, primary_key=True)
    yahoo_player_id = Column(String(50), unique=True, nullable=False, index=True)
    nhl_player_id = Column(String(50), index=True)
    name = Column(String(200), nullable=False)
    team = Column(String(10))  # NHL team abbreviation
    positions = Column(Text)  # JSON string: ["C", "RW"]
    status = Column(String(20), default="Active")  # Active, DTD, IR, etc.
    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    # Relationships
    stats: Mapped[List["PlayerStats"]] = relationship(
        "PlayerStats", back_populates="player", cascade="all, delete-orphan"
    )
    rosters: Mapped[List["Roster"]] = relationship(
        "Roster", back_populates="player", cascade="all, delete-orphan"
    )

    def __repr__(self) -> str:
        return f"<Player(id={self.id}, name='{self.name}', team='{self.team}')>"


class PlayerStats(Base):
    """Player statistics model - stores time-series stats."""

    __tablename__ = "player_stats"
    __table_args__ = (
        UniqueConstraint("player_id", "date", "stat_type", name="uq_player_date_type"),
    )

    id = Column(Integer, primary_key=True)
    player_id = Column(Integer, ForeignKey("players.id"), nullable=False, index=True)
    date = Column(Date, nullable=False, index=True)
    stat_type = Column(String(20), nullable=False)  # 'game', 'daily', 'weekly'

    # Game tracking
    games_played = Column(Integer, default=0)

    # Skater stats
    goals = Column(Integer, default=0)
    assists = Column(Integer, default=0)
    points = Column(Integer, default=0)
    plus_minus = Column(Integer, default=0)
    pim = Column(Integer, default=0)  # Penalty minutes
    ppg = Column(Integer, default=0)  # Power play goals
    ppa = Column(Integer, default=0)  # Power play assists
    shg = Column(Integer, default=0)  # Short handed goals
    sha = Column(Integer, default=0)  # Short handed assists
    shots = Column(Integer, default=0)
    hits = Column(Integer, default=0)
    blocks = Column(Integer, default=0)

    # Goalie stats
    wins = Column(Integer, default=0)
    losses = Column(Integer, default=0)
    saves = Column(Integer, default=0)
    goals_against = Column(Integer, default=0)
    shutouts = Column(Integer, default=0)
    gaa = Column(Float)  # Goals against average
    save_percentage = Column(Float)  # Save percentage

    created_at = Column(DateTime, default=datetime.utcnow)

    # Relationships
    player: Mapped["Player"] = relationship("Player", back_populates="stats")

    def __repr__(self) -> str:
        return f"<PlayerStats(player_id={self.player_id}, date={self.date}, type='{self.stat_type}')>"


class League(Base):
    """League model - stores fantasy league information."""

    __tablename__ = "leagues"

    id = Column(Integer, primary_key=True)
    yahoo_league_id = Column(String(50), unique=True, nullable=False, index=True)
    name = Column(String(200), nullable=False)
    season = Column(String(10))  # e.g., "2024-25"
    scoring_type = Column(String(20))  # 'head2head' or 'roto'
    scoring_categories = Column(Text)  # JSON: ["G", "A", "PPP", ...]
    roster_positions = Column(Text)  # JSON: {"C": 2, "LW": 2, ...}
    settings = Column(Text)  # JSON: full league settings
    current_week = Column(Integer)
    num_teams = Column(Integer)
    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    # Relationships
    teams: Mapped[List["Team"]] = relationship(
        "Team", back_populates="league", cascade="all, delete-orphan"
    )

    def __repr__(self) -> str:
        return f"<League(id={self.id}, name='{self.name}', season='{self.season}')>"


class Team(Base):
    """Team model - stores fantasy team information."""

    __tablename__ = "teams"
    __table_args__ = (UniqueConstraint("league_id", "yahoo_team_id", name="uq_league_team"),)

    id = Column(Integer, primary_key=True)
    league_id = Column(Integer, ForeignKey("leagues.id"), nullable=False, index=True)
    yahoo_team_id = Column(String(50), nullable=False)
    name = Column(String(200), nullable=False)
    manager_name = Column(String(200))
    is_owned_team = Column(Boolean, default=False)  # True if this is the user's team
    rank = Column(Integer)
    points = Column(Float)
    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    # Relationships
    league: Mapped["League"] = relationship("League", back_populates="teams")
    rosters: Mapped[List["Roster"]] = relationship(
        "Roster", back_populates="team", cascade="all, delete-orphan"
    )

    def __repr__(self) -> str:
        return f"<Team(id={self.id}, name='{self.name}', league_id={self.league_id})>"


class Roster(Base):
    """Roster model - stores current team rosters."""

    __tablename__ = "rosters"
    __table_args__ = (UniqueConstraint("team_id", "player_id", name="uq_team_player"),)

    id = Column(Integer, primary_key=True)
    team_id = Column(Integer, ForeignKey("teams.id"), nullable=False, index=True)
    player_id = Column(Integer, ForeignKey("players.id"), nullable=False, index=True)
    position = Column(String(10), nullable=False)  # C, LW, RW, D, G, BN, IR, etc.
    selected_position = Column(String(10))  # Position player is currently slotted in
    acquired_date = Column(Date)
    acquisition_type = Column(String(20))  # 'draft', 'waiver', 'trade', 'free_agent'
    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    # Relationships
    team: Mapped["Team"] = relationship("Team", back_populates="rosters")
    player: Mapped["Player"] = relationship("Player", back_populates="rosters")

    def __repr__(self) -> str:
        return f"<Roster(team_id={self.team_id}, player_id={self.player_id}, position='{self.position}')>"


class NHLGame(Base):
    """NHL game model - stores NHL game schedule."""

    __tablename__ = "nhl_games"

    id = Column(Integer, primary_key=True)
    game_id = Column(String(50), unique=True, nullable=False, index=True)
    game_date = Column(Date, nullable=False, index=True)
    home_team = Column(String(10), nullable=False)
    away_team = Column(String(10), nullable=False)
    status = Column(String(20), default="scheduled")  # scheduled, in_progress, final
    home_score = Column(Integer)
    away_score = Column(Integer)
    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    def __repr__(self) -> str:
        return f"<NHLGame(id='{self.game_id}', date={self.game_date}, {self.away_team}@{self.home_team})>"


class APICache(Base):
    """API cache model - stores cached API responses."""

    __tablename__ = "api_cache"

    id = Column(Integer, primary_key=True)
    cache_key = Column(String(500), unique=True, nullable=False, index=True)
    response_data = Column(Text, nullable=False)  # JSON string
    expires_at = Column(DateTime, nullable=False, index=True)
    created_at = Column(DateTime, default=datetime.utcnow)

    def __repr__(self) -> str:
        return f"<APICache(key='{self.cache_key[:50]}...', expires={self.expires_at})>"


class OAuthToken(Base):
    """OAuth token model - stores OAuth authentication tokens."""

    __tablename__ = "oauth_tokens"

    id = Column(Integer, primary_key=True)
    provider = Column(String(50), nullable=False, unique=True)  # 'yahoo'
    access_token = Column(Text, nullable=False)
    refresh_token = Column(Text)
    token_type = Column(String(50), default="Bearer")
    expires_at = Column(DateTime, nullable=False)
    scope = Column(Text)  # Space-separated scopes
    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    def __repr__(self) -> str:
        return f"<OAuthToken(provider='{self.provider}', expires={self.expires_at})>"


class WatchList(Base):
    """Watch list model - stores players the user wants to monitor."""

    __tablename__ = "watch_list"

    id = Column(Integer, primary_key=True)
    player_name = Column(String(200), nullable=False)
    player_key = Column(String(50))  # Yahoo player key if known
    team = Column(String(10))  # NHL team abbreviation
    position = Column(String(20))  # Player position(s)
    reason = Column(String(200))  # Why user is watching (optional)
    last_status = Column(String(50))  # Last known status (for change detection)
    last_checked = Column(DateTime)  # When we last checked this player
    created_at = Column(DateTime, default=datetime.utcnow)

    def __repr__(self) -> str:
        return f"<WatchList(player='{self.player_name}', team='{self.team}')>"


class AlertHistory(Base):
    """Alert history model - stores previously shown alerts to avoid duplicates."""

    __tablename__ = "alert_history"

    id = Column(Integer, primary_key=True)
    alert_type = Column(String(50), nullable=False)  # 'injury_change', 'now_available', 'low_games'
    player_name = Column(String(200), nullable=False)
    message = Column(Text, nullable=False)
    alert_hash = Column(String(100), unique=True, index=True)  # Hash to prevent duplicate alerts
    created_at = Column(DateTime, default=datetime.utcnow)

    def __repr__(self) -> str:
        return f"<AlertHistory(type='{self.alert_type}', player='{self.player_name}')>"
