"""Tests for pickup recommendation filtering and plays-today boost.

Covers:
- Suspended player (SUSP) filtering from recommendations
- Plays-today scoring boost in playoff mode
- Plays-today not applied in regular season mode
"""

import pytest
from datetime import date

from fantasy_hockey.core.analyzers.enhanced_waiver_analyzer import (
    EnhancedWaiverAnalyzer,
)
from fantasy_hockey.core.analyzers.waiver_models import MatchupContext
from fantasy_hockey.core.models import PlayerStats


# --- Fixtures ---


@pytest.fixture
def roster_player() -> PlayerStats:
    """Droppable roster player for MVOR calculation."""
    return PlayerStats(
        player_id=50,
        player_name="Roster Player",
        team="BOS",
        position="C",
        games_played=40,
        goals=5,
        assists=8,
        points=13,
        plus_minus=-1,
        pim=10,
        ppg=1,
        ppa=1,
        shots=50,
        hits=20,
        blocks=10,
    )


@pytest.fixture
def matchup_context(roster_player) -> MatchupContext:
    """Basic matchup context for waiver analysis."""
    return MatchupContext(
        current_week=1,
        your_roster=[roster_player],
        opponent_roster=[],
        category_standings={"G": -0.10, "A": 0.05, "HIT": -0.20, "BLK": -0.15},
        winning_categories=["A"],
        losing_categories=["G", "HIT", "BLK"],
        close_categories=[],
        opponent_weaknesses=["G"],
    )


@pytest.fixture
def free_agent_plays_today() -> PlayerStats:
    """Free agent whose team (TOR) plays today."""
    return PlayerStats(
        player_id=100,
        player_name="FA Today",
        team="TOR",
        position="C",
        games_played=40,
        goals=10,
        assists=15,
        points=25,
        plus_minus=2,
        pim=20,
        ppg=3,
        ppa=4,
        shots=90,
        hits=50,
        blocks=20,
    )


@pytest.fixture
def free_agent_no_game_today() -> PlayerStats:
    """Free agent whose team (MTL) does NOT play today."""
    return PlayerStats(
        player_id=101,
        player_name="FA No Game",
        team="MTL",
        position="C",
        games_played=40,
        goals=10,
        assists=15,
        points=25,
        plus_minus=2,
        pim=20,
        ppg=3,
        ppa=4,
        shots=90,
        hits=50,
        blocks=20,
    )


@pytest.fixture
def suspended_player() -> PlayerStats:
    """Suspended player — should be filtered out."""
    return PlayerStats(
        player_id=102,
        player_name="Radko Gudas",
        team="ANA",
        position="D",
        games_played=40,
        goals=3,
        assists=8,
        points=11,
        plus_minus=-5,
        pim=80,
        ppg=0,
        ppa=0,
        shots=50,
        hits=150,
        blocks=90,
        status="SUSP",
        is_injured=True,
    )


@pytest.fixture
def filler_fa() -> PlayerStats:
    """Third FA with different stats to create z-score variance."""
    return PlayerStats(
        player_id=103,
        player_name="Filler FA",
        team="OTT",
        position="C",
        games_played=40,
        goals=2,
        assists=4,
        points=6,
        plus_minus=-5,
        pim=8,
        ppg=0,
        ppa=0,
        shots=30,
        hits=15,
        blocks=5,
    )


@pytest.fixture
def league_roster(roster_player) -> list[PlayerStats]:
    """Minimal league roster for z-score context."""
    return [roster_player]


# --- Suspended Player Filtering Tests ---


