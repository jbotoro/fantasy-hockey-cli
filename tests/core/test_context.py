"""Tests for shared league context models."""

from fantasy_hockey.core.context import LeagueContext, RosterSlot


def test_league_context_from_yahoo_filters_enabled_scoring_categories():
    league = {
        "league_key": "427.l.12345",
        "name": "Test League",
        "season": "2025",
        "num_teams": 12,
        "current_week": 1,
        "scoring_type": "head",
    }
    team = {"team_key": "427.l.12345.t.1", "name": "My Team"}
    settings = {
        "stat_categories": [
            {"stat_id": 1, "name": "G", "enabled": True},
            {"stat_id": 2, "name": "A", "enabled": True},
            {"stat_id": 900, "name": "Display", "enabled": True, "is_only_display_stat": True},
            {"stat_id": 31, "name": "HIT", "enabled": False},
        ],
        "roster_positions": [
            {"position": "C", "count": 2},
            {"position": "BN", "count": 4},
        ],
    }

    context = LeagueContext.from_yahoo(league=league, settings=settings, team=team)

    assert context.league_key == "427.l.12345"
    assert context.game_key == "427"
    assert context.team_key == "427.l.12345.t.1"
    assert context.stat_categories == ("G", "A")
    assert context.roster_slots == (RosterSlot("C", 2), RosterSlot("BN", 4))
    assert context.active_roster_slots == (RosterSlot("C", 2),)
    assert context.roster_slot_counts == {"C": 2, "BN": 4}


def test_league_context_defaults_to_snake_draft():
    context = LeagueContext.from_yahoo(league={"league_key": "427.l.1"})

    assert context.draft_type == "snake"
    assert context.settings_source == "yahoo"

