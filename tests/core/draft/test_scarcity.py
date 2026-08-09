"""Tests for draft scarcity analysis."""

from fantasy_hockey.core.draft import DraftPlayerProjection, DraftScarcityAnalyzer


def test_scarcity_snapshots_count_positions_and_tiers():
    available = [
        DraftPlayerProjection("1", "D One", ("D",), tier=1),
        DraftPlayerProjection("2", "D Two", ("D",), tier=1),
        DraftPlayerProjection("3", "Wing", ("LW",), tier=2),
    ]

    snapshots = DraftScarcityAnalyzer().snapshots(available)

    assert snapshots["D"].remaining == 2
    assert snapshots["D"].tier_counts == {1: 2}
    assert snapshots["LW"].remaining == 1


def test_tier_dropoff_bonus_when_tier_may_not_survive():
    player = DraftPlayerProjection("1", "D One", ("D",), tier=1)
    available = [
        player,
        DraftPlayerProjection("2", "D Two", ("D",), tier=2),
    ]

    bonus, reason = DraftScarcityAnalyzer().tier_dropoff_bonus(
        player,
        available,
        teams_between_picks=3,
    )

    assert bonus > 0
    assert "only 1" in reason


def test_position_scarcity_bonus_when_pool_is_thin():
    player = DraftPlayerProjection("1", "Goalie", ("G",), tier=1)
    available = [player]

    bonus, reason = DraftScarcityAnalyzer().position_scarcity_bonus(
        player,
        available,
        teams_between_picks=2,
    )

    assert bonus > 0
    assert "G pool" in reason

