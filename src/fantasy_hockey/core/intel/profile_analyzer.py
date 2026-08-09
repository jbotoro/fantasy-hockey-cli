"""Manager Profile analyzer (spec §2, issue I.6).

Stateless recompute of the five v1 signals from observations, each with an
evidence count. Profiles weight the last INTEL_PROFILE_SEASON_WINDOW seasons;
synthetic per-season managers never merge across seasons (their keys differ
by construction).
"""

import statistics
from dataclasses import dataclass, field
from typing import Dict, List, Set

from sqlalchemy.orm import Session

from fantasy_hockey.config.constants import INTEL_PROFILE_SEASON_WINDOW
from fantasy_hockey.db.intel_models import (
    IntelMatchupResult,
    IntelTeamSeason,
    IntelTransaction,
)
from fantasy_hockey.utils.logger import get_logger

logger = get_logger(__name__)

ADD_TRANSACTION_TYPES = ("add", "add/drop")


@dataclass(frozen=True)
class ManagerProfile:
    """One manager's tendency record. Every signal carries evidence counts."""

    manager_guid: str
    display_name: str
    seasons: tuple

    # Streaming
    streaming_adds_per_week: float
    n_weeks_observed: int
    n_adds: int

    # FAAB
    avg_faab_bid: float
    n_faab_bids: int

    # Category build (win rate per category) and strength (z vs league)
    category_build: Dict[str, float] = field(default_factory=dict, hash=False)
    category_strength: Dict[str, float] = field(default_factory=dict, hash=False)

    # Trades
    trade_count: int = 0
    trade_partners: tuple = ()

    def __eq__(self, other: object) -> bool:  # dict fields break frozen eq
        if not isinstance(other, ManagerProfile):
            return NotImplemented
        return self.__dict__ == other.__dict__


class ManagerProfileAnalyzer:
    """Compute Manager Profiles for every manager active in the window."""

    def compute(
        self, session: Session, current_season: str
    ) -> Dict[str, ManagerProfile]:
        window = self._season_window(current_season)

        team_seasons = (
            session.query(IntelTeamSeason)
            .filter(IntelTeamSeason.season.in_(window))
            .all()
        )
        if not team_seasons:
            return {}

        teams_by_manager: Dict[str, List[IntelTeamSeason]] = {}
        manager_of_team: Dict[str, str] = {}
        for ts in team_seasons:
            teams_by_manager.setdefault(ts.manager_guid, []).append(ts)
            manager_of_team[ts.team_key] = ts.manager_guid

        results = (
            session.query(IntelMatchupResult)
            .filter(IntelMatchupResult.season.in_(window))
            .all()
        )
        transactions = (
            session.query(IntelTransaction)
            .filter(IntelTransaction.season.in_(window))
            .all()
        )

        league_values = self._league_category_values(results)

        profiles: Dict[str, ManagerProfile] = {}
        for guid, teams in teams_by_manager.items():
            profiles[guid] = self._profile_for(
                guid, teams, results, transactions, manager_of_team, league_values
            )
        return profiles

    @staticmethod
    def _season_window(current_season: str) -> List[str]:
        latest = int(current_season)
        return [
            str(latest - offset) for offset in range(INTEL_PROFILE_SEASON_WINDOW)
        ]

    @staticmethod
    def _league_category_values(
        results: List[IntelMatchupResult],
    ) -> Dict[str, List[float]]:
        values: Dict[str, List[float]] = {}
        for row in results:
            if row.value is not None:
                values.setdefault(row.category, []).append(row.value)
        return values

    def _profile_for(
        self,
        guid: str,
        teams: List[IntelTeamSeason],
        results: List[IntelMatchupResult],
        transactions: List[IntelTransaction],
        manager_of_team: Dict[str, str],
        league_values: Dict[str, List[float]],
    ) -> ManagerProfile:
        team_keys: Set[str] = {ts.team_key for ts in teams}

        own_results = [r for r in results if r.team_key in team_keys]
        weeks_observed = {(r.season, r.week) for r in own_results}
        n_weeks = len(weeks_observed)

        # Streaming: adds landing on this manager's teams
        adds = [
            t for t in transactions
            if t.type in ADD_TRANSACTION_TYPES
            and t.destination_team_key in team_keys
        ]
        adds_per_week = len(adds) / n_weeks if n_weeks else 0.0

        # FAAB
        bids = [t.faab_bid for t in adds if t.faab_bid is not None]
        avg_bid = statistics.mean(bids) if bids else 0.0

        # Category build (win rate) and strength (z of mean vs league)
        build: Dict[str, float] = {}
        strength: Dict[str, float] = {}
        by_category: Dict[str, List[IntelMatchupResult]] = {}
        for row in own_results:
            by_category.setdefault(row.category, []).append(row)

        for category, rows in by_category.items():
            decided = [r for r in rows if r.outcome in ("won", "lost")]
            if decided:
                build[category] = sum(
                    1 for r in decided if r.outcome == "won"
                ) / len(decided)

            pool = league_values.get(category, [])
            own = [r.value for r in rows if r.value is not None]
            if own and len(pool) >= 2:
                pool_mean = statistics.mean(pool)
                pool_std = statistics.pstdev(pool)
                if pool_std > 0:
                    strength[category] = (
                        statistics.mean(own) - pool_mean
                    ) / pool_std

        # Trades: any movement touching this manager's teams; partners are the
        # managers on the other side
        trade_keys: Set[str] = set()
        partners: Set[str] = set()
        for t in transactions:
            if t.type != "trade":
                continue
            source_ours = t.source_team_key in team_keys
            dest_ours = t.destination_team_key in team_keys
            if not (source_ours or dest_ours):
                continue
            trade_keys.add(t.transaction_key)
            other_key = t.destination_team_key if source_ours else t.source_team_key
            other_guid = manager_of_team.get(other_key)
            if other_guid and other_guid != guid:
                partners.add(other_guid)

        display_name = next(
            (ts.team_name for ts in sorted(teams, key=lambda t: t.season, reverse=True)),
            guid,
        )

        return ManagerProfile(
            manager_guid=guid,
            display_name=display_name,
            seasons=tuple(sorted({ts.season for ts in teams})),
            streaming_adds_per_week=adds_per_week,
            n_weeks_observed=n_weeks,
            n_adds=len(adds),
            avg_faab_bid=avg_bid,
            n_faab_bids=len(bids),
            category_build=build,
            category_strength=strength,
            trade_count=len(trade_keys),
            trade_partners=tuple(sorted(partners)),
        )
