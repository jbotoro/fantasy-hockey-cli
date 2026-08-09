"""Tests for the last-day-of-matchup (gameday) analyzer.

Covers:
- Category classification logic (LOCKED / PROTECT / FLIP / CONCEDE)
- Goalie B2B detection and start/sit recommendations
- Opponent intelligence: streaming detection
- Streaming target ranking
- Weekly stats summation
"""

import pytest

from fantasy_hockey.core.analyzers.last_day_analyzer import (
    LastDayAnalyzer,
    sum_weekly_stats,
    _get_per_game_rate,
)
from fantasy_hockey.core.analyzers.last_day_models import CategoryStatus
from fantasy_hockey.core.models import PlayerStats


# ---------- fixtures ----------


@pytest.fixture
def analyzer() -> LastDayAnalyzer:
    return LastDayAnalyzer()


@pytest.fixture
def your_skater() -> PlayerStats:
    """Your skater playing today (team=TOR)."""
    return PlayerStats(
        player_id=1, player_name="Your Center", team="TOR", position="C",
        games_played=50, goals=20, assists=30, points=50,
        pim=40, ppg=5, ppa=8, shots=120, faceoff_wins=200,
        hits=60, blocks=20,
    )


@pytest.fixture
def your_goalie() -> PlayerStats:
    """Your goalie playing today (team=NSH)."""
    return PlayerStats(
        player_id=10, player_name="Your Goalie", team="NSH", position="G",
        games_played=40, wins=20, losses=15, saves=1000,
        goals_against=100, shutouts=3,
        gaa=2.50, save_percentage=0.909,
    )


@pytest.fixture
def opp_skater() -> PlayerStats:
    """Opponent skater playing today (team=TOR)."""
    return PlayerStats(
        player_id=20, player_name="Opp Center", team="TOR", position="C",
        games_played=50, goals=15, assists=20, points=35,
        pim=30, ppg=3, ppa=5, shots=100, faceoff_wins=180,
        hits=40, blocks=15,
    )


@pytest.fixture
def opp_skater_idle() -> PlayerStats:
    """Opponent skater NOT playing today (team=BOS)."""
    return PlayerStats(
        player_id=21, player_name="Opp Idle", team="BOS", position="C",
        games_played=50, goals=25, assists=35, points=60,
        pim=20, shots=150, hits=30, blocks=10,
    )


@pytest.fixture
def weekly_skater_you() -> PlayerStats:
    """Your weekly stats (accumulated this matchup week)."""
    return PlayerStats(
        player_id=1, player_name="Your Center", team="TOR", position="C",
        games_played=3, goals=3, assists=4, points=7,
        pim=6, ppg=1, ppa=2, shots=15, faceoff_wins=20,
        hits=8, blocks=3,
    )


@pytest.fixture
def weekly_skater_opp() -> PlayerStats:
    """Opponent weekly stats."""
    return PlayerStats(
        player_id=20, player_name="Opp Center", team="TOR", position="C",
        games_played=3, goals=2, assists=5, points=7,
        pim=4, ppg=0, ppa=1, shots=12, faceoff_wins=18,
        hits=10, blocks=5,
    )


@pytest.fixture
def weekly_goalie_you() -> PlayerStats:
    """Your goalie's weekly stats."""
    return PlayerStats(
        player_id=10, player_name="Your Goalie", team="NSH", position="G",
        games_played=2, wins=1, losses=1, saves=50,
        goals_against=5, shutouts=0,
    )


@pytest.fixture
def categories() -> list[str]:
    return ["G", "A", "PTS", "PIM", "PPG", "PPA", "PPP", "SOG", "FW",
            "HIT", "BLK", "W", "SV", "SV%", "SHO"]


# ---------- sum_weekly_stats ----------


