"""Service for fetching actual games played from NHL API."""

from typing import Dict, Optional, List, Tuple
from datetime import datetime

from fantasy_hockey.api.nhl.client import NHLAPIClient
from fantasy_hockey.services.player_id_mapper import PlayerIDMapper
from fantasy_hockey.services.cache_manager import CacheManager
from fantasy_hockey.utils.logger import get_logger

logger = get_logger(__name__)


class GamesPlayedService:
    """Fetches actual games played for NHL players from NHL API."""

    def __init__(self):
        """Initialize games played service."""
        self.nhl_client = NHLAPIClient()
        self.player_id_mapper = PlayerIDMapper()
        self.cache = CacheManager()

    def get_games_played(
        self, player_name: str, team_abbrev: Optional[str] = None, season: Optional[str] = None
    ) -> Optional[int]:
        """
        Get actual games played for a player this season.

        Args:
            player_name: Player's full name (e.g., "Connor McDavid")
            team_abbrev: Optional team abbreviation for disambiguation (e.g., "EDM")
            season: Optional season string (e.g., "20242025"), current season if None

        Returns:
            Games played count or None if not found
        """
        # Get current season if not specified
        if not season:
            season = self.nhl_client.get_current_season()

        # Create cache key
        cache_key = f"games_played:{player_name}:{team_abbrev or 'any'}:{season}"

        # Check cache first
        cached_gp = self.cache.get(cache_key, cache_type="games_played")
        if cached_gp is not None:
            logger.debug(f"Cache hit for games played: {player_name} -> {cached_gp}")
            return cached_gp

        # Get NHL player ID
        nhl_player_id = self.player_id_mapper.get_nhl_player_id(player_name, team_abbrev)
        if not nhl_player_id:
            logger.debug(f"Could not find NHL player ID for: {player_name} ({team_abbrev})")
            # Cache the miss to avoid repeated lookups
            self.cache.set(cache_key, None, cache_type="games_played")
            return None

        # Fetch game log from NHL API
        try:
            game_log = self.nhl_client.get_player_game_log(nhl_player_id, season, game_type=2)

            if not game_log:
                logger.debug(f"No game log found for player {player_name} (ID: {nhl_player_id})")
                # Cache 0 games played (player might be injured all season)
                self.cache.set(cache_key, 0, cache_type="games_played")
                return 0

            # Count games played
            games_played = len(game_log)
            logger.info(f"Player {player_name} has played {games_played} games this season")

            # Cache the result
            self.cache.set(cache_key, games_played, cache_type="games_played")
            return games_played

        except Exception as e:
            # Don't log ERROR for expected failures
            if "404" in str(e) or "not found" in str(e).lower():
                logger.debug(f"Games played not available for {player_name}: {e}")
            else:
                logger.error(f"Failed to get games played for {player_name}: {e}")
            return None

    def batch_get_games_played(
        self, players: List[Tuple[str, Optional[str]]], season: Optional[str] = None
    ) -> Dict[str, Optional[int]]:
        """
        Get games played for multiple players efficiently.

        Args:
            players: List of (player_name, team_abbrev) tuples
            season: Optional season string (e.g., "20242025"), current season if None

        Returns:
            Dictionary mapping player names to games played counts
        """
        result = {}

        for player_name, team_abbrev in players:
            games_played = self.get_games_played(player_name, team_abbrev, season)
            result[player_name] = games_played

        successful_count = sum(1 for v in result.values() if v is not None)
        logger.info(
            f"Retrieved games played for {successful_count}/{len(players)} players"
        )

        return result

    def get_games_played_with_fallback(
        self,
        player_name: str,
        team_abbrev: Optional[str] = None,
        season: Optional[str] = None,
        stats: Optional[Dict] = None,
    ) -> int:
        """
        Get games played with intelligent fallback estimation.

        Args:
            player_name: Player's full name
            team_abbrev: Optional team abbreviation
            season: Optional season string
            stats: Optional player stats dict for fallback estimation

        Returns:
            Games played count (actual or estimated)
        """
        # Try to get actual games played
        games_played = self.get_games_played(player_name, team_abbrev, season)

        if games_played is not None:
            return games_played

        # Fallback estimation if NHL API fails
        if stats:
            estimated_gp = self._estimate_games_played(stats)
            logger.debug(
                f"Using estimated games played for {player_name}: {estimated_gp} "
                f"(NHL API lookup failed)"
            )
            return estimated_gp

        # Last resort: return a conservative estimate
        logger.warning(
            f"No games played data available for {player_name}, using conservative estimate"
        )
        return 20  # Conservative estimate (half a season)

    def _estimate_games_played(self, stats: Dict) -> int:
        """
        Estimate games played from player statistics.

        Uses heuristics based on counting stats to estimate games played
        when NHL API data is unavailable.

        Args:
            stats: Player stats dictionary with counting stats

        Returns:
            Estimated games played
        """
        # Get relevant counting stats
        goals = stats.get("goals", 0)
        assists = stats.get("assists", 0)
        points = stats.get("points", 0)
        shots = stats.get("shots", 0)
        hits = stats.get("hits", 0)
        blocks = stats.get("blocks", 0)

        # If player has no stats, assume 0 games
        if not any([goals, assists, points, shots, hits, blocks]):
            return 0

        # League average stats per game (approximate 2024-25 season)
        AVG_POINTS_PER_GAME = 0.6   # ~50 points per 82 games
        AVG_SHOTS_PER_GAME = 2.0    # ~165 shots per 82 games
        AVG_HITS_PER_GAME = 1.2     # ~100 hits per 82 games
        AVG_BLOCKS_PER_GAME = 0.8   # ~65 blocks per 82 games

        # Calculate estimates from different stats
        estimates = []

        if points > 0:
            estimates.append(points / AVG_POINTS_PER_GAME)

        if shots > 0:
            estimates.append(shots / AVG_SHOTS_PER_GAME)

        if hits > 10:  # Only use if player has meaningful hit totals
            estimates.append(hits / AVG_HITS_PER_GAME)

        if blocks > 10:  # Only use if player has meaningful block totals
            estimates.append(blocks / AVG_BLOCKS_PER_GAME)

        # If we have estimates, use the median
        if estimates:
            estimates.sort()
            median_idx = len(estimates) // 2
            estimated_gp = int(estimates[median_idx])

            # Cap at reasonable range (1-82 games)
            estimated_gp = max(1, min(82, estimated_gp))

            logger.debug(
                f"Estimated games played from stats: {estimated_gp} "
                f"(estimates: {[int(e) for e in estimates]})"
            )

            return estimated_gp

        # If no valid estimates, return conservative default
        return 20

    def clear_cache(self, season: Optional[str] = None):
        """
        Clear games played cache.

        Args:
            season: Optional season to clear, all seasons if None
        """
        logger.info(f"Clearing games played cache for season: {season or 'all'}")
        # Note: CacheManager doesn't have a clear_by_type method yet
        # This is a placeholder for future implementation
        pass
