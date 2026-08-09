"""Shared test fixtures for fantasy-hockey-cli."""

import pytest
from fantasy_hockey.core.models import PlayerStats


# --- Skater Fixtures ---

@pytest.fixture
def elite_skater() -> PlayerStats:
    """Elite forward: McDavid-like stats (PPG > 1.5)."""
    return PlayerStats(
        player_id=1,
        player_name="Connor McDavid",
        team="EDM",
        position="C",
        games_played=40,
        goals=25,
        assists=40,
        points=65,
        plus_minus=15,
        pim=12,
        ppg=8,
        ppa=12,
        shots=160,
        hits=20,
        blocks=10,
    )


@pytest.fixture
def average_skater() -> PlayerStats:
    """Average forward: ~0.5 PPG."""
    return PlayerStats(
        player_id=2,
        player_name="Average Joe",
        team="TOR",
        position="LW",
        games_played=40,
        goals=8,
        assists=12,
        points=20,
        plus_minus=-2,
        pim=30,
        ppg=2,
        ppa=3,
        shots=80,
        hits=60,
        blocks=30,
    )


@pytest.fixture
def depth_skater() -> PlayerStats:
    """Depth player: low PPG, physical stats."""
    return PlayerStats(
        player_id=3,
        player_name="Dylan McNabb",
        team="VGK",
        position="D",
        games_played=40,
        goals=2,
        assists=5,
        points=7,
        plus_minus=-5,
        pim=50,
        ppg=0,
        ppa=0,
        shots=40,
        hits=120,
        blocks=80,
    )


# --- Goalie Fixtures ---

@pytest.fixture
def starter_goalie() -> PlayerStats:
    """Starting goalie with solid stats."""
    return PlayerStats(
        player_id=10,
        player_name="Igor Shesterkin",
        team="NYR",
        position="G",
        games_played=30,
        wins=20,
        saves=800,
        goals_against=60,
        shutouts=4,
        gaa=2.10,
        save_percentage=0.930,
    )


@pytest.fixture
def backup_goalie() -> PlayerStats:
    """Backup goalie with mediocre stats."""
    return PlayerStats(
        player_id=11,
        player_name="Backup Bob",
        team="NYR",
        position="G",
        games_played=15,
        wins=5,
        saves=350,
        goals_against=45,
        shutouts=0,
        gaa=3.20,
        save_percentage=0.886,
    )


@pytest.fixture
def goalie_no_rate_stats() -> PlayerStats:
    """Goalie with counting stats but None for rate stats."""
    return PlayerStats(
        player_id=12,
        player_name="Mystery Goalie",
        team="BOS",
        position="G",
        games_played=10,
        wins=5,
        saves=250,
        goals_against=25,
        shutouts=1,
        gaa=None,
        save_percentage=None,
    )


# --- IR Fixtures ---

@pytest.fixture
def elite_ir_player() -> PlayerStats:
    """Elite player on IR with few games (injury early in season)."""
    return PlayerStats(
        player_id=20,
        player_name="Jack Hughes",
        team="NJD",
        position="C",
        games_played=8,
        goals=5,
        assists=8,
        points=13,
        plus_minus=3,
        pim=4,
        ppg=2,
        ppa=3,
        shots=30,
        hits=5,
        blocks=3,
        status="IR",
        selected_position="IR",
    )


@pytest.fixture
def depth_ir_player() -> PlayerStats:
    """Depth player on IR — should NOT get elite quality floor."""
    return PlayerStats(
        player_id=21,
        player_name="Dylan McNabb",
        team="VGK",
        position="D",
        games_played=15,
        goals=1,
        assists=3,
        points=4,
        plus_minus=-3,
        pim=20,
        ppg=0,
        ppa=0,
        shots=15,
        hits=50,
        blocks=30,
        status="IR",
        selected_position="IR",
    )


# --- Roster Fixtures ---

@pytest.fixture
def sample_roster(
    elite_skater, average_skater, depth_skater, starter_goalie
) -> list[PlayerStats]:
    """A typical fantasy roster for testing."""
    return [elite_skater, average_skater, depth_skater, starter_goalie]


@pytest.fixture
def sample_schedule() -> dict[int, int]:
    """Games remaining schedule matching sample_roster player IDs."""
    return {
        1: 3,   # elite_skater
        2: 4,   # average_skater
        3: 3,   # depth_skater
        10: 2,  # starter_goalie
    }
