"""Utility for calculating fantasy league weeks (Monday-Sunday)."""

from datetime import date, datetime, timedelta
from typing import Optional, Tuple

from fantasy_hockey.utils.logger import get_logger

logger = get_logger(__name__)


class LeagueWeekCalculator:
    """Calculate fantasy league weeks based on Monday-Sunday schedule."""

    def __init__(self, season_start_date: Optional[date] = None):
        """
        Initialize league week calculator.

        Args:
            season_start_date: First Monday of the season (auto-detected if not provided)
        """
        # Auto-detect current NHL season start (first Tuesday of October)
        if season_start_date is None:
            current_year = datetime.now().year
            current_month = datetime.now().month

            # Determine which season we're in
            if current_month >= 9:  # September or later = new season starting
                season_year = current_year
            else:  # Before September = previous season
                season_year = current_year - 1

            # NHL seasons typically start first Tuesday of October
            # Use October 7th as approximation (adjust as needed)
            season_start_date = date(season_year, 10, 7)

        self.season_start_date = season_start_date

        # Ensure season starts on a Monday
        if self.season_start_date.weekday() != 0:
            days_to_monday = (7 - self.season_start_date.weekday()) % 7
            if days_to_monday == 0:
                days_to_monday = 7
            self.season_start_date = self.season_start_date - timedelta(days=self.season_start_date.weekday())

        logger.debug(f"League season starts: {self.season_start_date} (Monday)")

    def get_current_week_number(self, reference_date: Optional[date] = None) -> int:
        """
        Get the current week number of the season.

        Args:
            reference_date: Date to calculate week for (defaults to today)

        Returns:
            Week number (1-based)
        """
        ref_date = reference_date or date.today()

        # Calculate days since season start
        days_since_start = (ref_date - self.season_start_date).days

        # Calculate week number (1-based)
        week_number = (days_since_start // 7) + 1

        return max(1, week_number)

    def get_current_week_dates(self, reference_date: Optional[date] = None) -> Tuple[date, date]:
        """
        Get start and end dates for the current league week (Monday-Sunday).

        Args:
            reference_date: Date to calculate week for (defaults to today)

        Returns:
            Tuple of (week_start_date, week_end_date)
        """
        ref_date = reference_date or date.today()

        # Find Monday of this week (weekday 0)
        days_since_monday = ref_date.weekday()  # 0=Mon, 6=Sun
        week_start = ref_date - timedelta(days=days_since_monday)

        # Sunday is 6 days after Monday
        week_end = week_start + timedelta(days=6)

        logger.debug(f"Current week: {week_start} (Mon) to {week_end} (Sun)")
        return (week_start, week_end)

    def get_days_remaining_this_week(self, reference_date: Optional[date] = None) -> Tuple[date, date]:
        """
        Get date range for remaining days in the current week.

        Args:
            reference_date: Date to calculate from (defaults to today)

        Returns:
            Tuple of (start_date, end_date) for remaining days
        """
        ref_date = reference_date or date.today()
        _, week_end = self.get_current_week_dates(ref_date)

        logger.debug(f"Days remaining: {ref_date} to {week_end}")
        return (ref_date, week_end)

    def get_week_dates(self, week_number: int) -> Tuple[date, date]:
        """
        Get start and end dates for a specific week number.

        Args:
            week_number: Week number (1-based)

        Returns:
            Tuple of (week_start_date, week_end_date)
        """
        # Calculate the Monday of the specified week
        days_offset = (week_number - 1) * 7
        week_start = self.season_start_date + timedelta(days=days_offset)
        week_end = week_start + timedelta(days=6)

        logger.debug(f"Week {week_number}: {week_start} (Mon) to {week_end} (Sun)")
        return (week_start, week_end)

    def get_week_for_date(self, target_date: date) -> int:
        """
        Get the week number for a specific date.

        Args:
            target_date: Date to look up

        Returns:
            Week number (1-based)
        """
        return self.get_current_week_number(target_date)

    def days_until_week_end(self, reference_date: Optional[date] = None) -> int:
        """
        Get number of days until the end of the current week.

        Args:
            reference_date: Date to calculate from (defaults to today)

        Returns:
            Number of days remaining (0-6)
        """
        ref_date = reference_date or date.today()
        _, week_end = self.get_current_week_dates(ref_date)

        days_remaining = (week_end - ref_date).days

        return max(0, days_remaining)

    def is_week_complete(self, week_number: int, reference_date: Optional[date] = None) -> bool:
        """
        Check if a specific week is complete.

        Args:
            week_number: Week number to check
            reference_date: Date to check from (defaults to today)

        Returns:
            True if week is complete (Sunday has passed)
        """
        ref_date = reference_date or date.today()
        _, week_end = self.get_week_dates(week_number)

        return ref_date > week_end


# Global instance using default season start
league_week_calculator = LeagueWeekCalculator()