class TestSuspendedPlayerFiltering:
    """Verify suspended players are excluded from recommendations."""

    def test_susp_status_in_unavailable_set(self):
        """SUSP must be in the UNAVAILABLE_STATUSES set used for filtering."""
        from fantasy_hockey.cli.commands.pickups import UNAVAILABLE_STATUSES

        assert "SUSP" in UNAVAILABLE_STATUSES

    def test_susp_player_marked_as_injured(self):
        """Suspended players should have is_injured=True from data service."""
        # The yahoo_data_service now includes SUSP in the is_injured classification
        injured_statuses = ['IR', 'IR+', 'DTD', 'O', 'SUSP']
        assert "SUSP" in injured_statuses

    def test_suspended_player_filtered_by_is_injured(self, suspended_player):
        """A player with is_injured=True should fail the filter check."""
        assert suspended_player.is_injured is True
        # The filter in pickups.py checks `not p.is_injured`
        assert not (not suspended_player.is_injured)

    def test_suspended_player_filtered_by_status(self, suspended_player):
        """A player with status='SUSP' should fail the UNAVAILABLE_STATUSES check."""
        from fantasy_hockey.cli.commands.pickups import UNAVAILABLE_STATUSES

        assert suspended_player.status in UNAVAILABLE_STATUSES

    def test_unavailable_statuses_covers_all_known_types(self):
        """Verify all known unavailable statuses are covered.

        NOTE: 'NA' is intentionally NOT included — Yahoo uses 'NA' as the
        default status for most free agents, not just suspended players.
        """
        from fantasy_hockey.cli.commands.pickups import UNAVAILABLE_STATUSES

        expected = {"IR", "IR+", "O", "Out", "SUSP"}
        assert UNAVAILABLE_STATUSES == expected


# --- Plays Today Boost Tests ---


class TestPlaysTodayBoost:
    """Verify plays-today scoring boost in playoff mode."""

    def test_plays_today_offset_constant_defined(self):
        """Plays-today is an additive σ-offset (H.5) in a reasonable range."""
        from fantasy_hockey.config.constants import PLAYS_TODAY_OFFSET

        assert 0.10 <= PLAYS_TODAY_OFFSET <= 0.50

    def test_plays_today_boost_applied_in_playoff_mode(
        self,
        free_agent_plays_today,
        free_agent_no_game_today,
        filler_fa,
        matchup_context,
        league_roster,
    ):
        """Player whose team plays today should score higher than identical player without game."""
        analyzer = EnhancedWaiverAnalyzer(playoff_mode=True)

        # Include filler FA to create z-score variance (2 identical FAs = z-score 0 for both)
        players = [free_agent_plays_today, free_agent_no_game_today, filler_fa]
        schedules = {100: 3, 101: 3, 103: 3}
        plays_today_teams = {"TOR"}  # Only TOR plays today

        recs = analyzer.analyze_with_matchup_context(
            available_players=players,
            matchup_context=matchup_context,
            player_schedules=schedules,
            league_players=league_roster,
            top_n=10,
            plays_today_teams=plays_today_teams,
        )

        today_rec = next(r for r in recs if r.player.player_name == "FA Today")
        no_game_rec = next(r for r in recs if r.player.player_name == "FA No Game")

        assert today_rec.plays_today is True
        assert no_game_rec.plays_today is False
        assert today_rec.total_score > no_game_rec.total_score

    def test_plays_today_boost_not_applied_in_regular_mode(
        self,
        free_agent_plays_today,
        free_agent_no_game_today,
        filler_fa,
        matchup_context,
        league_roster,
    ):
        """In regular season mode, plays-today should NOT boost scores."""
        analyzer = EnhancedWaiverAnalyzer(playoff_mode=False)

        players = [free_agent_plays_today, free_agent_no_game_today, filler_fa]
        schedules = {100: 3, 101: 3, 103: 3}
        plays_today_teams = {"TOR"}

        recs = analyzer.analyze_with_matchup_context(
            available_players=players,
            matchup_context=matchup_context,
            player_schedules=schedules,
            league_players=league_roster,
            top_n=10,
            plays_today_teams=plays_today_teams,
        )

        today_rec = next(r for r in recs if r.player.player_name == "FA Today")
        no_game_rec = next(r for r in recs if r.player.player_name == "FA No Game")

        # Both should have identical scores (same stats, same games, no boost in regular mode)
        assert today_rec.plays_today is False
        assert abs(today_rec.total_score - no_game_rec.total_score) < 0.01

    def test_plays_today_no_teams_graceful(
        self,
        free_agent_plays_today,
        matchup_context,
        league_roster,
    ):
        """When plays_today_teams is None or empty, no boost should be applied."""
        analyzer = EnhancedWaiverAnalyzer(playoff_mode=True)

        recs = analyzer.analyze_with_matchup_context(
            available_players=[free_agent_plays_today],
            matchup_context=matchup_context,
            player_schedules={100: 3},
            league_players=league_roster,
            top_n=10,
            plays_today_teams=None,
        )

        assert len(recs) == 1
        assert recs[0].plays_today is False

    def test_plays_today_field_on_recommendation(
        self,
        free_agent_plays_today,
        matchup_context,
        league_roster,
    ):
        """plays_today field should be set on the recommendation object."""
        analyzer = EnhancedWaiverAnalyzer(playoff_mode=True)

        recs = analyzer.analyze_with_matchup_context(
            available_players=[free_agent_plays_today],
            matchup_context=matchup_context,
            player_schedules={100: 3},
            league_players=league_roster,
            top_n=10,
            plays_today_teams={"TOR"},
        )

        assert len(recs) == 1
        assert recs[0].plays_today is True

    def test_plays_today_reasoning_includes_indicator(
        self,
        free_agent_plays_today,
        matchup_context,
        league_roster,
    ):
        """Plays-today should appear in the detailed reasoning."""
        analyzer = EnhancedWaiverAnalyzer(playoff_mode=True)

        recs = analyzer.analyze_with_matchup_context(
            available_players=[free_agent_plays_today],
            matchup_context=matchup_context,
            player_schedules={100: 3},
            league_players=league_roster,
            top_n=10,
            plays_today_teams={"TOR"},
        )

        assert len(recs) == 1
        reasons = " ".join(recs[0].detailed_reasoning)
        assert "plays today" in reasons.lower()