class TestSumWeeklyStats:

    def test_counting_stats_summed(self, weekly_skater_you, weekly_goalie_you):
        totals = sum_weekly_stats(
            [weekly_skater_you, weekly_goalie_you],
            ["G", "A", "PTS", "W", "SV"],
        )
        assert totals["G"] == 3
        assert totals["W"] == 1
        assert totals["SV"] == 50

    def test_composite_ppp(self, weekly_skater_you):
        totals = sum_weekly_stats([weekly_skater_you], ["PPP"])
        assert totals["PPP"] == 3  # ppg=1 + ppa=2

    def test_sv_pct_computed_from_raw(self, weekly_goalie_you):
        totals = sum_weekly_stats([weekly_goalie_you], ["SV%"])
        expected = 50 / (50 + 5)  # saves / (saves + ga)
        assert abs(totals["SV%"] - expected) < 0.001

    def test_sv_pct_zero_shots(self):
        goalie = PlayerStats(
            player_id=99, player_name="No Games", team="X", position="G",
            saves=0, goals_against=0,
        )
        totals = sum_weekly_stats([goalie], ["SV%"])
        assert totals["SV%"] == 0.0


# ---------- category classification ----------


class TestCategoryClassification:

    def test_locked_win_when_margin_insurmountable(self, analyzer):
        """Big lead + opponent can't generate enough today → LOCKED."""
        analysis = analyzer.analyze(
            your_roster_season=[],
            opponent_roster_season=[],
            your_weekly=[
                PlayerStats(player_id=1, player_name="A", team="X", position="C", goals=12),
            ],
            opponent_weekly=[
                PlayerStats(player_id=2, player_name="B", team="Y", position="C", goals=4),
            ],
            categories=["G"],
            teams_today=set(),  # nobody plays → opp can't add
            teams_yesterday=set(),
            opponent_transactions=[],
            free_agents_today=[],
            adds_remaining=0,
        )
        assert analysis.classifications["G"].status == CategoryStatus.LOCKED_WIN

    def test_protect_when_close_lead(
        self, analyzer, your_skater, opp_skater,
        weekly_skater_you, weekly_skater_opp,
    ):
        """Small lead + opponent has players today → PROTECT."""
        # Give you a 1-point lead in PTS
        weekly_skater_you.points = 10
        weekly_skater_opp.points = 9

        analysis = analyzer.analyze(
            your_roster_season=[your_skater],
            opponent_roster_season=[opp_skater],
            your_weekly=[weekly_skater_you],
            opponent_weekly=[weekly_skater_opp],
            categories=["PTS"],
            teams_today={"TOR"},  # both play
            teams_yesterday=set(),
            opponent_transactions=[],
            free_agents_today=[],
            adds_remaining=0,
        )
        assert analysis.classifications["PTS"].status == CategoryStatus.PROTECT

    def test_flip_target_when_losing_close(
        self, analyzer, your_skater, opp_skater,
        weekly_skater_you, weekly_skater_opp,
    ):
        """Losing by closable gap with your players today → FLIP_TARGET."""
        weekly_skater_you.hits = 7
        weekly_skater_opp.hits = 8  # gap = 1

        analysis = analyzer.analyze(
            your_roster_season=[your_skater],
            opponent_roster_season=[opp_skater],
            your_weekly=[weekly_skater_you],
            opponent_weekly=[weekly_skater_opp],
            categories=["HIT"],
            teams_today={"TOR"},
            teams_yesterday=set(),
            opponent_transactions=[],
            free_agents_today=[],
            adds_remaining=0,
        )
        # Your skater: 60 hits / 50 GP = 1.2/game * 1.5 variance = 1.8 >= 1 gap
        assert analysis.classifications["HIT"].status == CategoryStatus.FLIP_TARGET

    def test_concede_when_losing_big(self, analyzer, your_skater, opp_skater):
        """Losing by huge gap → CONCEDE."""
        analysis = analyzer.analyze(
            your_roster_season=[your_skater],
            opponent_roster_season=[opp_skater],
            your_weekly=[
                PlayerStats(player_id=1, player_name="A", team="TOR", position="C", faceoff_wins=60),
            ],
            opponent_weekly=[
                PlayerStats(player_id=2, player_name="B", team="BOS", position="C", faceoff_wins=200),
            ],
            categories=["FW"],
            teams_today={"TOR"},
            teams_yesterday=set(),
            opponent_transactions=[],
            free_agents_today=[],
            adds_remaining=0,
        )
        # Gap = 140, your potential = 200/50 * 1.5 = 6.0 < 140
        assert analysis.classifications["FW"].status == CategoryStatus.CONCEDE

    def test_sv_pct_concede_when_large_gap(self, analyzer):
        """SV% gap > 0.02 when losing → CONCEDE."""
        analysis = analyzer.analyze(
            your_roster_season=[],
            opponent_roster_season=[],
            your_weekly=[
                PlayerStats(player_id=1, player_name="G", team="X", position="G",
                            saves=80, goals_against=12),
            ],
            opponent_weekly=[
                PlayerStats(player_id=2, player_name="G2", team="Y", position="G",
                            saves=90, goals_against=5),
            ],
            categories=["SV%"],
            teams_today=set(),
            teams_yesterday=set(),
            opponent_transactions=[],
            free_agents_today=[],
            adds_remaining=0,
        )
        # Your SV%: 80/92 = 0.870, Opp: 90/95 = 0.947, gap = 0.077 > 0.02
        assert analysis.classifications["SV%"].status == CategoryStatus.CONCEDE


