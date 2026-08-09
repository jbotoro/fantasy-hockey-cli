"""Tests for draft baseline value calculation."""

from fantasy_hockey.core.context import LeagueContext, RosterSlot
from fantasy_hockey.core.draft import DraftPlayerProjection, DraftValueEngine


def test_value_engine_scores_players_for_league_categories():
    context = LeagueContext(
        league_key="427.l.1",
        num_teams=2,
        stat_categories=("G", "A", "SOG", "HIT", "BLK"),
        roster_slots=(RosterSlot("C", 1), RosterSlot("LW", 1), RosterSlot("D", 1)),
    )
    projections = [
        DraftPlayerProjection(
            "427.p.1",
            "Elite Center",
            ("C",),
            category_projections={"G": 45, "A": 70, "SOG": 300, "HIT": 50, "BLK": 30},
        ),
        DraftPlayerProjection(
            "427.p.2",
            "Banger Wing",
            ("LW",),
            category_projections={"G": 25, "A": 35, "SOG": 240, "HIT": 180, "BLK": 55},
        ),
        DraftPlayerProjection(
            "427.p.3",
            "Depth Defense",
            ("D",),
            category_projections={"G": 8, "A": 25, "SOG": 150, "HIT": 120, "BLK": 130},
        ),
    ]

    valued = DraftValueEngine().value_players(projections, context)

    assert valued[0].player_name == "Elite Center"
    assert valued[0].base_value > valued[-1].base_value
    assert set(valued[0].category_z_scores) == {"G", "A", "SOG", "HIT", "BLK"}


def test_value_engine_inverts_gaa_for_goalies():
    context = LeagueContext(
        league_key="427.l.1",
        num_teams=2,
        stat_categories=("W", "SV%", "GAA", "SHO"),
        roster_slots=(RosterSlot("G", 1),),
    )
    projections = [
        DraftPlayerProjection(
            "427.p.10",
            "Good Goalie",
            ("G",),
            category_projections={"W": 35, "SV%": 0.920, "GAA": 2.30, "SHO": 5},
        ),
        DraftPlayerProjection(
            "427.p.11",
            "Bad Goalie",
            ("G",),
            category_projections={"W": 20, "SV%": 0.895, "GAA": 3.20, "SHO": 1},
        ),
    ]

    valued = DraftValueEngine().value_players(projections, context)

    assert valued[0].player_name == "Good Goalie"
    assert valued[0].category_z_scores["GAA"] > valued[1].category_z_scores["GAA"]
    assert valued[0].replacement_value > valued[1].replacement_value

