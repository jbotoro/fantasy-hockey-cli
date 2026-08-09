"""Tests for MoneyPuck service and xG/GSAx integration."""

import pytest

from fantasy_hockey.services.moneypuck_models import (
    MoneyPuckGoalieStats,
    MoneyPuckSkaterStats,
)
from fantasy_hockey.services.moneypuck_service import (
    MoneyPuckService,
    _normalize_name,
)


class TestNormalizeName:
    """Tests for player name normalization."""

    def test_strips_accents(self):
        assert _normalize_name("Léon Draisaitl") == "leon draisaitl"

    def test_lowercases(self):
        assert _normalize_name("Connor McDavid") == "connor mcdavid"

    def test_strips_whitespace(self):
        assert _normalize_name("  Auston Matthews  ") == "auston matthews"

    def test_empty_string(self):
        assert _normalize_name("") == ""


class TestMoneyPuckSkaterStats:
    """Tests for skater stats dataclass."""

    def test_ixg_per_game(self):
        stats = MoneyPuckSkaterStats(
            player_name="Test", team="TOR", position="C",
            games_played=40, goals=20, ixG=18.0, shots=150, icf=200.0,
        )
        assert stats.ixg_per_game == pytest.approx(0.45, rel=1e-6)

    def test_goals_per_game(self):
        stats = MoneyPuckSkaterStats(
            player_name="Test", team="TOR", position="C",
            games_played=40, goals=20, ixG=18.0, shots=150, icf=200.0,
        )
        assert stats.goals_per_game == pytest.approx(0.5, rel=1e-6)

    def test_finishing_luck_positive(self):
        """Goals > ixG = lucky."""
        stats = MoneyPuckSkaterStats(
            player_name="Test", team="TOR", position="C",
            games_played=40, goals=20, ixG=15.0, shots=150, icf=200.0,
        )
        assert stats.finishing_luck == pytest.approx(5.0, rel=1e-6)

    def test_finishing_luck_negative(self):
        """Goals < ixG = unlucky."""
        stats = MoneyPuckSkaterStats(
            player_name="Test", team="TOR", position="C",
            games_played=40, goals=12, ixG=18.0, shots=150, icf=200.0,
        )
        assert stats.finishing_luck == pytest.approx(-6.0, rel=1e-6)

    def test_zero_games_no_division_error(self):
        stats = MoneyPuckSkaterStats(
            player_name="Test", team="TOR", position="C",
            games_played=0, goals=0, ixG=0.0, shots=0, icf=0.0,
        )
        assert stats.ixg_per_game == 0.0
        assert stats.goals_per_game == 0.0


class TestMoneyPuckGoalieStats:
    """Tests for goalie stats dataclass."""

    def test_gsax_positive_means_good(self):
        """Positive GSAx = saved more than expected."""
        stats = MoneyPuckGoalieStats(
            player_name="Test", team="TOR",
            games_played=30, shots_against=900, goals_against=70,
            expected_goals_against=85.0, gsax=15.0,
        )
        assert stats.gsax > 0
        assert stats.gsax_per_60 == pytest.approx(0.5, rel=1e-6)

    def test_actual_sv_pct(self):
        stats = MoneyPuckGoalieStats(
            player_name="Test", team="TOR",
            games_played=30, shots_against=1000, goals_against=80,
            expected_goals_against=90.0, gsax=10.0,
        )
        assert stats.actual_sv_pct == pytest.approx(0.920, rel=1e-6)

    def test_expected_sv_pct(self):
        stats = MoneyPuckGoalieStats(
            player_name="Test", team="TOR",
            games_played=30, shots_against=1000, goals_against=80,
            expected_goals_against=90.0, gsax=10.0,
        )
        assert stats.expected_sv_pct == pytest.approx(0.910, rel=1e-6)

    def test_zero_shots_no_division_error(self):
        stats = MoneyPuckGoalieStats(
            player_name="Test", team="TOR",
            games_played=0, shots_against=0, goals_against=0,
            expected_goals_against=0.0, gsax=0.0,
        )
        assert stats.actual_sv_pct == 0.0
        assert stats.expected_sv_pct == 0.0
        assert stats.gsax_per_60 == 0.0


class TestMoneyPuckServiceLookup:
    """Tests for service player lookup (no network calls)."""

    @pytest.fixture
    def service_with_data(self) -> MoneyPuckService:
        """Service with pre-populated lookup data."""
        svc = MoneyPuckService()

        svc._skater_lookup = {
            "connor mcdavid": MoneyPuckSkaterStats(
                player_name="Connor McDavid", team="EDM", position="C",
                games_played=50, goals=30, ixG=25.0, shots=200, icf=300.0,
            ),
            "leon draisaitl": MoneyPuckSkaterStats(
                player_name="Léon Draisaitl", team="EDM", position="C",
                games_played=50, goals=28, ixG=24.0, shots=180, icf=260.0,
            ),
            "auston matthews": MoneyPuckSkaterStats(
                player_name="Auston Matthews", team="TOR", position="C",
                games_played=45, goals=35, ixG=30.0, shots=220, icf=310.0,
            ),
        }

        svc._goalie_lookup = {
            "connor hellebuyck": MoneyPuckGoalieStats(
                player_name="Connor Hellebuyck", team="WPG",
                games_played=45, shots_against=1200, goals_against=95,
                expected_goals_against=110.0, gsax=15.0,
            ),
        }

        return svc

    def test_exact_match(self, service_with_data: MoneyPuckService):
        result = service_with_data.get_player_xg("Connor McDavid")
        assert result is not None
        assert result.player_name == "Connor McDavid"

    def test_case_insensitive(self, service_with_data: MoneyPuckService):
        result = service_with_data.get_player_xg("CONNOR MCDAVID")
        assert result is not None
        assert result.player_name == "Connor McDavid"

    def test_accent_handling(self, service_with_data: MoneyPuckService):
        result = service_with_data.get_player_xg("Leon Draisaitl")
        assert result is not None
        assert result.team == "EDM"

    def test_not_found_returns_none(self, service_with_data: MoneyPuckService):
        result = service_with_data.get_player_xg("Nonexistent Player")
        assert result is None

    def test_goalie_exact_match(self, service_with_data: MoneyPuckService):
        result = service_with_data.get_goalie_gsax("Connor Hellebuyck")
        assert result is not None
        assert result.gsax == 15.0

    def test_goalie_not_found(self, service_with_data: MoneyPuckService):
        result = service_with_data.get_goalie_gsax("Unknown Goalie")
        assert result is None
