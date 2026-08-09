"""Tests for identity and normalization helpers."""

from fantasy_hockey.core.identity import (
    PlayerIdentity,
    normalize_player_name,
    normalize_positions,
    normalize_team_abbreviation,
    stable_numeric_player_id,
)


def test_normalize_player_name_removes_case_suffix_and_accents():
    assert normalize_player_name("Alexis Lafreniere Jr.") == "alexis lafreniere"


def test_normalize_team_abbreviation_maps_common_yahoo_aliases():
    assert normalize_team_abbreviation("LA") == "LAK"
    assert normalize_team_abbreviation("NJ") == "NJD"
    assert normalize_team_abbreviation("TB") == "TBL"
    assert normalize_team_abbreviation("ARI") == "UTA"


def test_stable_numeric_player_id_prefers_yahoo_player_id():
    assert stable_numeric_player_id(
        player_key="427.p.1234",
        yahoo_player_id="9876",
        name="Player",
        team="TOR",
    ) == 9876


def test_stable_numeric_player_id_falls_back_to_player_key_tail():
    assert stable_numeric_player_id(player_key="427.p.1234") == 1234


def test_stable_numeric_player_id_hash_fallback_is_stable():
    first = stable_numeric_player_id(name="Some Player", team="LA")
    second = stable_numeric_player_id(name="Some Player", team="LAK")

    assert first == second


def test_player_identity_from_yahoo_player_normalizes_fields():
    identity = PlayerIdentity.from_yahoo_player(
        {
            "player_key": "427.p.1",
            "player_id": "1",
            "name": "John Doe",
            "team": "SJ",
            "positions": ["C", "LW"],
        }
    )

    assert identity.player_key == "427.p.1"
    assert identity.yahoo_player_id == "1"
    assert identity.normalized_name == "john doe"
    assert identity.nhl_team == "SJS"
    assert identity.positions == ("C", "LW")


def test_normalize_positions_accepts_strings_and_iterables():
    assert normalize_positions("C, LW") == ("C", "LW")
    assert normalize_positions(["rw", "d"]) == ("RW", "D")

