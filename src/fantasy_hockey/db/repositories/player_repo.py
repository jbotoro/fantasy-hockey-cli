"""Player repository for database operations."""

from datetime import date
from typing import List, Optional

from sqlalchemy import select
from sqlalchemy.orm import Session, joinedload

from fantasy_hockey.db.models import Player, PlayerStats
from fantasy_hockey.db.repositories.base import BaseRepository


class PlayerRepository(BaseRepository[Player]):
    """Repository for Player model operations."""

    def __init__(self, session: Session):
        """Initialize player repository."""
        super().__init__(Player, session)

    def get_by_yahoo_id(self, yahoo_player_id: str) -> Optional[Player]:
        """
        Get player by Yahoo player ID.

        Args:
            yahoo_player_id: Yahoo fantasy player ID

        Returns:
            Player instance or None
        """
        query = select(Player).where(Player.yahoo_player_id == yahoo_player_id)
        result = self.session.execute(query)
        return result.scalar_one_or_none()

    def get_by_nhl_id(self, nhl_player_id: str) -> Optional[Player]:
        """
        Get player by NHL player ID.

        Args:
            nhl_player_id: NHL API player ID

        Returns:
            Player instance or None
        """
        query = select(Player).where(Player.nhl_player_id == nhl_player_id)
        result = self.session.execute(query)
        return result.scalar_one_or_none()

    def get_by_name(self, name: str) -> List[Player]:
        """
        Search players by name (case-insensitive, partial match).

        Args:
            name: Player name to search

        Returns:
            List of matching players
        """
        query = select(Player).where(Player.name.ilike(f"%{name}%"))
        result = self.session.execute(query)
        return list(result.scalars().all())

    def get_by_team(self, team: str) -> List[Player]:
        """
        Get all players on a specific NHL team.

        Args:
            team: NHL team abbreviation (e.g., 'TOR', 'BOS')

        Returns:
            List of players
        """
        query = select(Player).where(Player.team == team.upper())
        result = self.session.execute(query)
        return list(result.scalars().all())

    def get_active_players(self) -> List[Player]:
        """
        Get all active players.

        Returns:
            List of active players
        """
        query = select(Player).where(Player.status == "Active")
        result = self.session.execute(query)
        return list(result.scalars().all())

    def get_with_stats(self, player_id: int) -> Optional[Player]:
        """
        Get player with all associated stats eagerly loaded.

        Args:
            player_id: Player ID

        Returns:
            Player instance with stats or None
        """
        query = (
            select(Player)
            .where(Player.id == player_id)
            .options(joinedload(Player.stats))
        )
        result = self.session.execute(query)
        return result.scalar_one_or_none()

    def upsert(self, yahoo_player_id: str, **kwargs) -> Player:
        """
        Insert or update a player by Yahoo ID.

        Args:
            yahoo_player_id: Yahoo fantasy player ID
            **kwargs: Player attributes

        Returns:
            Player instance
        """
        player = self.get_by_yahoo_id(yahoo_player_id)

        if player:
            # Update existing player
            return self.update(player, **kwargs)
        else:
            # Create new player
            kwargs["yahoo_player_id"] = yahoo_player_id
            return self.create(**kwargs)