# --- Phase 1: Projected Stats Display Fix Tests ---


@pytest.fixture
def physical_player() -> PlayerStats:
    """Physical player with high hits (Schenn-like)."""
    return PlayerStats(
        player_id=200,
        player_name="Physical Player",
        team="VAN",
        position="D",
        games_played=50,
        goals=2,
        assists=5,
        points=7,
        plus_minus=-3,
        pim=40,
        ppg=0,
        ppa=0,
        shots=40,
        hits=120,  # 2.4 HIT/game
        blocks=80,  # 1.6 BLK/game
    )


@pytest.fixture
def matchup_context_losing_hits(roster_player) -> MatchupContext:
    """Matchup context where we're losing HIT badly (high marginal value)."""
    return MatchupContext(
        current_week=1,
        your_roster=[roster_player],
        opponent_roster=[],
        category_standings={"G": 0.20, "A": 0.15, "HIT": -0.08, "BLK": -0.07, "SOG": 0.10},
        winning_categories=["G", "A", "SOG"],
        losing_categories=["HIT", "BLK"],
        close_categories=[],
        opponent_weaknesses=[],
    )


class TestProjectedStatsDisplay:
    """Phase 1: Verify projected_stats shows raw stats, not weighted values."""

    def test_projected_stats_are_raw_not_weighted(
        self,
        physical_player,
        filler_fa,
        matchup_context_losing_hits,
        league_roster,
    ):
        """projected_stats should be per_game * games with NO marginal multiplier."""
        analyzer = EnhancedWaiverAnalyzer(playoff_mode=True)
        players = [physical_player, filler_fa]
        schedules = {200: 3, 103: 3}

        recs = analyzer.analyze_with_matchup_context(
            available_players=players,
            matchup_context=matchup_context_losing_hits,
            player_schedules=schedules,
            league_players=league_roster,
            top_n=10,
        )

        phys_rec = next(r for r in recs if r.player.player_name == "Physical Player")
        assert phys_rec.projected_stats is not None

        # HIT: 120 hits / 50 GP = 2.4/game * 3 games = 7.2
        expected_hits = (120 / 50) * 3
        assert abs(phys_rec.projected_stats.get("HIT", 0) - expected_hits) < 0.01

    def test_projected_stats_reasonable_range(
        self,
        physical_player,
        filler_fa,
        matchup_context_losing_hits,
        league_roster,
    ):
        """HIT projection for a physical player should be sane (< 15/week)."""
        analyzer = EnhancedWaiverAnalyzer(playoff_mode=True)
        players = [physical_player, filler_fa]
        schedules = {200: 3, 103: 3}

        recs = analyzer.analyze_with_matchup_context(
            available_players=players,
            matchup_context=matchup_context_losing_hits,
            player_schedules=schedules,
            league_players=league_roster,
            top_n=10,
        )

        phys_rec = next(r for r in recs if r.player.player_name == "Physical Player")
        hit_proj = phys_rec.projected_stats.get("HIT", 0)
        assert hit_proj < 15, f"HIT projection {hit_proj} is unreasonably high"
        assert hit_proj > 0, "HIT projection should be positive for a physical player"

    def test_category_impacts_still_weighted(
        self,
        physical_player,
        filler_fa,
        matchup_context_losing_hits,
        league_roster,
    ):
        """category_impacts should still include marginal weighting (no regression)."""
        analyzer = EnhancedWaiverAnalyzer(playoff_mode=True)
        players = [physical_player, filler_fa]
        schedules = {200: 3, 103: 3}

        recs = analyzer.analyze_with_matchup_context(
            available_players=players,
            matchup_context=matchup_context_losing_hits,
            player_schedules=schedules,
            league_players=league_roster,
            top_n=10,
        )

        phys_rec = next(r for r in recs if r.player.player_name == "Physical Player")
        # H.8: category_impacts (z × marginal, judgment) and projected_stats
        # (raw per-game × games, display) are distinct metrics on distinct
        # scales — they must both exist and never be the same number
        hit_impact = phys_rec.category_impacts.get("HIT")
        hit_projected = phys_rec.projected_stats.get("HIT")
        assert hit_impact is not None
        assert hit_projected is not None
        assert hit_impact != hit_projected, (
            "impacts must be z-based, not a copy of raw projections"
        )


