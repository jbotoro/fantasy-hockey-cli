"""Shared synthetic-league fixtures for League Intelligence tests.

All intel tests run on synthetic data — never real league captures
(spec §7: the repo is public).
"""

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

from fantasy_hockey.db.intel_models import (
    IntelManager,
    IntelMatchupResult,
    IntelTeamSeason,
    IntelTransaction,
)
from fantasy_hockey.db.models import Base
from fantasy_hockey.services.intel_store import insert_observations


@pytest.fixture
def session():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine)
    session = factory()
    yield session
    session.close()


def seed_manager(session: Session, guid: str, name: str = "", synthetic: bool = False):
    insert_observations(session, IntelManager, [{
        "guid": guid, "display_name": name or guid,
        "is_synthetic": synthetic, "first_season": None, "last_season": None,
    }])


def seed_team_season(
    session: Session, season: str, team_key: str, manager_guid: str,
    league_key: str = "l.1", team_name: str = "",
):
    insert_observations(session, IntelTeamSeason, [{
        "team_key": team_key, "season": season, "league_key": league_key,
        "manager_guid": manager_guid, "team_name": team_name or team_key,
    }])


def seed_matchup_week(
    session: Session, season: str, week: int, team_key: str,
    opponent_team_key: str, category_values: dict,
    opponent_values: dict, is_playoffs: bool = False, is_consolation: bool = False,
):
    """Seed one team's side of one week across categories, outcomes derived."""
    rows = []
    for category, value in category_values.items():
        opp = opponent_values.get(category, 0.0)
        outcome = "won" if value > opp else ("lost" if value < opp else "tied")
        rows.append({
            "season": season, "week": week, "team_key": team_key,
            "opponent_team_key": opponent_team_key, "category": category,
            "value": float(value), "opponent_value": float(opp),
            "outcome": outcome, "is_playoffs": is_playoffs,
            "is_consolation": is_consolation,
        })
    insert_observations(session, IntelMatchupResult, rows)


def seed_add_transaction(
    session: Session, season: str, key_suffix: str, team_key: str,
    timestamp: int = 1730000000, faab_bid=None, txn_type: str = "add/drop",
    player_key: str = None,
):
    insert_observations(session, IntelTransaction, [{
        "season": season, "transaction_key": f"l.1.tr.{key_suffix}",
        "type": txn_type, "timestamp_utc": timestamp,
        "player_key": player_key or f"p.{key_suffix}",
        "source_type": "freeagents", "source_team_key": None,
        "destination_type": "team", "destination_team_key": team_key,
        "faab_bid": faab_bid,
    }])


def seed_trade(
    session: Session, season: str, key_suffix: str,
    from_team: str, to_team: str, timestamp: int = 1730000000,
):
    insert_observations(session, IntelTransaction, [{
        "season": season, "transaction_key": f"l.1.tr.{key_suffix}",
        "type": "trade", "timestamp_utc": timestamp,
        "player_key": f"p.t{key_suffix}",
        "source_type": "team", "source_team_key": from_team,
        "destination_type": "team", "destination_team_key": to_team,
        "faab_bid": None,
    }])
