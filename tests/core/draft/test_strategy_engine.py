"""Tests for draft strategy recommendations."""

from fantasy_hockey.core.context import LeagueContext, RosterSlot
from fantasy_hockey.core.draft import (
    DraftBoardService,
    DraftPick,
    DraftPlayerProjection,
    DraftSession,
    DraftStrategyEngine,
)


def _context() -> LeagueContext:
    return LeagueContext(
        league_key="427.l.1",
        team_key="team_1",
        stat_categories=("G", "A", "SOG", "HIT", "BLK"),
        roster_slots=(
            RosterSlot("LW", 1),
            RosterSlot("D", 1),
            RosterSlot("G", 1),
            RosterSlot("BN", 2),
        ),
        num_teams=4,
        draft_type="snake",
    )


def _session() -> DraftSession:
    return DraftSession(
        league_context=_context(),
        draft_order=("team_1", "team_2", "team_3", "team_4"),
        user_team_key="team_1",
        session_id="strategy_test",
    )


def _pick(
    pick_number: int,
    team_key: str,
    player_key: str,
    player_name: str,
    positions: tuple[str, ...],
) -> DraftPick:
    board = DraftBoardService()
    session = _session()
    return DraftPick(
        pick_number=pick_number,
        round=board.round_for_pick(session, pick_number),
        round_pick=board.round_pick_for_pick(session, pick_number),
        team_key=team_key,
        team_name=team_key,
        player_key=player_key,
        player_name=player_name,
        positions=positions,
    )


def test_build_team_state_tracks_slots_and_category_totals():
    session = _session()
    session.picks.append(
        _pick(1, "team_1", "p1", "Power Wing", ("LW",))
    )
    projections = [
        DraftPlayerProjection(
            "p1",
            "Power Wing",
            ("LW",),
            category_projections={"G": 35, "A": 30, "SOG": 240, "HIT": 120, "BLK": 20},
        )
    ]

    state = DraftStrategyEngine().build_team_state(session, projections, "team_1")

    assert state.filled_slots["LW"] == 1
    assert state.open_slots["LW"] == 0
    assert state.open_slots["D"] == 1
    assert state.open_slots["G"] == 1
    assert state.category_totals["G"] == 35
    assert state.position_exposure["LW"] == 1


def test_recommend_prefers_open_slot_over_positional_overbuild():
    session = _session()
    board = DraftBoardService()
    board.apply_pick(
        session,
        _pick(1, "team_1", "p1", "Power Wing", ("LW",)),
    )
    projections = [
        DraftPlayerProjection(
            "p1",
            "Power Wing",
            ("LW",),
            replacement_value=4.8,
            base_value=4.8,
        ),
        DraftPlayerProjection(
            "p2",
            "Extra Wing",
            ("LW",),
            replacement_value=5.0,
            base_value=5.0,
        ),
        DraftPlayerProjection(
            "p3",
            "Top Defender",
            ("D",),
            replacement_value=4.5,
            base_value=4.5,
        ),
    ]

    recommendations = DraftStrategyEngine().recommend(session, projections, top_n=2)

    assert recommendations[0].player_name == "Top Defender"
    assert recommendations[0].roster_fit_bonus > 0
    assert recommendations[1].player_name == "Extra Wing"
    assert recommendations[1].overbuild_penalty > 0
    assert "overfill" in recommendations[1].warnings[0]


def test_recommend_explains_scarcity_and_tier_urgency():
    session = _session()
    projections = [
        DraftPlayerProjection(
            "g1",
            "Tier One Goalie",
            ("G",),
            replacement_value=3.0,
            base_value=3.0,
            tier=1,
        ),
        DraftPlayerProjection(
            "g2",
            "Tier Two Goalie",
            ("G",),
            replacement_value=2.0,
            base_value=2.0,
            tier=2,
        ),
        DraftPlayerProjection(
            "d1",
            "Depth Defender",
            ("D",),
            replacement_value=1.5,
            base_value=1.5,
            tier=3,
        ),
    ]

    recommendation = DraftStrategyEngine().recommend(session, projections, top_n=1)[0]

    assert recommendation.player_name == "Tier One Goalie"
    assert recommendation.scarcity_bonus > 0
    assert recommendation.tier_dropoff_bonus > 0
    assert any("only 1" in reason for reason in recommendation.why)


def test_picks_until_next_user_turn_respects_snake_order():
    session = _session()
    board = DraftBoardService()
    board.apply_pick(session, _pick(1, "team_1", "Power Wing", "Power Wing", ("LW",)))

    assert DraftStrategyEngine().picks_until_next_user_turn_after_current_pick(session) == 5
