"""Tests for draft board state transitions."""

import pytest

from fantasy_hockey.core.context import LeagueContext
from fantasy_hockey.core.draft import (
    DraftBoardError,
    DraftBoardService,
    DraftPick,
    DraftPlayerProjection,
    DraftSession,
)


def make_session() -> DraftSession:
    return DraftSession(
        league_context=LeagueContext(league_key="427.l.1", team_key="team_1"),
        draft_order=("team_1", "team_2", "team_3"),
        user_team_key="team_1",
    )


def make_pick(pick_number: int, player_key: str = "427.p.1", name: str = "Player One") -> DraftPick:
    board = DraftBoardService()
    session = make_session()
    return DraftPick(
        pick_number=pick_number,
        round=board.round_for_pick(session, pick_number),
        round_pick=board.round_pick_for_pick(session, pick_number),
        team_key="team_1",
        team_name="Team 1",
        player_key=player_key,
        player_name=name,
    )


def test_apply_pick_updates_session_state():
    session = make_session()
    board = DraftBoardService()

    board.apply_pick(session, make_pick(1))

    assert len(session.picks) == 1
    assert session.current_pick == 2
    assert session.current_round == 1
    assert session.status == "in_progress"


def test_apply_same_pick_is_idempotent():
    session = make_session()
    board = DraftBoardService()
    pick = make_pick(1)

    board.apply_pick(session, pick)
    board.apply_pick(session, pick)

    assert len(session.picks) == 1


def test_apply_duplicate_player_with_different_pick_is_rejected():
    session = make_session()
    board = DraftBoardService()

    board.apply_pick(session, make_pick(1))

    with pytest.raises(DraftBoardError):
        board.apply_pick(session, make_pick(2))


def test_apply_out_of_order_pick_is_rejected():
    session = make_session()
    board = DraftBoardService()

    with pytest.raises(DraftBoardError):
        board.apply_pick(session, make_pick(2))


def test_undo_last_pick_restores_current_pick():
    session = make_session()
    board = DraftBoardService()

    board.apply_pick(session, make_pick(1))
    removed = board.undo_last_pick(session)

    assert removed.player_name == "Player One"
    assert session.picks == []
    assert session.current_pick == 1


def test_snake_round_pick_and_next_team():
    session = make_session()
    board = DraftBoardService()

    assert board.round_pick_for_pick(session, 1) == 1
    assert board.round_pick_for_pick(session, 3) == 3
    assert board.round_pick_for_pick(session, 4) == 3
    assert board.round_pick_for_pick(session, 6) == 1

    assert board.next_team_key(session) == "team_1"
    board.apply_pick(session, make_pick(1))
    assert board.next_team_key(session) == "team_2"


def test_available_players_filters_drafted_by_key_and_name():
    session = make_session()
    board = DraftBoardService()
    projections = [
        DraftPlayerProjection("427.p.1", "Player One", ("C",)),
        DraftPlayerProjection("427.p.2", "Player Two", ("LW",)),
        DraftPlayerProjection("", "Player Three", ("D",)),
    ]

    board.apply_pick(session, make_pick(1))
    board.apply_pick(session, make_pick(2, player_key="", name="Player Three"))

    available = board.available_players(session, projections)

    assert [player.player_name for player in available] == ["Player Two"]

