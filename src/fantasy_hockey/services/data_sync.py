"""Data synchronization service - sync data from APIs to database."""

import json
from datetime import date, datetime, timedelta
from typing import Dict, List, Optional

from fantasy_hockey.api.nhl.client import NHLAPIClient
from fantasy_hockey.api.yahoo.client import YahooFantasyClient
from fantasy_hockey.db.connection import get_db_session
from fantasy_hockey.db.models import League, NHLGame, Player, PlayerStats, Roster, Team
from fantasy_hockey.db.repositories.player_repo import PlayerRepository
from fantasy_hockey.services.cache_manager import cache_manager
from fantasy_hockey.utils.exceptions import DataNotFoundError
from fantasy_hockey.utils.logger import get_logger

logger = get_logger(__name__)


class DataSyncService:
    """Service for synchronizing data from APIs to database."""

    def __init__(self):
        """Initialize data sync service."""
        self.yahoo_client = YahooFantasyClient()
        self.nhl_client = NHLAPIClient()

    def sync_all(self, league_key: str = None) -> Dict[str, int]:
        """
        Sync all data from APIs.

        Args:
            league_key: Optional specific league to sync

        Returns:
            Dictionary with sync statistics
        """
        logger.info("Starting full data sync")
        stats = {
            "leagues_synced": 0,
            "teams_synced": 0,
            "players_synced": 0,
            "rosters_synced": 0,
            "games_synced": 0,
        }

        try:
            # Sync leagues
            if league_key:
                leagues = [{"league_key": league_key}]
            else:
                leagues = self.yahoo_client.get_user_leagues()

            stats["leagues_synced"] = len(leagues)

            for league in leagues:
                league_key = league.get("league_key")
                if not league_key:
                    continue

                logger.info(f"Syncing league: {league_key}")

                # Sync league details
                self.sync_league(league_key)

                # Sync teams in league
                teams_count = self.sync_league_teams(league_key)
                stats["teams_synced"] += teams_count

                # Sync rosters for all teams
                rosters_count = self.sync_league_rosters(league_key)
                stats["rosters_synced"] += rosters_count

            # Sync NHL schedule
            games_count = self.sync_nhl_schedule(days=14)
            stats["games_synced"] = games_count

            logger.info(f"Data sync completed: {stats}")
            return stats

        except Exception as e:
            logger.error(f"Data sync failed: {e}")
            raise

    def sync_league(self, league_key: str) -> League:
        """
        Sync league data from Yahoo.

        Args:
            league_key: Yahoo league key

        Returns:
            League model instance
        """
        logger.info(f"Syncing league: {league_key}")

        # Get from cache or API
        cache_key = f"league_settings:{league_key}"
        league_data = cache_manager.get(cache_key, cache_type="roster")

        if not league_data:
            league_info = self.yahoo_client.get_league_settings(league_key)
            league_data = {
                "league_key": league_key,
                "settings": league_info,
            }
            cache_manager.set(cache_key, league_data, cache_type="roster")

        # Save to database
        with get_db_session() as session:
            league = session.query(League).filter_by(league_key=league_key).first()

            settings_data = league_data.get("settings", {})

            if league:
                # Update existing
                league.scoring_categories = json.dumps(
                    [
                        c["name"]
                        for c in settings_data.get("stat_categories", [])
                        if c.get("enabled")
                    ]
                )
                league.roster_positions = json.dumps(
                    {
                        p["position"]: p["count"]
                        for p in settings_data.get("roster_positions", [])
                    }
                )
                league.settings = json.dumps(settings_data)
            else:
                # Create new
                league = League(
                    league_key=league_key,
                    name="Fantasy Hockey League",
                    scoring_categories=json.dumps(
                        [
                            c["name"]
                            for c in settings_data.get("stat_categories", [])
                            if c.get("enabled")
                        ]
                    ),
                    roster_positions=json.dumps(
                        {
                            p["position"]: p["count"]
                            for p in settings_data.get("roster_positions", [])
                        }
                    ),
                    settings=json.dumps(settings_data),
                )
                session.add(league)

            session.commit()
            session.refresh(league)

        logger.info(f"League synced: {league_key}")
        return league

    def sync_league_teams(self, league_key: str) -> int:
        """
        Sync all teams in a league.

        Args:
            league_key: Yahoo league key

        Returns:
            Number of teams synced
        """
        logger.info(f"Syncing teams for league: {league_key}")

        # Get league from database
        with get_db_session() as session:
            league = session.query(League).filter_by(league_key=league_key).first()

            if not league:
                raise DataNotFoundError(f"League not found: {league_key}")

            # Fetch teams from Yahoo
            # Note: This is simplified - would need proper Yahoo API call
            # For now, return 0 as placeholder
            logger.warning("Team sync not fully implemented - needs Yahoo API call")
            return 0

    def sync_league_rosters(self, league_key: str) -> int:
        """
        Sync rosters for all teams in a league.

        Args:
            league_key: Yahoo league key

        Returns:
            Number of rosters synced
        """
        logger.info(f"Syncing rosters for league: {league_key}")

        # Placeholder - would need to fetch teams first
        logger.warning("Roster sync not fully implemented")
        return 0

    def sync_player(self, yahoo_player_id: str, nhl_player_id: str = None) -> Player:
        """
        Sync player data.

        Args:
            yahoo_player_id: Yahoo player ID
            nhl_player_id: Optional NHL player ID

        Returns:
            Player model instance
        """
        with get_db_session() as session:
            player_repo = PlayerRepository(session)

            # Check if player exists
            player = player_repo.get_by_yahoo_id(yahoo_player_id)

            if player:
                logger.debug(f"Player already exists: {player.name}")
                return player

            # Create new player (simplified - would fetch from API)
            player = player_repo.create(
                yahoo_player_id=yahoo_player_id,
                nhl_player_id=nhl_player_id,
                name="Unknown Player",
                team="N/A",
                positions="[]",
            )

            session.commit()
            session.refresh(player)

        logger.info(f"Player synced: {yahoo_player_id}")
        return player

    def sync_nhl_schedule(
        self, team_abbrev: str = None, days: int = 7
    ) -> int:
        """
        Sync NHL game schedule.

        Args:
            team_abbrev: Optional team filter
            days: Number of days to sync

        Returns:
            Number of games synced
        """
        logger.info(f"Syncing NHL schedule for next {days} days")

        start_date = date.today()
        end_date = start_date + timedelta(days=days)

        # Fetch schedule
        games = self.nhl_client.get_schedule(
            team_abbrev=team_abbrev, start_date=start_date, end_date=end_date
        )

        count = 0
        with get_db_session() as session:
            for game in games:
                # Check if game already exists
                existing = (
                    session.query(NHLGame).filter_by(game_id=str(game.id)).first()
                )

                if existing:
                    # Update status
                    existing.status = game.game_state
                    existing.updated_at = datetime.utcnow()
                else:
                    # Create new
                    nhl_game = NHLGame(
                        game_id=str(game.id),
                        game_date=datetime.strptime(
                            game.game_date, "%Y-%m-%d"
                        ).date(),
                        home_team=game.home_team.get("abbrev", ""),
                        away_team=game.away_team.get("abbrev", ""),
                        status=game.game_state,
                    )
                    session.add(nhl_game)
                    count += 1

            session.commit()

        logger.info(f"NHL schedule synced: {count} new games")
        return count

    def sync_player_stats(
        self, player_id: int, nhl_player_id: int, season: str = None
    ) -> int:
        """
        Sync player statistics from NHL API.

        Args:
            player_id: Database player ID
            nhl_player_id: NHL API player ID
            season: Season (e.g., "20242025")

        Returns:
            Number of stat records synced
        """
        logger.info(f"Syncing stats for NHL player: {nhl_player_id}")

        # Get season if not provided
        if not season:
            season = self.nhl_client.get_current_season()

        # Fetch player stats
        stats_data = self.nhl_client.get_player_stats(nhl_player_id, season)

        # Parse and save stats (simplified for now)
        logger.warning("Player stats sync not fully implemented")
        return 0

    def get_sync_status(self) -> Dict[str, any]:
        """
        Get synchronization status.

        Returns:
            Dictionary with sync status information
        """
        with get_db_session() as session:
            stats = {
                "total_players": session.query(Player).count(),
                "total_leagues": session.query(League).count(),
                "total_teams": session.query(Team).count(),
                "total_rosters": session.query(Roster).count(),
                "total_games": session.query(NHLGame).count(),
                "total_stats": session.query(PlayerStats).count(),
                "last_sync": None,  # Would track this separately
            }

        return stats

    def clear_all_data(self) -> None:
        """Clear all synced data (WARNING: Destructive!)."""
        logger.warning("Clearing all synced data")

        with get_db_session() as session:
            session.query(PlayerStats).delete()
            session.query(Roster).delete()
            session.query(Team).delete()
            session.query(League).delete()
            session.query(NHLGame).delete()
            session.query(Player).delete()
            session.commit()

        # Clear cache
        cache_manager.clear()

        logger.info("All data cleared")


# Global data sync service instance
data_sync_service = DataSyncService()