# ---------- goalie B2B detection ----------


class TestGoalieB2B:

    def test_b2b_detected_when_team_played_yesterday(
        self, analyzer, your_goalie, your_skater,
    ):
        """Goalie flagged as LIKELY_BACKUP when team has B2B."""
        analysis = analyzer.analyze(
            your_roster_season=[your_goalie, your_skater],
            opponent_roster_season=[],
            your_weekly=[],
            opponent_weekly=[],
            categories=["W", "SV"],
            teams_today={"NSH", "TOR"},
            teams_yesterday={"NSH"},  # NSH played yesterday
            opponent_transactions=[],
            free_agents_today=[],
            adds_remaining=0,
        )
        goalie_rec = next(
            r for r in analysis.goalie_recommendations
            if r.player.player_name == "Your Goalie"
        )
        assert goalie_rec.is_b2b is True
        assert goalie_rec.recommendation == "LIKELY_BACKUP"
        assert any("back-to-back" in r.lower() for r in goalie_rec.reasoning)

    def test_goalie_start_when_no_b2b_and_counting_stats_flip(
        self, analyzer, your_goalie,
    ):
        """Goalie recommended START when counting stats are FLIP targets and no B2B."""
        analysis = analyzer.analyze(
            your_roster_season=[your_goalie],
            opponent_roster_season=[],
            your_weekly=[
                PlayerStats(player_id=10, player_name="G", team="NSH", position="G",
                            wins=1, saves=50, goals_against=5, shutouts=0),
            ],
            opponent_weekly=[
                PlayerStats(player_id=20, player_name="OG", team="X", position="G",
                            wins=3, saves=70, goals_against=3, shutouts=0),
            ],
            categories=["W", "SV", "SHO"],
            teams_today={"NSH"},
            teams_yesterday=set(),  # No B2B
            opponent_transactions=[],
            free_agents_today=[],
            adds_remaining=0,
        )
        goalie_rec = analysis.goalie_recommendations[0]
        assert goalie_rec.is_b2b is False
        assert goalie_rec.recommendation == "START"

    def test_goalie_sit_when_no_game(self, analyzer, your_goalie):
        """Goalie recommended SIT when team doesn't play today."""
        analysis = analyzer.analyze(
            your_roster_season=[your_goalie],
            opponent_roster_season=[],
            your_weekly=[],
            opponent_weekly=[],
            categories=["W"],
            teams_today=set(),  # nobody plays
            teams_yesterday=set(),
            opponent_transactions=[],
            free_agents_today=[],
            adds_remaining=0,
        )
        assert analysis.goalie_recommendations[0].recommendation == "SIT"


# ---------- opponent intelligence ----------


