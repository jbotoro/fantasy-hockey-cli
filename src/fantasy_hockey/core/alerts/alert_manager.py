"""Alert manager for tracking player changes and generating notifications."""

import hashlib
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import List, Optional, Dict

from fantasy_hockey.db.connection import get_db_session
from fantasy_hockey.db.models import WatchList, AlertHistory
from fantasy_hockey.services.yahoo_data_service import YahooDataService
from fantasy_hockey.services.schedule_service import ScheduleService
from fantasy_hockey.core.models import PlayerStats
from fantasy_hockey.utils.logger import get_logger

logger = get_logger(__name__)


@dataclass
class Alert:
    """Represents an alert to show the user."""
    alert_type: str  # 'injury_change', 'now_available', 'low_games', 'status_change'
    player_name: str
    team: str
    message: str
    priority: str  # 'high', 'medium', 'low'
    details: Optional[str] = None


class AlertManager:
    """Manages player watch lists and generates alerts."""

    def __init__(self):
        """Initialize alert manager."""
        self.yahoo_service = YahooDataService()
        self.schedule_service = ScheduleService()

    # =========================================================================
    # Watch List Management
    # =========================================================================

    def add_to_watch_list(
        self,
        player_name: str,
        team: Optional[str] = None,
        position: Optional[str] = None,
        reason: Optional[str] = None,
        player_key: Optional[str] = None,
    ) -> bool:
        """
        Add a player to the watch list.

        Args:
            player_name: Name of the player
            team: NHL team abbreviation (optional)
            position: Player position (optional)
            reason: Why user is watching (optional)
            player_key: Yahoo player key if known (optional)

        Returns:
            True if added, False if already exists
        """
        with get_db_session() as session:
            # Check if already watching
            existing = session.query(WatchList).filter(
                WatchList.player_name.ilike(player_name)
            ).first()

            if existing:
                logger.info(f"Already watching {player_name}")
                return False

            watch_entry = WatchList(
                player_name=player_name,
                team=team,
                position=position,
                reason=reason,
                player_key=player_key,
                created_at=datetime.utcnow()
            )
            session.add(watch_entry)
            logger.info(f"Added {player_name} to watch list")
            return True

    def remove_from_watch_list(self, player_name: str) -> bool:
        """
        Remove a player from the watch list.

        Args:
            player_name: Name of the player

        Returns:
            True if removed, False if not found
        """
        with get_db_session() as session:
            entry = session.query(WatchList).filter(
                WatchList.player_name.ilike(player_name)
            ).first()

            if entry:
                session.delete(entry)
                logger.info(f"Removed {player_name} from watch list")
                return True

            logger.info(f"{player_name} not in watch list")
            return False

    def get_watch_list(self) -> List[Dict]:
        """
        Get all players in the watch list.

        Returns:
            List of watch list entries as dictionaries
        """
        with get_db_session() as session:
            entries = session.query(WatchList).order_by(WatchList.created_at.desc()).all()
            return [
                {
                    "player_name": e.player_name,
                    "team": e.team,
                    "position": e.position,
                    "reason": e.reason,
                    "last_status": e.last_status,
                    "last_checked": e.last_checked,
                    "created_at": e.created_at,
                }
                for e in entries
            ]

    def clear_watch_list(self) -> int:
        """
        Clear all entries from the watch list.

        Returns:
            Number of entries removed
        """
        with get_db_session() as session:
            count = session.query(WatchList).delete()
            logger.info(f"Cleared {count} entries from watch list")
            return count

    # =========================================================================
    # Alert Generation
    # =========================================================================

    def check_alerts(self, include_roster: bool = True, include_watch_list: bool = True) -> List[Alert]:
        """
        Check for new alerts.

        Args:
            include_roster: Check roster players for injury changes and low games
            include_watch_list: Check watch list players for availability

        Returns:
            List of new alerts
        """
        alerts = []

        if not self.yahoo_service.is_authenticated():
            logger.warning("Not authenticated - cannot check alerts")
            return alerts

        try:
            if include_roster:
                # Check roster players
                roster = self.yahoo_service.get_roster()
                alerts.extend(self._check_injury_changes(roster))
                alerts.extend(self._check_low_games(roster))

            if include_watch_list:
                # Check watch list players
                alerts.extend(self._check_watch_list_availability())

        except Exception as e:
            logger.error(f"Error checking alerts: {e}")

        # Filter out already-shown alerts
        new_alerts = self._filter_seen_alerts(alerts)

        return new_alerts

    def _check_injury_changes(self, roster: List[PlayerStats]) -> List[Alert]:
        """Check for injury status changes on roster players."""
        alerts = []

        # Status priority (for determining if change is good or bad)
        status_priority = {
            "Healthy": 0,
            None: 0,
            "": 0,
            "DTD": 1,
            "O": 2,
            "IR": 3,
            "IR+": 3,
            "IR-LT": 4,
        }

        with get_db_session() as session:
            for player in roster:
                if not player.status or player.status in ["Healthy", "NA", ""]:
                    # Check if player was previously injured
                    history = session.query(AlertHistory).filter(
                        AlertHistory.player_name == player.player_name,
                        AlertHistory.alert_type == "injury_change",
                        AlertHistory.created_at > datetime.utcnow() - timedelta(days=7)
                    ).first()

                    if history and "injured" in history.message.lower():
                        # Player recovered!
                        alerts.append(Alert(
                            alert_type="injury_change",
                            player_name=player.player_name,
                            team=player.team,
                            message=f"{player.player_name} is now HEALTHY!",
                            priority="high",
                            details="Consider activating from IR if applicable"
                        ))
                else:
                    # Player has injury status
                    current_status = player.status

                    # Check if this is a new or worsening injury
                    prev_status = self._get_previous_status(player.player_name)

                    if prev_status is None:
                        # New injury
                        alerts.append(Alert(
                            alert_type="injury_change",
                            player_name=player.player_name,
                            team=player.team,
                            message=f"{player.player_name} is now {current_status}",
                            priority="high" if current_status in ["IR", "IR+", "O"] else "medium",
                            details="Consider IR stash or replacement"
                        ))
                    elif status_priority.get(current_status, 0) != status_priority.get(prev_status, 0):
                        # Status changed
                        if status_priority.get(current_status, 0) < status_priority.get(prev_status, 0):
                            # Improving
                            alerts.append(Alert(
                                alert_type="injury_change",
                                player_name=player.player_name,
                                team=player.team,
                                message=f"{player.player_name}: {prev_status} → {current_status} (improving)",
                                priority="medium",
                                details="Monitor for return"
                            ))
                        else:
                            # Worsening
                            alerts.append(Alert(
                                alert_type="injury_change",
                                player_name=player.player_name,
                                team=player.team,
                                message=f"{player.player_name}: {prev_status} → {current_status} (worsening)",
                                priority="high",
                                details="Consider replacement"
                            ))

                    # Update stored status
                    self._update_player_status(player.player_name, current_status)

        return alerts

    def _check_low_games(self, roster: List[PlayerStats]) -> List[Alert]:
        """Check for roster players with 0 games remaining this week."""
        alerts = []

        try:
            # Get schedule for roster teams
            player_games = self.schedule_service.get_games_for_players(roster)

            for player in roster:
                games_remaining = player_games.get(player.team, 0)

                if games_remaining == 0:
                    # Skip bench/IR players
                    if player.selected_position in ["BN", "IR", "IR+"]:
                        continue

                    alerts.append(Alert(
                        alert_type="low_games",
                        player_name=player.player_name,
                        team=player.team,
                        message=f"{player.player_name} has 0 games remaining this week",
                        priority="medium",
                        details=f"Position: {player.selected_position} - Consider benching"
                    ))

        except Exception as e:
            logger.error(f"Error checking low games: {e}")

        return alerts

    def _check_watch_list_availability(self) -> List[Alert]:
        """Check if any watch list players are now available."""
        alerts = []

        watch_list = self.get_watch_list()
        if not watch_list:
            return alerts

        try:
            # Get free agents
            free_agents = self.yahoo_service.get_free_agents(count=200)

            # Create lookup by name
            fa_names = {fa.player_name.lower(): fa for fa in free_agents}

            for watched in watch_list:
                player_name_lower = watched["player_name"].lower()

                # Check if watched player is now a free agent
                if player_name_lower in fa_names:
                    fa = fa_names[player_name_lower]
                    alerts.append(Alert(
                        alert_type="now_available",
                        player_name=watched["player_name"],
                        team=fa.team,
                        message=f"🎯 {watched['player_name']} is now AVAILABLE!",
                        priority="high",
                        details=watched.get("reason") or "Player on your watch list"
                    ))

        except Exception as e:
            logger.error(f"Error checking watch list availability: {e}")

        return alerts

    def _get_previous_status(self, player_name: str) -> Optional[str]:
        """Get the previously stored status for a player."""
        with get_db_session() as session:
            # Check watch list first
            watch = session.query(WatchList).filter(
                WatchList.player_name.ilike(player_name)
            ).first()
            if watch and watch.last_status:
                return watch.last_status

            # Check alert history
            history = session.query(AlertHistory).filter(
                AlertHistory.player_name == player_name,
                AlertHistory.alert_type == "injury_change"
            ).order_by(AlertHistory.created_at.desc()).first()

            if history:
                # Extract status from message
                if "now IR" in history.message or "→ IR" in history.message:
                    return "IR"
                elif "now DTD" in history.message or "→ DTD" in history.message:
                    return "DTD"
                elif "now O" in history.message or "→ O" in history.message:
                    return "O"

        return None

    def _update_player_status(self, player_name: str, status: str) -> None:
        """Update the stored status for a player."""
        with get_db_session() as session:
            watch = session.query(WatchList).filter(
                WatchList.player_name.ilike(player_name)
            ).first()
            if watch:
                watch.last_status = status
                watch.last_checked = datetime.utcnow()

    def _filter_seen_alerts(self, alerts: List[Alert]) -> List[Alert]:
        """Filter out alerts that have already been shown."""
        new_alerts = []

        with get_db_session() as session:
            for alert in alerts:
                # Create hash of alert
                alert_hash = hashlib.md5(
                    f"{alert.alert_type}:{alert.player_name}:{alert.message}".encode()
                ).hexdigest()

                # Check if already shown (within last 24 hours for most, 7 days for watch list)
                cutoff = datetime.utcnow() - timedelta(
                    days=7 if alert.alert_type == "now_available" else 1
                )

                existing = session.query(AlertHistory).filter(
                    AlertHistory.alert_hash == alert_hash,
                    AlertHistory.created_at > cutoff
                ).first()

                if not existing:
                    # Record this alert
                    history = AlertHistory(
                        alert_type=alert.alert_type,
                        player_name=alert.player_name,
                        message=alert.message,
                        alert_hash=alert_hash
                    )
                    session.add(history)
                    new_alerts.append(alert)

        return new_alerts

    def clear_alert_history(self, days_old: int = 0) -> int:
        """
        Clear alert history.

        Args:
            days_old: Only clear alerts older than this many days (0 = all)

        Returns:
            Number of entries cleared
        """
        with get_db_session() as session:
            if days_old > 0:
                cutoff = datetime.utcnow() - timedelta(days=days_old)
                count = session.query(AlertHistory).filter(
                    AlertHistory.created_at < cutoff
                ).delete()
            else:
                count = session.query(AlertHistory).delete()

            logger.info(f"Cleared {count} alert history entries")
            return count
