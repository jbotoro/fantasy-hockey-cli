"""Service for mapping Yahoo player names to NHL player IDs."""

from typing import Dict, Optional
from difflib import SequenceMatcher

from fantasy_hockey.api.nhl.client import NHLAPIClient
from fantasy_hockey.services.cache_manager import CacheManager
from fantasy_hockey.utils.logger import get_logger

logger = get_logger(__name__)


class PlayerIDMapper:
    """Maps Yahoo Fantasy player names to NHL API player IDs."""

    def __init__(self):
        """Initialize player ID mapper."""
        self.nhl_client = NHLAPIClient()
        self.cache = CacheManager()
        # Player IDs don't change, so cache for 30 days
        self.cache_ttl = 30 * 24 * 3600

    def get_nhl_player_id(
        self, player_name: str, team_abbrev: Optional[str] = None
    ) -> Optional[int]:
        """
        Get NHL player ID from Yahoo player name.

        Args:
            player_name: Player's full name (e.g., "Connor McDavid")
            team_abbrev: Optional team abbreviation for disambiguation (e.g., "EDM")

        Returns:
            NHL player ID or None if not found
        """
        # Create cache key
        cache_key = f"player_id:{player_name}:{team_abbrev or 'any'}"

        # Check cache first
        cached_id = self.cache.get(cache_key, cache_type="player_id_mapping")
        if cached_id is not None:
            logger.debug(f"Cache hit for player ID: {player_name} -> {cached_id}")
            return cached_id

        # Search NHL API
        try:
            logger.debug(f"Searching NHL API for player: {player_name}")
            results = self.nhl_client.search_player(player_name)

            if not results:
                logger.debug(f"No NHL player found for: {player_name}")
                # Cache the miss to avoid repeated searches
                self.cache.set(cache_key, None, cache_type="player_id_mapping", ttl=self.cache_ttl)
                return None

            # Find best match
            best_match = self._find_best_match(player_name, results, team_abbrev)

            if best_match:
                player_id = best_match.get("playerId")
                logger.info(
                    f"Mapped {player_name} ({team_abbrev or 'N/A'}) -> NHL ID {player_id} "
                    f"({best_match.get('name')})"
                )
                # Cache the mapping
                self.cache.set(cache_key, player_id, cache_type="player_id_mapping", ttl=self.cache_ttl)
                return player_id
            else:
                logger.debug(f"No suitable match found for: {player_name}")
                # Cache the miss
                self.cache.set(cache_key, None, cache_type="player_id_mapping", ttl=self.cache_ttl)
                return None

        except Exception as e:
            # Don't log ERROR for 404s - expected for some players
            if "404" in str(e):
                logger.debug(f"Player not in NHL API: {player_name} (404)")
            else:
                logger.error(f"Failed to get NHL player ID for {player_name}: {e}")
            return None

    def _find_best_match(
        self,
        search_name: str,
        results: list,
        team_abbrev: Optional[str] = None,
    ) -> Optional[Dict]:
        """
        Find the best matching player from search results.

        Args:
            search_name: Original search name
            results: List of player search results from NHL API
            team_abbrev: Optional team abbreviation for filtering

        Returns:
            Best matching player dict or None
        """
        if not results:
            return None

        # If only one result, return it
        if len(results) == 1:
            return results[0]

        # Filter by team if provided
        if team_abbrev:
            team_matches = [
                r for r in results
                if r.get("teamAbbrev") == team_abbrev or
                   r.get("lastTeamAbbrev") == team_abbrev
            ]
            if team_matches:
                if len(team_matches) == 1:
                    return team_matches[0]
                # Continue with team-filtered results
                results = team_matches

        # Find closest name match using string similarity
        best_match = None
        best_score = 0.0

        search_name_lower = search_name.lower()

        for result in results:
            result_name = result.get("name", "").lower()

            # Calculate similarity score
            score = SequenceMatcher(None, search_name_lower, result_name).ratio()

            # Bonus for active players
            if result.get("active"):
                score += 0.1

            # Bonus for exact match
            if result_name == search_name_lower:
                score += 0.5

            if score > best_score:
                best_score = score
                best_match = result

        # Require at least 60% similarity
        if best_score < 0.6:
            logger.warning(
                f"Best match for '{search_name}' has low similarity: "
                f"{best_score:.2f} ({best_match.get('name') if best_match else 'None'})"
            )
            return None

        return best_match

    def batch_get_player_ids(
        self, players: list[tuple[str, Optional[str]]]
    ) -> Dict[str, Optional[int]]:
        """
        Get NHL player IDs for multiple players efficiently.

        Args:
            players: List of (player_name, team_abbrev) tuples

        Returns:
            Dictionary mapping player names to NHL IDs
        """
        result = {}

        for player_name, team_abbrev in players:
            player_id = self.get_nhl_player_id(player_name, team_abbrev)
            result[player_name] = player_id

        logger.info(
            f"Mapped {sum(1 for v in result.values() if v is not None)}/{len(players)} "
            f"players to NHL IDs"
        )

        return result

    def clear_cache(self):
        """Clear all player ID mappings from cache."""
        logger.info("Clearing player ID mapping cache")
        # Note: CacheManager doesn't have a clear_by_type method yet
        # This is a placeholder for future implementation
        pass
