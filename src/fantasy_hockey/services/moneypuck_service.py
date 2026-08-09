"""MoneyPuck advanced stats data service.

Fetches and caches expected goals (xG) and Goals Saved Above Expected (GSAx)
data from MoneyPuck's public CSV downloads.
"""

import io
import unicodedata
from difflib import get_close_matches
from typing import Dict, Optional

import pandas as pd
import requests

from fantasy_hockey.config.constants import (
    MONEYPUCK_CACHE_TTL,
    MONEYPUCK_GOALIE_CSV_URL,
    MONEYPUCK_SKATER_CSV_URL,
)
from fantasy_hockey.services.moneypuck_models import (
    MoneyPuckGoalieStats,
    MoneyPuckSkaterStats,
)
from fantasy_hockey.utils.logger import get_logger

logger = get_logger(__name__)


def _normalize_name(name: str) -> str:
    """Normalize player name for matching (strip accents, lowercase)."""
    nfkd = unicodedata.normalize("NFKD", name)
    ascii_name = nfkd.encode("ASCII", "ignore").decode("ASCII")
    return ascii_name.lower().strip()


class MoneyPuckService:
    """Fetch and cache MoneyPuck advanced stats (xG, GSAx)."""

    def __init__(self, season: str = "2025") -> None:
        """
        Initialize MoneyPuck service.

        Args:
            season: NHL season year (e.g., "2025" for 2024-25 season)
        """
        self.season = season
        self._skater_cache: Optional[pd.DataFrame] = None
        self._goalie_cache: Optional[pd.DataFrame] = None
        self._skater_lookup: Dict[str, MoneyPuckSkaterStats] = {}
        self._goalie_lookup: Dict[str, MoneyPuckGoalieStats] = {}

    def fetch_skater_stats(self) -> pd.DataFrame:
        """
        Fetch skater stats CSV from MoneyPuck.

        Returns:
            DataFrame with skater stats, or empty DataFrame on error.
        """
        if self._skater_cache is not None:
            return self._skater_cache

        url = MONEYPUCK_SKATER_CSV_URL.format(season=self.season)
        logger.info(f"Fetching MoneyPuck skater data: {url}")

        try:
            response = requests.get(url, timeout=30)
            response.raise_for_status()
            df = pd.read_csv(io.StringIO(response.text))

            # Filter to all-situations totals
            if "situation" in df.columns:
                df = df[df["situation"] == "all"].copy()

            self._skater_cache = df
            self._build_skater_lookup(df)
            logger.info(f"Loaded {len(df)} skater records from MoneyPuck")
            return df

        except requests.RequestException as e:
            logger.warning(f"Failed to fetch MoneyPuck skater data: {e}")
            return pd.DataFrame()
        except (pd.errors.ParserError, ValueError) as e:
            logger.warning(f"Failed to parse MoneyPuck skater CSV: {e}")
            return pd.DataFrame()

    def fetch_goalie_stats(self) -> pd.DataFrame:
        """
        Fetch goalie stats CSV from MoneyPuck.

        Returns:
            DataFrame with goalie stats, or empty DataFrame on error.
        """
        if self._goalie_cache is not None:
            return self._goalie_cache

        url = MONEYPUCK_GOALIE_CSV_URL.format(season=self.season)
        logger.info(f"Fetching MoneyPuck goalie data: {url}")

        try:
            response = requests.get(url, timeout=30)
            response.raise_for_status()
            df = pd.read_csv(io.StringIO(response.text))

            if "situation" in df.columns:
                df = df[df["situation"] == "all"].copy()

            self._goalie_cache = df
            self._build_goalie_lookup(df)
            logger.info(f"Loaded {len(df)} goalie records from MoneyPuck")
            return df

        except requests.RequestException as e:
            logger.warning(f"Failed to fetch MoneyPuck goalie data: {e}")
            return pd.DataFrame()
        except (pd.errors.ParserError, ValueError) as e:
            logger.warning(f"Failed to parse MoneyPuck goalie CSV: {e}")
            return pd.DataFrame()

    def get_player_xg(
        self, player_name: str, team: Optional[str] = None
    ) -> Optional[MoneyPuckSkaterStats]:
        """
        Look up a player's xG data.

        Args:
            player_name: Player name to search for
            team: Optional team abbreviation for disambiguation

        Returns:
            MoneyPuckSkaterStats or None if not found
        """
        if not self._skater_lookup:
            self.fetch_skater_stats()

        normalized = _normalize_name(player_name)

        # Exact match first
        if normalized in self._skater_lookup:
            return self._skater_lookup[normalized]

        # Fuzzy match fallback
        candidates = list(self._skater_lookup.keys())
        matches = get_close_matches(normalized, candidates, n=3, cutoff=0.8)

        if not matches:
            return None

        # If team provided, filter by team
        if team and len(matches) > 1:
            for match in matches:
                stats = self._skater_lookup[match]
                if stats.team == team:
                    return stats

        return self._skater_lookup[matches[0]]

    def get_goalie_gsax(
        self, player_name: str, team: Optional[str] = None
    ) -> Optional[MoneyPuckGoalieStats]:
        """
        Look up a goalie's GSAx data.

        Args:
            player_name: Goalie name to search for
            team: Optional team abbreviation for disambiguation

        Returns:
            MoneyPuckGoalieStats or None if not found
        """
        if not self._goalie_lookup:
            self.fetch_goalie_stats()

        normalized = _normalize_name(player_name)

        if normalized in self._goalie_lookup:
            return self._goalie_lookup[normalized]

        candidates = list(self._goalie_lookup.keys())
        matches = get_close_matches(normalized, candidates, n=3, cutoff=0.8)

        if not matches:
            return None

        if team and len(matches) > 1:
            for match in matches:
                stats = self._goalie_lookup[match]
                if stats.team == team:
                    return stats

        return self._goalie_lookup[matches[0]]

    def _build_skater_lookup(self, df: pd.DataFrame) -> None:
        """Build normalized name lookup from skater DataFrame."""
        self._skater_lookup.clear()

        name_col = self._find_column(df, ["name", "player", "playerName"])
        team_col = self._find_column(df, ["team", "teamCode"])
        pos_col = self._find_column(df, ["position", "pos"])
        gp_col = self._find_column(df, ["games_played", "GP", "gamesPlayed"])
        goals_col = self._find_column(df, ["I_F_goals", "goals", "G"])
        ixg_col = self._find_column(df, ["I_F_xGoals", "ixG", "xGoals"])
        shots_col = self._find_column(df, ["I_F_shotsOnGoal", "shots", "SOG"])
        icf_col = self._find_column(df, ["I_F_shotAttempts", "icf", "CF"])

        if not all([name_col, gp_col, goals_col, ixg_col]):
            logger.warning("MoneyPuck CSV missing required columns for skaters")
            return

        for _, row in df.iterrows():
            name = str(row.get(name_col, ""))
            normalized = _normalize_name(name)
            if not normalized:
                continue

            self._skater_lookup[normalized] = MoneyPuckSkaterStats(
                player_name=name,
                team=str(row.get(team_col, "")) if team_col else "",
                position=str(row.get(pos_col, "")) if pos_col else "",
                games_played=int(row.get(gp_col, 0)),
                goals=int(row.get(goals_col, 0)),
                ixG=float(row.get(ixg_col, 0.0)),
                shots=int(row.get(shots_col, 0)) if shots_col else 0,
                icf=float(row.get(icf_col, 0.0)) if icf_col else 0.0,
            )

    def _build_goalie_lookup(self, df: pd.DataFrame) -> None:
        """Build normalized name lookup from goalie DataFrame."""
        self._goalie_lookup.clear()

        name_col = self._find_column(df, ["name", "player", "playerName"])
        team_col = self._find_column(df, ["team", "teamCode"])
        gp_col = self._find_column(df, ["games_played", "GP", "gamesPlayed"])
        sa_col = self._find_column(
            df, ["shotsOnGoal", "shots_against", "SA", "OnGoal"]
        )
        ga_col = self._find_column(
            df, ["goals", "goals_against", "GA", "goalsAgainst"]
        )
        xga_col = self._find_column(
            df, ["xGoals", "expected_goals_against", "xGA"]
        )

        if not all([name_col, gp_col, ga_col, xga_col]):
            logger.warning("MoneyPuck CSV missing required columns for goalies")
            return

        for _, row in df.iterrows():
            name = str(row.get(name_col, ""))
            normalized = _normalize_name(name)
            if not normalized:
                continue

            ga = float(row.get(ga_col, 0))
            xga = float(row.get(xga_col, 0.0))
            sa = float(row.get(sa_col, 0)) if sa_col else 0

            self._goalie_lookup[normalized] = MoneyPuckGoalieStats(
                player_name=name,
                team=str(row.get(team_col, "")) if team_col else "",
                games_played=int(row.get(gp_col, 0)),
                shots_against=int(sa),
                goals_against=int(ga),
                expected_goals_against=xga,
                gsax=xga - ga,  # Positive = saved more than expected
            )

    @staticmethod
    def _find_column(df: pd.DataFrame, candidates: list[str]) -> Optional[str]:
        """Find the first matching column name from candidates."""
        for col in candidates:
            if col in df.columns:
                return col
        return None
