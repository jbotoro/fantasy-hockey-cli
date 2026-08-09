"""Tests for the unified MatchupContext (H.2, CONTEXT.md glossary).

One MatchupContext class, one marginal-value system shared by the waiver
analyzer and the lineup optimizer. The lineup optimizer's hardcoded
3.0/2.0/0.5 weights are gone.
"""

from fantasy_hockey.config.constants import CATEGORY_MARGINAL_VALUES
from fantasy_hockey.core.models import MatchupContext


class TestSingleClass:
    def test_waiver_and_core_matchup_context_are_same_class(self):
        from fantasy_hockey.core.analyzers.waiver_models import (
            MatchupContext as WaiverContext,
        )

        assert WaiverContext is MatchupContext

    def test_hardcoded_category_weight_method_deleted(self):
        assert not hasattr(MatchupContext, "get_category_weight")


class TestMarginalValues:
    def test_six_state_marginals_from_standings(self):
        # Standings in σ units (ADR-0004)
        context = MatchupContext(
            category_standings={
                "G": -0.5,    # losing close
                "A": -1.5,    # losing big
                "PTS": -3.0,  # losing huge
                "SOG": 0.1,   # tied/close
                "HIT": 0.5,   # winning close
                "BLK": 1.5,   # winning big
            },
            losing_categories=["G", "A", "PTS"],
            close_categories=["SOG"],
            winning_categories=["HIT", "BLK"],
        )

        marginals = context.marginal_values()

        assert marginals["G"] == CATEGORY_MARGINAL_VALUES["losing_close"]
        assert marginals["A"] == CATEGORY_MARGINAL_VALUES["losing_big"]
        assert marginals["PTS"] == CATEGORY_MARGINAL_VALUES["losing_huge"]
        assert marginals["SOG"] == CATEGORY_MARGINAL_VALUES["tied"]
        assert marginals["HIT"] == CATEGORY_MARGINAL_VALUES["winning_close"]
        assert marginals["BLK"] == CATEGORY_MARGINAL_VALUES["winning_big"]

    def test_list_only_fallback_when_no_standings(self):
        """Lineup-optimizer style contexts carry only category lists."""
        context = MatchupContext(
            losing_categories=["BLK"],
            close_categories=["SOG"],
            winning_categories=["G"],
        )

        marginals = context.marginal_values()

        assert marginals["BLK"] == CATEGORY_MARGINAL_VALUES["losing_close"]
        assert marginals["SOG"] == CATEGORY_MARGINAL_VALUES["tied"]
        assert marginals["G"] == CATEGORY_MARGINAL_VALUES["winning_close"]

    def test_playoff_marginals_amplified(self):
        context = MatchupContext(
            category_standings={"G": -0.05},
            losing_categories=["G"],
        )

        regular = context.marginal_values(playoff_mode=False)
        playoff = context.marginal_values(playoff_mode=True)

        assert playoff["G"] > regular["G"]


class TestLineupOptimizerSharedMarginals:
    def test_contextual_value_uses_shared_marginals(self):
        """A losing category weighs losing_close/winning_close more than a winning one."""
        from fantasy_hockey.core.models import PlayerStats
        from fantasy_hockey.core.optimizers.player_value_calculator import (
            PlayerValueCalculator,
        )

        calculator = PlayerValueCalculator()
        player = PlayerStats(
            player_id=1, player_name="Test", team="TOR", position="C",
            games_played=40, goals=10, assists=10, points=20,
        )
        z_scores = {"G": 1.0, "BLK": 1.0}

        losing_g = MatchupContext(losing_categories=["G"], winning_categories=["BLK"])
        losing_blk = MatchupContext(losing_categories=["BLK"], winning_categories=["G"])

        val_g = calculator._calculate_contextual_value(player, z_scores, losing_g)
        val_blk = calculator._calculate_contextual_value(player, z_scores, losing_blk)

        # Symmetric z-scores, mirrored contexts: values must match — both computed
        # from the same shared marginal table, not two divergent weight systems
        assert val_g == val_blk