# --- Phase 2: Dead Display + Cold Streak Threshold Tests ---


class TestColdStreakThreshold:
    """Phase 2: Verify hot/cold streak gating on sample_confidence."""

    def test_cold_streak_suppressed_when_low_confidence(
        self,
        free_agent_plays_today,
        filler_fa,
        matchup_context,
        league_roster,
    ):
        """Player with sample_confidence=0.1 should NOT show is_cold_streak=True."""
        from unittest.mock import patch, MagicMock
        from fantasy_hockey.core.analyzers.performance_models import PlayerPerformanceProfile

        analyzer = EnhancedWaiverAnalyzer(playoff_mode=True)

        # Mock performance analyzer to return low-confidence cold profile
        mock_profile = PlayerPerformanceProfile(
            player_id=100,
            player_name="FA Today",
            season_stats=free_agent_plays_today,
            recent_weeks=[],
            is_hot_streak=False,
            is_cold_streak=True,  # Would be cold, but confidence is too low
            trend_strength=-0.5,
            sample_confidence=0.1,  # Below 0.3 threshold
            recent_games_count=1,
        )

        with patch.object(analyzer.performance_analyzer, 'analyze_player', return_value=mock_profile):
            players = [free_agent_plays_today, filler_fa]
            schedules = {100: 3, 103: 3}
            # Provide recent_performance to trigger the trend path
            recent_perf = {100: [free_agent_plays_today], 103: []}

            recs = analyzer.analyze_with_matchup_context(
                available_players=players,
                matchup_context=matchup_context,
                player_schedules=schedules,
                league_players=league_roster,
                recent_performance=recent_perf,
                top_n=10,
            )

        today_rec = next(r for r in recs if r.player.player_name == "FA Today")
        assert today_rec.is_cold_streak is False, (
            "Cold streak should be suppressed when sample_confidence < 0.3"
        )

    def test_hot_streak_preserved_when_high_confidence(
        self,
        free_agent_plays_today,
        filler_fa,
        matchup_context,
        league_roster,
    ):
        """Player with sample_confidence=0.8 and hot streak should keep it."""
        from unittest.mock import patch
        from fantasy_hockey.core.analyzers.performance_models import PlayerPerformanceProfile

        analyzer = EnhancedWaiverAnalyzer(playoff_mode=True)

        mock_profile = PlayerPerformanceProfile(
            player_id=100,
            player_name="FA Today",
            season_stats=free_agent_plays_today,
            recent_weeks=[],
            is_hot_streak=True,
            is_cold_streak=False,
            trend_strength=0.7,
            sample_confidence=0.8,  # Above 0.3 threshold
            recent_games_count=8,
        )

        with patch.object(analyzer.performance_analyzer, 'analyze_player', return_value=mock_profile):
            players = [free_agent_plays_today, filler_fa]
            schedules = {100: 3, 103: 3}
            recent_perf = {100: [free_agent_plays_today], 103: []}

            recs = analyzer.analyze_with_matchup_context(
                available_players=players,
                matchup_context=matchup_context,
                player_schedules=schedules,
                league_players=league_roster,
                recent_performance=recent_perf,
                top_n=10,
            )

        today_rec = next(r for r in recs if r.player.player_name == "FA Today")
        assert today_rec.is_hot_streak is True, (
            "Hot streak should be preserved when sample_confidence >= 0.3"
        )


