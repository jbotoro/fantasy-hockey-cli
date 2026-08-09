"""Cache management service for API responses."""

import hashlib
import json
from datetime import datetime, timedelta
from typing import Any, Dict, Optional

from diskcache import Cache

from fantasy_hockey.config.constants import CACHE_TTL, PLAYOFF_CACHE_TTL
from fantasy_hockey.config.settings import settings
from fantasy_hockey.db.connection import get_db_session
from fantasy_hockey.db.models import APICache
from fantasy_hockey.utils.logger import get_logger

logger = get_logger(__name__)


class CacheManager:
    """Manage caching of API responses with multiple storage backends."""

    def __init__(self, use_disk_cache: bool = True, use_db_cache: bool = True):
        """
        Initialize cache manager.

        Args:
            use_disk_cache: Use disk-based cache (fast, local)
            use_db_cache: Use database cache (persistent, queryable)
        """
        self.use_disk_cache = use_disk_cache
        self.use_db_cache = use_db_cache

        # Initialize disk cache
        if use_disk_cache:
            cache_dir = settings.cache_dir
            cache_dir.mkdir(parents=True, exist_ok=True)
            self.disk_cache = Cache(str(cache_dir))
            logger.info(f"Disk cache initialized at {cache_dir}")
        else:
            self.disk_cache = None

    def _get_ttl(self, cache_type: str) -> int:
        """Get TTL for a cache type, using playoff TTLs when playoff mode is active."""
        ttl_source = PLAYOFF_CACHE_TTL if settings.playoff_mode else CACHE_TTL
        return ttl_source.get(cache_type, settings.cache_ttl_seconds)

    def get(
        self, key: str, cache_type: str = "general", use_disk: bool = True
    ) -> Optional[Any]:
        """
        Get cached value.

        Args:
            key: Cache key
            cache_type: Type of cache (for TTL lookup)
            use_disk: Try disk cache first (faster)

        Returns:
            Cached value or None if not found/expired
        """
        # Try disk cache first (faster)
        if use_disk and self.use_disk_cache and self.disk_cache:
            cache_key = self._generate_cache_key(key, cache_type)
            value = self.disk_cache.get(cache_key)

            if value is not None:
                logger.debug(f"Disk cache hit: {key}")
                return value

        # Try database cache
        if self.use_db_cache:
            value = self._get_from_db(key, cache_type)
            if value is not None:
                logger.debug(f"DB cache hit: {key}")

                # Update disk cache for faster future access
                if self.use_disk_cache and self.disk_cache:
                    ttl = self._get_ttl(cache_type)
                    self.disk_cache.set(
                        self._generate_cache_key(key, cache_type), value, expire=ttl
                    )

                return value

        logger.debug(f"Cache miss: {key}")
        return None

    def set(
        self,
        key: str,
        value: Any,
        cache_type: str = "general",
        ttl: Optional[int] = None,
    ) -> None:
        """
        Set cached value.

        Args:
            key: Cache key
            value: Value to cache
            cache_type: Type of cache (for TTL lookup)
            ttl: Optional custom TTL in seconds
        """
        # Determine TTL
        if ttl is None:
            ttl = self._get_ttl(cache_type)

        # Store in disk cache
        if self.use_disk_cache and self.disk_cache:
            cache_key = self._generate_cache_key(key, cache_type)
            self.disk_cache.set(cache_key, value, expire=ttl)
            logger.debug(f"Disk cache set: {key} (TTL: {ttl}s)")

        # Store in database cache
        if self.use_db_cache:
            self._set_in_db(key, value, cache_type, ttl)
            logger.debug(f"DB cache set: {key} (TTL: {ttl}s)")

    def delete(self, key: str, cache_type: str = "general") -> None:
        """
        Delete cached value.

        Args:
            key: Cache key
            cache_type: Type of cache
        """
        # Delete from disk cache
        if self.use_disk_cache and self.disk_cache:
            cache_key = self._generate_cache_key(key, cache_type)
            self.disk_cache.delete(cache_key)

        # Delete from database
        if self.use_db_cache:
            self._delete_from_db(key, cache_type)

        logger.debug(f"Cache deleted: {key}")

    def clear(self, cache_type: Optional[str] = None) -> None:
        """
        Clear cache entries.

        Args:
            cache_type: Optional cache type to clear (all if None)
        """
        # Clear disk cache
        if self.use_disk_cache and self.disk_cache:
            if cache_type:
                # Clear specific type
                prefix = f"{cache_type}:"
                for key in list(self.disk_cache.iterkeys()):
                    if key.startswith(prefix):
                        self.disk_cache.delete(key)
            else:
                # Clear all
                self.disk_cache.clear()

        # Clear database cache
        if self.use_db_cache:
            with get_db_session() as session:
                if cache_type:
                    # Clear entries matching type prefix
                    prefix = f"{cache_type}:%"
                    session.query(APICache).filter(
                        APICache.cache_key.like(prefix)
                    ).delete(synchronize_session=False)
                else:
                    # Clear all
                    session.query(APICache).delete()
                session.commit()

        logger.info(f"Cache cleared: {cache_type or 'all'}")

    def clean_expired(self) -> int:
        """
        Remove expired cache entries from database.

        Returns:
            Number of entries removed
        """
        if not self.use_db_cache:
            return 0

        with get_db_session() as session:
            count = (
                session.query(APICache)
                .filter(APICache.expires_at < datetime.utcnow())
                .delete()
            )
            session.commit()

        if count > 0:
            logger.info(f"Cleaned {count} expired cache entries")

        return count

    def get_stats(self) -> Dict[str, Any]:
        """
        Get cache statistics.

        Returns:
            Dictionary with cache stats
        """
        stats = {"disk_cache": {}, "db_cache": {}}

        # Disk cache stats
        if self.use_disk_cache and self.disk_cache:
            stats["disk_cache"] = {
                "enabled": True,
                "size": len(self.disk_cache),
                "volume": self.disk_cache.volume(),
            }
        else:
            stats["disk_cache"]["enabled"] = False

        # Database cache stats
        if self.use_db_cache:
            with get_db_session() as session:
                total = session.query(APICache).count()
                expired = (
                    session.query(APICache)
                    .filter(APICache.expires_at < datetime.utcnow())
                    .count()
                )

                stats["db_cache"] = {
                    "enabled": True,
                    "total_entries": total,
                    "expired_entries": expired,
                    "active_entries": total - expired,
                }
        else:
            stats["db_cache"]["enabled"] = False

        return stats

    # Private methods

    def _generate_cache_key(self, key: str, cache_type: str) -> str:
        """Generate standardized cache key."""
        return f"{cache_type}:{key}"

    def _get_from_db(self, key: str, cache_type: str) -> Optional[Any]:
        """Get value from database cache."""
        cache_key = self._generate_cache_key(key, cache_type)

        with get_db_session() as session:
            cache_entry = (
                session.query(APICache).filter_by(cache_key=cache_key).first()
            )

            if not cache_entry:
                return None

            # Check expiration
            if cache_entry.expires_at < datetime.utcnow():
                # Expired - delete it
                session.delete(cache_entry)
                session.commit()
                return None

            # Deserialize JSON
            try:
                return json.loads(cache_entry.response_data)
            except json.JSONDecodeError:
                logger.error(f"Failed to deserialize cache entry: {cache_key}")
                return None

    def _set_in_db(
        self, key: str, value: Any, cache_type: str, ttl: int
    ) -> None:
        """Set value in database cache."""
        cache_key = self._generate_cache_key(key, cache_type)
        expires_at = datetime.utcnow() + timedelta(seconds=ttl)

        # Serialize value to JSON
        try:
            response_data = json.dumps(value)
        except (TypeError, ValueError) as e:
            logger.error(f"Failed to serialize cache value: {e}")
            return

        with get_db_session() as session:
            # Check if entry exists
            cache_entry = (
                session.query(APICache).filter_by(cache_key=cache_key).first()
            )

            if cache_entry:
                # Update existing
                cache_entry.response_data = response_data
                cache_entry.expires_at = expires_at
            else:
                # Create new
                cache_entry = APICache(
                    cache_key=cache_key,
                    response_data=response_data,
                    expires_at=expires_at,
                )
                session.add(cache_entry)

            session.commit()

    def _delete_from_db(self, key: str, cache_type: str) -> None:
        """Delete value from database cache."""
        cache_key = self._generate_cache_key(key, cache_type)

        with get_db_session() as session:
            session.query(APICache).filter_by(cache_key=cache_key).delete()
            session.commit()


# Global cache manager instance
cache_manager = CacheManager()
