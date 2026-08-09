"""Tests for draft session JSON persistence."""

from fantasy_hockey.core.context import LeagueContext, RosterSlot
from fantasy_hockey.core.draft import DraftBoardService, DraftPick, DraftSession
from fantasy_hockey.services.draft_session_store import DraftSessionStore


def test_save_and_load_round_trips_session(tmp_path):
    store = DraftSessionStore(root_dir=tmp_path)
    session = DraftSession(
        league_context=LeagueContext(
            league_key="427.l.1",
            team_key="427.l.1.t.1",
            stat_categories=("G", "A", "SOG"),
            roster_slots=(RosterSlot("C", 2), RosterSlot("BN", 4)),
        ),
        draft_order=("427.l.1.t.1", "427.l.1.t.2"),
        user_team_key="427.l.1.t.1",
        session_id="draft_test",
    )
    pick = DraftPick(
        pick_number=1,
        round=1,
        round_pick=1,
        team_key="427.l.1.t.1",
        team_name="My Team",
        player_key="427.p.1",
        player_name="Player One",
        positions=("C",),
        nhl_team="TOR",
    )
    DraftBoardService().apply_pick(session, pick)

    path = store.save(session)
    loaded = store.load("draft_test")

    assert path.exists()
    assert loaded.session_id == "draft_test"
    assert loaded.league_context.stat_categories == ("G", "A", "SOG")
    assert loaded.league_context.roster_slots == (RosterSlot("C", 2), RosterSlot("BN", 4))
    assert loaded.picks[0].player_key == "427.p.1"
    assert loaded.picks[0].positions == ("C",)


def test_latest_loads_most_recent_session(tmp_path):
    store = DraftSessionStore(root_dir=tmp_path)
    first = DraftSession(
        league_context=LeagueContext(league_key="427.l.1"),
        draft_order=("team_1", "team_2"),
        user_team_key="team_1",
        session_id="first",
    )
    second = DraftSession(
        league_context=LeagueContext(league_key="427.l.1"),
        draft_order=("team_1", "team_2"),
        user_team_key="team_1",
        session_id="second",
    )

    store.save(first)
    store.save(second)

    assert store.latest().session_id == "second"