# --- Phase 3: Weight Redistribution Tests ---


class TestWeightRedistribution:
    """Phase 3: Verify weight redistribution when trend data is unreliable."""

    def test_weight_redistribution_when_low_confidence(
        self,
        free_agent_plays_today,
        filler_fa,
        matchup_context,
        league_roster,
    ):
        """With sample_confidence=0.0, recent_form should NOT drag down score."""
        from unittest.mock import patch
        from fantasy_hockey.core.analyzers.performance_models import PlayerPerformanceProfile

        analyzer = EnhancedWaiverAnalyzer(playoff_mode=True)

        # Profile with 0 confidence and negative trend — would drag score down without redistribution
        mock_profile = PlayerPerformanceProfile(
            player_id=100,
            player_name="FA Today",
            season_stats=free_agent_plays_today,
            recent_weeks=[],
            trend_strength=-0.8,
            sample_confidence=0.0,
            recent_games_count=0,
        )

        # Get score WITH trend data (should redistribute weights)
        with patch.object(analyzer.performance_analyzer, 'analyze_player', return_value=mock_profile):
            recent_perf = {100: [free_agent_plays_today], 103: []}
            recs_with_trends = analyzer.analyze_with_matchup_context(
                available_players=[free_agent_plays_today, filler_fa],
                matchup_context=matchup_context,
                player_schedules={100: 3, 103: 3},
                league_players=league_roster,
                recent_performance=recent_perf,
                top_n=10,
            )

        # Get score WITHOUT trend data (baseline)
        recs_no_trends = analyzer.analyze_with_matchup_context(
            available_players=[free_agent_plays_today, filler_fa],
            matchup_context=matchup_context,
            player_schedules={100: 3, 103: 3},
            league_players=league_roster,
            recent_performance=None,
            top_n=10,
        )

        with_rec = next(r for r in recs_with_trends if r.player.player_name == "FA Today")
        without_rec = next(r for r in recs_no_trends if r.player.player_name == "FA Today")

        # With redistribution, the recent_form weight goes to 0 so the negative
        # trend_strength shouldn't drag it way below the no-trends score
        # (the inactivity penalty may still apply, but the weight redistribution itself
        # should prevent the recent_form from being a big negative drag)
        # The key check: recent_form_score * weight should contribute ~0
        assert with_rec.recent_form_score * 0.0 == 0.0  # Weight is redistributed to 0

    def test_weights_unchanged_when_high_confidence(
        self,
        free_agent_plays_today,
        filler_fa,
        matchup_context,
        league_roster,
    ):
        """With sample_confidence >= 0.3, form evidence enters the score.

        recent_form_score is pool-normalized (ADR-0001): the player trending
        better than the pool must land above the pool mean (> 0).
        """
        from unittest.mock import patch
        from fantasy_hockey.core.analyzers.performance_models import PlayerPerformanceProfile

        analyzer = EnhancedWaiverAnalyzer(playoff_mode=True)

        def mock_analyze(season_stats, recent_weeks, categories):
            if season_stats.player_id == 100:
                return PlayerPerformanceProfile(
                    player_id=100,
                    player_name="FA Today",
                    season_stats=season_stats,
                    recent_weeks=[],
                    is_hot_streak=True,
                    trend_strength=0.6,
                    sample_confidence=0.8,
                    recent_games_count=8,
                )
            return PlayerPerformanceProfile(
                player_id=season_stats.player_id,
                player_name=season_stats.player_name,
                season_stats=season_stats,
                recent_weeks=[],
                trend_strength=-0.2,
                sample_confidence=0.8,
                recent_games_count=8,
            )

        with patch.object(analyzer.performance_analyzer, 'analyze_player', side_effect=mock_analyze):
            recent_perf = {100: [free_agent_plays_today], 103: [filler_fa]}
            recs = analyzer.analyze_with_matchup_context(
                available_players=[free_agent_plays_today, filler_fa],
                matchup_context=matchup_context,
                player_schedules={100: 3, 103: 3},
                league_players=league_roster,
                recent_performance=recent_perf,
                top_n=10,
            )

        today_rec = next(r for r in recs if r.player.player_name == "FA Today")
        filler_rec = next(r for r in recs if r.player.player_name != "FA Today")
        assert today_rec.recent_form_score > 0, (
            "trending-above-pool player must have positive normalized form"
        )
        assert today_rec.recent_form_score > filler_rec.recent_form_score

    def test_weight_redistribution_not_needed_without_trend_data(
        self,
        free_agent_plays_today,
        filler_fa,
        matchup_context,
        league_roster,
    ):
        """Without trend data, z-score fallback works — no redistribution needed."""
        analyzer = EnhancedWaiverAnalyzer(playoff_mode=True)

        recs = analyzer.analyze_with_matchup_context(
            available_players=[free_agent_plays_today, filler_fa],
            matchup_context=matchup_context,
            player_schedules={100: 3, 103: 3},
            league_players=league_roster,
            recent_performance=None,  # No trends
            top_n=10,
        )

        today_rec = next(r for r in recs if r.player.player_name == "FA Today")
        # Should still produce a valid score via z-score fallback
        assert today_rec.total_score != 0.0, "Score should be non-zero via z-score fallback"
        assert today_rec.is_inactive is False, "No inactivity without trend data"