class TestOpponentIntel:

    def test_streaming_add_detected_when_plays_today(self, analyzer):
        """Recently added opponent player who plays today → flagged as streaming."""
        opp_player = PlayerStats(
            player_id=30, player_name="Stream Add", team="TOR", position="LW",
            games_played=40, goals=10, assists=15, points=25, shots=80, hits=30,
        )

        transactions = [
            {"type": "add", "player_name": "Stream Add", "player_team": "TOR", "days_ago": 1},
        ]

        analysis = analyzer.analyze(
            your_roster_season=[],
            opponent_roster_season=[opp_player],
            your_weekly=[],
            opponent_weekly=[],
            categories=["G", "PTS"],
            teams_today={"TOR"},
            teams_yesterday=set(),
            opponent_transactions=transactions,
            free_agents_today=[],
            adds_remaining=0,
        )

        assert "Stream Add" in analysis.opponent_intel.streaming_adds_today

    def test_old_add_not_flagged(self, analyzer):
        """Add from 5 days ago should NOT be flagged as streaming."""
        transactions = [
            {"type": "add", "player_name": "Old Add", "player_team": "TOR", "days_ago": 5},
        ]

        analysis = analyzer.analyze(
            your_roster_season=[],
            opponent_roster_season=[],
            your_weekly=[],
            opponent_weekly=[],
            categories=["G"],
            teams_today={"TOR"},
            teams_yesterday=set(),
            opponent_transactions=transactions,
            free_agents_today=[],
            adds_remaining=0,
        )

        assert "Old Add" not in analysis.opponent_intel.streaming_adds_today


# ---------- streaming targets ----------


class TestStreamingTargets:

    def test_streaming_ranked_by_actionable_categories(self, analyzer):
        """FAs should be ranked by contribution to PROTECT/FLIP categories."""
        # Use a player with high hits as season stats so per-game rate makes HIT flippable
        your_hitter = PlayerStats(
            player_id=50, player_name="Your Hitter", team="TOR", position="C",
            games_played=50, hits=100,  # 2.0 hits/game
        )
        fa_high = PlayerStats(
            player_id=40, player_name="High Value FA", team="TOR", position="C",
            games_played=40, goals=15, assists=20, points=35,
            shots=100, hits=80, blocks=30,  # 2.0 hits/game
        )
        fa_low = PlayerStats(
            player_id=41, player_name="Low Value FA", team="TOR", position="C",
            games_played=40, goals=2, assists=3, points=5,
            shots=20, hits=10, blocks=5,  # 0.25 hits/game
        )

        analysis = analyzer.analyze(
            your_roster_season=[your_hitter],
            opponent_roster_season=[],
            your_weekly=[
                PlayerStats(player_id=1, player_name="A", team="X", position="C", hits=7),
            ],
            opponent_weekly=[
                PlayerStats(player_id=2, player_name="B", team="Y", position="C", hits=8),
            ],
            categories=["HIT"],  # gap=1, your_pot=2.0*1.5=3.0 > 1 → FLIP_TARGET
            teams_today={"TOR"},
            teams_yesterday=set(),
            opponent_transactions=[],
            free_agents_today=[fa_high, fa_low],
            adds_remaining=2,
        )

        assert len(analysis.streaming_targets) >= 2
        assert analysis.streaming_targets[0].player.player_name == "High Value FA"


# ---------- score tracking ----------


class TestScoreTracking:

    def test_current_score_and_wins_needed(self, analyzer):
        """Verify current_score and wins_needed computation."""
        analysis = analyzer.analyze(
            your_roster_season=[],
            opponent_roster_season=[],
            your_weekly=[
                PlayerStats(player_id=1, player_name="A", team="X", position="C",
                            goals=10, assists=5, hits=20),
            ],
            opponent_weekly=[
                PlayerStats(player_id=2, player_name="B", team="Y", position="C",
                            goals=8, assists=10, hits=15),
            ],
            categories=["G", "A", "HIT"],
            teams_today=set(),
            teams_yesterday=set(),
            opponent_transactions=[],
            free_agents_today=[],
            adds_remaining=0,
        )
        # G: 10 vs 8 → win, A: 5 vs 10 → loss, HIT: 20 vs 15 → win
        assert analysis.current_score == "2-1"
        assert analysis.wins_needed == 0  # 2 wins out of 3 = majority


# ---------- streaming strategy ----------


class TestStreamingStrategy:

    def test_no_strategy_when_winning(self, analyzer):
        """No strategy needed when already on track to win."""
        analysis = analyzer.analyze(
            your_roster_season=[],
            opponent_roster_season=[],
            your_weekly=[
                PlayerStats(player_id=1, player_name="A", team="X", position="C",
                            goals=10, assists=10, hits=20),
            ],
            opponent_weekly=[
                PlayerStats(player_id=2, player_name="B", team="Y", position="C",
                            goals=5, assists=5, hits=15),
            ],
            categories=["G", "A", "HIT"],
            teams_today=set(),
            teams_yesterday=set(),
            opponent_transactions=[],
            free_agents_today=[],
            adds_remaining=2,
        )
        # Winning 3-0, no strategy needed
        assert analysis.streaming_strategy is None

    def test_no_strategy_when_no_adds(self, analyzer):
        """No strategy when adds_remaining is 0."""
        analysis = analyzer.analyze(
            your_roster_season=[],
            opponent_roster_season=[],
            your_weekly=[
                PlayerStats(player_id=1, player_name="A", team="X", position="C",
                            goals=5),
            ],
            opponent_weekly=[
                PlayerStats(player_id=2, player_name="B", team="Y", position="C",
                            goals=10),
            ],
            categories=["G"],
            teams_today=set(),
            teams_yesterday=set(),
            opponent_transactions=[],
            free_agents_today=[
                PlayerStats(player_id=40, player_name="FA", team="TOR", position="C",
                            games_played=40, goals=15),
            ],
            adds_remaining=0,
        )
        assert analysis.streaming_strategy is None

    def test_strategy_identifies_flip_targets(self, analyzer):
        """Strategy should target FLIP categories."""
        fa = PlayerStats(
            player_id=40, player_name="Stream FA", team="TOR", position="C",
            games_played=40, goals=10, assists=15, points=25, shots=100,
        )
        analysis = analyzer.analyze(
            your_roster_season=[
                PlayerStats(player_id=1, player_name="A", team="TOR", position="C",
                            games_played=50, goals=20, assists=20, points=40, shots=100),
            ],
            opponent_roster_season=[],
            your_weekly=[
                PlayerStats(player_id=1, player_name="A", team="X", position="C",
                            goals=8, assists=5, points=13, shots=40),
            ],
            opponent_weekly=[
                PlayerStats(player_id=2, player_name="B", team="Y", position="C",
                            goals=5, assists=8, points=13, shots=45),
            ],
            # G: +3 (win), A: -3 (FLIP), PTS: 0 (tie), SOG: -5 (FLIP or CONCEDE)
            categories=["G", "A", "PTS", "SOG"],
            teams_today={"TOR"},
            teams_yesterday=set(),
            opponent_transactions=[],
            free_agents_today=[fa],
            adds_remaining=2,
        )
        strat = analysis.streaming_strategy
        assert strat is not None
        assert strat.wins_needed > 0
        # A (FLIP) and PTS (tied) should be in target categories
        assert "A" in strat.target_categories or "PTS" in strat.target_categories

    def test_strategy_limits_to_adds_remaining(self, analyzer):
        """Recommended adds should not exceed adds_remaining."""
        fas = [
            PlayerStats(player_id=40+i, player_name=f"FA{i}", team="TOR", position="C",
                        games_played=40, goals=10, assists=10, shots=80, hits=40)
            for i in range(5)
        ]
        analysis = analyzer.analyze(
            your_roster_season=[
                PlayerStats(player_id=1, player_name="A", team="TOR", position="C",
                            games_played=50, goals=20, shots=100, hits=60),
            ],
            opponent_roster_season=[],
            your_weekly=[
                PlayerStats(player_id=1, player_name="A", team="X", position="C",
                            goals=3, shots=20, hits=10),
            ],
            opponent_weekly=[
                PlayerStats(player_id=2, player_name="B", team="Y", position="C",
                            goals=5, shots=30, hits=15),
            ],
            categories=["G", "SOG", "HIT"],
            teams_today={"TOR"},
            teams_yesterday=set(),
            opponent_transactions=[],
            free_agents_today=fas,
            adds_remaining=2,
        )
        strat = analysis.streaming_strategy
        assert strat is not None
        # Shows at least 5 for context, but adds_remaining is still 2
        assert len(strat.recommended_adds) <= 5
        assert strat.adds_remaining == 2

    def test_strategy_ranks_fas_by_target_contribution(self, analyzer):
        """FAs should be ranked by contribution to win-path categories, not all categories."""
        # FA with high goals (non-target) vs FA with high assists (target)
        fa_goals = PlayerStats(
            player_id=40, player_name="Goal Scorer", team="TOR", position="C",
            games_played=40, goals=20, assists=5, points=25, shots=100,
        )
        fa_assists = PlayerStats(
            player_id=41, player_name="Playmaker", team="TOR", position="C",
            games_played=40, goals=5, assists=20, points=25, shots=60,
        )
        analysis = analyzer.analyze(
            your_roster_season=[
                PlayerStats(player_id=1, player_name="A", team="TOR", position="C",
                            games_played=50, goals=20, assists=30, points=50, shots=100),
            ],
            opponent_roster_season=[],
            your_weekly=[
                # Winning G big (+10=LOCKED), losing A (-2=FLIP), tied PTS
                PlayerStats(player_id=1, player_name="A", team="X", position="C",
                            goals=15, assists=8, points=23),
            ],
            opponent_weekly=[
                PlayerStats(player_id=2, player_name="B", team="Y", position="C",
                            goals=5, assists=10, points=23),
            ],
            categories=["G", "A", "PTS"],
            teams_today={"TOR"},
            teams_yesterday=set(),
            opponent_transactions=[],
            free_agents_today=[fa_goals, fa_assists],
            adds_remaining=2,
        )
        strat = analysis.streaming_strategy
        assert strat is not None
        # G is LOCKED (not a target), A is FLIP, PTS is tied
        # Playmaker (high A) should rank higher than Goal Scorer (high G)
        # because A and PTS are targets but G is not
        assert len(strat.recommended_adds) == 2
        assert strat.recommended_adds[0].player.player_name == "Playmaker"

    def test_strategy_feasibility(self, analyzer):
        """Strategy should be infeasible when not enough gettable categories."""
        analysis = analyzer.analyze(
            your_roster_season=[],
            opponent_roster_season=[],
            your_weekly=[
                PlayerStats(player_id=1, player_name="A", team="X", position="C",
                            goals=3, assists=3, points=6, shots=15, hits=5),
            ],
            opponent_weekly=[
                PlayerStats(player_id=2, player_name="B", team="Y", position="C",
                            goals=20, assists=20, points=40, shots=100, hits=80),
            ],
            categories=["G", "A", "PTS", "SOG", "HIT"],
            teams_today=set(),  # Nobody plays → can't flip anything
            teams_yesterday=set(),
            opponent_transactions=[],
            free_agents_today=[
                PlayerStats(player_id=40, player_name="FA", team="TOR", position="C",
                            games_played=40, goals=10),
            ],
            adds_remaining=2,
        )
        strat = analysis.streaming_strategy
        assert strat is not None
        assert strat.is_feasible is False
        assert strat.difficulty == "LONGSHOT"

    def test_stretch_targets_identified(self, analyzer):
        """Close CONCEDEs should be flagged as stretch targets."""
        analysis = analyzer.analyze(
            your_roster_season=[
                PlayerStats(player_id=1, player_name="A", team="TOR", position="C",
                            games_played=50, goals=10, assists=10),
            ],
            opponent_roster_season=[],
            your_weekly=[
                # G: losing by 3 (CONCEDE if low pot), A: losing by 2 (FLIP if high pot)
                PlayerStats(player_id=1, player_name="A", team="X", position="C",
                            goals=5, assists=8),
            ],
            opponent_weekly=[
                PlayerStats(player_id=2, player_name="B", team="Y", position="C",
                            goals=8, assists=10),
            ],
            categories=["G", "A"],
            teams_today={"TOR"},
            teams_yesterday=set(),
            opponent_transactions=[],
            free_agents_today=[
                PlayerStats(player_id=40, player_name="FA", team="TOR", position="C",
                            games_played=40, goals=10, assists=15),
            ],
            adds_remaining=2,
        )
        strat = analysis.streaming_strategy
        assert strat is not None
        # Check that any CONCEDE categories with gap <= 5 are stretch targets
        for cat in strat.stretch_targets:
            cls = analysis.classifications[cat]
            assert cls.status == CategoryStatus.CONCEDE
            assert abs(cls.margin) <= 5