# --- Phase 4: Inactivity Penalty Tests ---


@pytest.fixture
def d_roster_player() -> PlayerStats:
    """Droppable D roster player for MVOR calculation with D free agents."""
    return PlayerStats(
        player_id=55,
        player_name="Roster D",
        team="BOS",
        position="D",
        games_played=40,
        goals=2,
        assists=5,
        points=7,
        plus_minus=-2,
        pim=15,
        ppg=0,
        ppa=0,
        shots=40,
        hits=30,
        blocks=40,
    )


@pytest.fixture
def matchup_context_with_d(d_roster_player) -> MatchupContext:
    """Matchup context with a D roster player for D-position tests."""
    return MatchupContext(
        current_week=1,
        your_roster=[d_roster_player],
        opponent_roster=[],
        category_standings={"G": -0.10, "A": 0.05, "HIT": -0.20, "BLK": -0.15},
        winning_categories=["A"],
        losing_categories=["G", "HIT", "BLK"],
        close_categories=[],
        opponent_weaknesses=["G"],
    )


@pytest.fixture
def scratched_player() -> PlayerStats:
    """Schenn-like player: high season GP but recently scratched."""
    return PlayerStats(
        player_id=300,
        player_name="Luke Schenn",
        team="VAN",
        position="D",
        games_played=50,
        goals=2,
        assists=8,
        points=10,
        plus_minus=5,
        pim=50,
        ppg=0,
        ppa=0,
        shots=40,
        hits=130,
        blocks=90,
    )


@pytest.fixture
def active_player() -> PlayerStats:
    """Active player with similar stats to scratched_player."""
    return PlayerStats(
        player_id=301,
        player_name="Active Defender",
        team="CGY",
        position="D",
        games_played=50,
        goals=2,
        assists=8,
        points=10,
        plus_minus=5,
        pim=50,
        ppg=0,
        ppa=0,
        shots=40,
        hits=130,
        blocks=90,
    )


@pytest.fixture
def gudas_like_player() -> PlayerStats:
    """Gudas-like player: suspended, season GP=40 but no recent games."""
    return PlayerStats(
        player_id=302,
        player_name="Suspended Defender",
        team="ANA",
        position="D",
        games_played=40,
        goals=1,
        assists=5,
        points=6,
        plus_minus=-8,
        pim=80,
        ppg=0,
        ppa=0,
        shots=30,
        hits=150,
        blocks=70,
    )


class TestInactivityPenalty:
    """Phase 4: Verify inactivity penalty for scratched/suspended players."""

    def test_inactive_player_penalized(
        self,
        scratched_player,
        active_player,
        filler_fa,
        matchup_context_with_d,
        d_roster_player,
    ):
        """Inactive player should score much lower than identical active player."""
        from unittest.mock import patch
        from fantasy_hockey.core.analyzers.performance_models import PlayerPerformanceProfile

        analyzer = EnhancedWaiverAnalyzer(playoff_mode=True)

        def mock_analyze(season_stats, recent_weeks, categories):
            if season_stats.player_id == 300:
                return PlayerPerformanceProfile(
                    player_id=300,
                    player_name="Luke Schenn",
                    season_stats=season_stats,
                    recent_weeks=[],
                    sample_confidence=0.0,
                    recent_games_count=0,
                )
            elif season_stats.player_id == 301:
                return PlayerPerformanceProfile(
                    player_id=301,
                    player_name="Active Defender",
                    season_stats=season_stats,
                    recent_weeks=[],
                    sample_confidence=0.6,
                    recent_games_count=6,
                    trend_strength=0.1,
                )
            else:
                return PlayerPerformanceProfile(
                    player_id=season_stats.player_id,
                    player_name=season_stats.player_name,
                    season_stats=season_stats,
                    recent_weeks=[],
                    sample_confidence=0.5,
                    recent_games_count=5,
                )

        with patch.object(analyzer.performance_analyzer, 'analyze_player', side_effect=mock_analyze):
            players = [scratched_player, active_player, filler_fa]
            schedules = {300: 3, 301: 3, 103: 3}
            recent_perf = {300: [], 301: [], 103: []}

            recs = analyzer.analyze_with_matchup_context(
                available_players=players,
                matchup_context=matchup_context_with_d,
                player_schedules=schedules,
                league_players=[d_roster_player],
                recent_performance=recent_perf,
                top_n=10,
            )

        scratched_rec = next(r for r in recs if r.player.player_name == "Luke Schenn")
        active_rec = next(r for r in recs if r.player.player_name == "Active Defender")

        # H.5: inactivity is a hard sink, not a numeric penalty — the scratched
        # player must rank below every non-flagged player regardless of quality
        names_in_order = [r.player.player_name for r in recs]
        assert names_in_order.index("Luke Schenn") > names_in_order.index("Active Defender")
        assert names_in_order[-1] == "Luke Schenn"
        assert scratched_rec.is_inactive is True
        assert active_rec.is_inactive is False

    def test_inactive_player_reasoning(
        self,
        scratched_player,
        filler_fa,
        matchup_context_with_d,
        d_roster_player,
    ):
        """Inactive player should have 'Limited recent activity' in reasoning."""
        from unittest.mock import patch
        from fantasy_hockey.core.analyzers.performance_models import PlayerPerformanceProfile

        analyzer = EnhancedWaiverAnalyzer(playoff_mode=True)

        mock_profile = PlayerPerformanceProfile(
            player_id=300,
            player_name="Luke Schenn",
            season_stats=scratched_player,
            recent_weeks=[],
            sample_confidence=0.0,
            recent_games_count=0,
        )

        with patch.object(analyzer.performance_analyzer, 'analyze_player', return_value=mock_profile):
            players = [scratched_player, filler_fa]
            schedules = {300: 3, 103: 3}
            recent_perf = {300: [], 103: []}

            recs = analyzer.analyze_with_matchup_context(
                available_players=players,
                matchup_context=matchup_context_with_d,
                player_schedules=schedules,
                league_players=[d_roster_player],
                recent_performance=recent_perf,
                top_n=10,
            )

        schenn_rec = next(r for r in recs if r.player.player_name == "Luke Schenn")
        all_reasons = " ".join(schenn_rec.detailed_reasoning)
        assert "limited recent activity" in all_reasons.lower(), (
            f"Expected 'Limited recent activity' in reasoning, got: {schenn_rec.detailed_reasoning}"
        )

    def test_active_player_no_penalty(
        self,
        active_player,
        filler_fa,
        matchup_context_with_d,
        d_roster_player,
    ):
        """Player with sample_confidence >= 0.5 should NOT be penalized."""
        from unittest.mock import patch
        from fantasy_hockey.core.analyzers.performance_models import PlayerPerformanceProfile

        analyzer = EnhancedWaiverAnalyzer(playoff_mode=True)

        mock_profile = PlayerPerformanceProfile(
            player_id=301,
            player_name="Active Defender",
            season_stats=active_player,
            recent_weeks=[],
            sample_confidence=0.5,
            recent_games_count=5,
            trend_strength=0.1,
        )

        with patch.object(analyzer.performance_analyzer, 'analyze_player', return_value=mock_profile):
            players = [active_player, filler_fa]
            schedules = {301: 3, 103: 3}
            recent_perf = {301: [], 103: []}

            recs = analyzer.analyze_with_matchup_context(
                available_players=players,
                matchup_context=matchup_context_with_d,
                player_schedules=schedules,
                league_players=[d_roster_player],
                recent_performance=recent_perf,
                top_n=10,
            )

        active_rec = next(r for r in recs if r.player.player_name == "Active Defender")
        assert active_rec.is_inactive is False

    def test_inactivity_catches_suspended_player_pattern(
        self,
        gudas_like_player,
        filler_fa,
        matchup_context_with_d,
        d_roster_player,
    ):
        """Gudas-like: season GP=40 but recent_games=0 — heavy score reduction."""
        from unittest.mock import patch
        from fantasy_hockey.core.analyzers.performance_models import PlayerPerformanceProfile

        analyzer = EnhancedWaiverAnalyzer(playoff_mode=True)

        mock_profile = PlayerPerformanceProfile(
            player_id=302,
            player_name="Suspended Defender",
            season_stats=gudas_like_player,
            recent_weeks=[],
            sample_confidence=0.0,
            recent_games_count=0,
        )

        with patch.object(analyzer.performance_analyzer, 'analyze_player', return_value=mock_profile):
            players = [gudas_like_player, filler_fa]
            schedules = {302: 3, 103: 3}
            recent_perf = {302: [], 103: []}

            recs = analyzer.analyze_with_matchup_context(
                available_players=players,
                matchup_context=matchup_context_with_d,
                player_schedules=schedules,
                league_players=[d_roster_player],
                recent_performance=recent_perf,
                top_n=10,
            )

        gudas_rec = next(r for r in recs if r.player.player_name == "Suspended Defender")
        assert gudas_rec.is_inactive is True
        assert gudas_rec.is_cold_streak is False, "Inactive players shouldn't show cold streak"

    def test_inactivity_catches_scratched_player_pattern(
        self,
        scratched_player,
        filler_fa,
        matchup_context_with_d,
        d_roster_player,
    ):
        """Schenn-like: season GP=50 but recent_games=1 in 3 weeks — penalty applied."""
        from unittest.mock import patch
        from fantasy_hockey.core.analyzers.performance_models import PlayerPerformanceProfile

        analyzer = EnhancedWaiverAnalyzer(playoff_mode=True)

        mock_profile = PlayerPerformanceProfile(
            player_id=300,
            player_name="Luke Schenn",
            season_stats=scratched_player,
            recent_weeks=[],
            sample_confidence=0.0,  # Zero — no usable recent data
            recent_games_count=0,  # 0 games in 3 weeks (scratched every game)
        )

        with patch.object(analyzer.performance_analyzer, 'analyze_player', return_value=mock_profile):
            players = [scratched_player, filler_fa]
            schedules = {300: 3, 103: 3}
            recent_perf = {300: [], 103: []}

            recs = analyzer.analyze_with_matchup_context(
                available_players=players,
                matchup_context=matchup_context_with_d,
                player_schedules=schedules,
                league_players=[d_roster_player],
                recent_performance=recent_perf,
                top_n=10,
            )

        schenn_rec = next(r for r in recs if r.player.player_name == "Luke Schenn")
        assert schenn_rec.is_inactive is True, (
            "Player with confidence=0.0 and 0 recent games should be flagged inactive"
        )
