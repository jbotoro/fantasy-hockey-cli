"""Enhanced waiver/stream analyzer with matchup awareness and recent performance."""

from typing import Dict, List, Optional, Tuple

from fantasy_hockey.config.constants import (
    BENCH_OFFSET_PER_GAME,
    MIN_GAMES_PLAYED,
    MULTI_WEEK_HOLD_OFFSET,
    MULTI_WEEK_STREAM_OFFSET,
    PLAYOFF_ELITE_ZSCORE_THRESHOLD,
    PLAYOFF_STREAMING_COMPONENT_WEIGHTS,
    PLAYOFF_WAIVER_COMPONENT_WEIGHTS,
    PLAYS_TODAY_OFFSET,
    STREAMING_COMPONENT_WEIGHTS,
    TREND_CONFIDENCE_GATE,
    TRENDING_OFFSET_CAP,
    TRENDING_OFFSET_PER_ADD,
    WAIVER_COMPONENT_WEIGHTS,
)
from fantasy_hockey.core.analyzers.base import BaseAnalyzer
from fantasy_hockey.core.analyzers.performance_analyzer import PerformanceAnalyzer
from fantasy_hockey.core.analyzers.waiver_models import (
    EnhancedWaiverRecommendation,
    MatchupContext,
    create_matchup_context,
)
from fantasy_hockey.core.models import PlayerStats
from fantasy_hockey.core.scorers.z_score import ZScoreCalculator
from fantasy_hockey.utils.exceptions import AnalysisError
from fantasy_hockey.utils.logger import get_logger

# Re-export for backward compatibility — any file that does
# `from ...enhanced_waiver_analyzer import X` will still work
__all__ = [
    "EnhancedWaiverAnalyzer",
    "EnhancedWaiverRecommendation",
    "MatchupContext",
    "create_matchup_context",
]

logger = get_logger(__name__)


class EnhancedWaiverAnalyzer(BaseAnalyzer):
    """
    Advanced waiver/stream analyzer with:
    - Schedule-based scoring
    - Recent performance weighting
    - Matchup-aware recommendations
    - Opponent vulnerability targeting
    - Advanced drop analysis
    """

    # NORMALIZED ORDINAL SCORING MODEL (Aug 2026, ADR-0001)
    # Total Score = w_fa·norm(WEV) − w_drop·norm(drop value) + w_form·norm(form)
    # Components z-normalize across the FA pool before weights apply; all
    # bonuses/penalties are additive σ-offsets (never multipliers on a signed
    # score). Weights and offsets live in config/constants.py; marginal values
    # live in constants.CATEGORY_MARGINAL_VALUES via MatchupContext (H.2).

    # Elite player protection thresholds (Bug #6 fix)
    # Never suggest dropping players above these thresholds
    ELITE_ZSCORE_THRESHOLD = 1.0  # Top ~15% of players by composite z-score
    ELITE_PPG_THRESHOLD = 0.8  # Elite point producers (0.8+ PPG)

    # Long-term value considerations for drop recommendations
    # These prevent recommending drops that hurt your team long-term
    SEASON_VALUE_WEIGHT = 0.4  # How much to weight season value vs weekly value in drop calc
    HIGH_VALUE_THRESHOLD = 0.3  # Z-score above which player is "high value" (warn on drop)
    REPLACEABILITY_PENALTY = 0.5  # Penalty for dropping players likely to be claimed (increased)

    def __init__(
        self,
        performance_analyzer: Optional[PerformanceAnalyzer] = None,
        playoff_mode: bool = False,
    ):
        """Initialize enhanced waiver analyzer.

        Args:
            performance_analyzer: Optional pre-configured performance analyzer.
            playoff_mode: When True, shifts weights to win-now optimization.
        """
        super().__init__("EnhancedWaiverAnalyzer")
        self.z_score_calc = ZScoreCalculator()
        self.playoff_mode = playoff_mode
        self.performance_analyzer = performance_analyzer or PerformanceAnalyzer(
            playoff_mode=playoff_mode
        )

    def _get_per_game_stat(self, player: PlayerStats, category: str) -> float:
        """
        Get per-game stat value for a category.

        Maps category abbreviations to PlayerStats fields and calculates per-game average.
        """
        if player.games_played == 0:
            return 0.0

        # Map category to stat field
        category_map = {
            "G": "goals",
            "A": "assists",
            "PTS": "points",
            "+/-": "plus_minus",
            "PIM": "pim",
            "PPG": "ppg",
            "PPA": "ppa",
            "PPP": "ppp",  # Composite: ppg + ppa
            "SHG": "shg",
            "SHA": "sha",
            "SHP": "shp",  # Composite: shg + sha
            "SOG": "shots",
            "HIT": "hits",
            "BLK": "blocks",
            "FW": "faceoff_wins",
            "W": "wins",
            "SV": "saves",
            "SHO": "shutouts",
            "GAA": "gaa",  # Already per-game
            "SV%": "save_percentage",  # Already a percentage
        }

        field_name = category_map.get(category)

        if field_name is None:
            return 0.0

        # Handle special cases that are already per-game or percentages
        if category in ["GAA", "SV%"]:
            stat_value = getattr(player, field_name, None)
            return stat_value if stat_value is not None else 0.0

        # Normal case: divide by games played
        stat_value = getattr(player, field_name, 0)
        return stat_value / player.games_played

    def analyze(self, *args, **kwargs):
        """Base analyze method - use analyze_with_matchup_context instead."""
        return self.analyze_with_matchup_context(*args, **kwargs)

    def analyze_with_matchup_context(
        self,
        available_players: List[PlayerStats],
        matchup_context: MatchupContext,
        player_schedules: Dict[int, int],  # {player_id: games_this_week}
        league_players: List[PlayerStats],
        recent_performance: Dict[int, List[PlayerStats]] = None,
        top_n: int = 15,
        streaming_mode: bool = False,  # Set True for end-of-week streaming
        daily_schedule: Dict[str, set] = None,  # {date: set_of_teams_playing}
        roster_positions: Dict[str, int] = None,  # {position: count} from league settings
        multi_week_schedules: Dict[str, Dict[str, int]] = None,  # {team: {week2: games, week3: games}}
        trending_players: Dict[str, int] = None,  # {player_name: add_count} from league transactions
        plays_today_teams: set = None,  # Set of team abbreviations playing today
    ) -> List[EnhancedWaiverRecommendation]:
        """
        Analyze waiver wire with full matchup context.

        REDESIGNED (Jan 2026): Uses Weekly Expected Value model for accurate rankings.
        Key changes:
        1. Z-scores calculated against FA pool (not all players)
        2. Weekly Expected Value = per_game_rate × games × category_marginal_value
        3. MVOR (Marginal Value Over Replacement) calculated upfront
        4. Rankings based on actual improvement to your matchup

        Args:
            available_players: Available free agents
            matchup_context: Current matchup context
            player_schedules: Games remaining for each player
            league_players: All league players (for roster z-score context)
            recent_performance: Recent weekly stats for available players
            top_n: Number of recommendations to return
            streaming_mode: True for end-of-week adds (games matter more)

        Returns:
            List of enhanced recommendations sorted by true value
        """
        self.log_analysis_start(
            available_count=len(available_players),
            week=matchup_context.current_week,
            top_n=top_n
        )

        # Filter out players with insufficient data (unified constant, ADR-0002)
        available_players = [p for p in available_players if p.games_played >= MIN_GAMES_PLAYED]

        if len(available_players) == 0:
            logger.warning("No available players with sufficient games played")
            return []

        logger.info(f"After filtering for min {MIN_GAMES_PLAYED} games: {len(available_players)} players")

        # League categories come from the matchup context (ADR-0002): its standings
        # keys are the league's actual scored categories. Restrict all z-score
        # calculation to exactly that set — no hardcoded category lists.
        league_categories = list(matchup_context.category_standings.keys())
        z_calc = ZScoreCalculator(categories=league_categories)

        # CRITICAL FIX: Calculate z-scores for FAs against FA POOL ONLY
        # This prevents McDavid/elite players from making average FAs look bad
        # An average FA should have z-score ~0, not -1.5
        fa_z_scores = z_calc.calculate_z_scores_per_game(available_players, by_position=True)

        # Calculate roster z-scores against LEAGUE PLAYERS (not just your roster!)
        # This gives proper context for long-term value - Stamkos compared to league, not just teammates
        # Combine your roster + opponent roster + FAs for a representative sample
        all_comparison_players = league_players + available_players
        all_z_scores = z_calc.calculate_z_scores_per_game(all_comparison_players, by_position=True)

        # Extract just your roster's z-scores from the broader calculation
        roster_z_scores = {
            player.player_id: all_z_scores.get(player.player_id, {})
            for player in matchup_context.your_roster
        }

        # Build category marginal values based on ACTUAL matchup standings
        category_marginal_values = self._calculate_category_marginal_values(
            matchup_context, playoff_mode=self.playoff_mode
        )

        # Component weights, named for what they multiply (ADR-0001)
        if self.playoff_mode:
            weights = (
                PLAYOFF_STREAMING_COMPONENT_WEIGHTS if streaming_mode
                else PLAYOFF_WAIVER_COMPONENT_WEIGHTS
            )
            mode_label = "PLAYOFF-STREAMING" if streaming_mode else "PLAYOFF"
        else:
            weights = (
                STREAMING_COMPONENT_WEIGHTS if streaming_mode
                else WAIVER_COMPONENT_WEIGHTS
            )
            mode_label = "STREAMING" if streaming_mode else "STANDARD"
        logger.info(f"Using {mode_label} component weights")

        # Median GP for the confidence offset, computed once for the pool
        gp_values = sorted(p.games_played for p in available_players)
        median_gp = gp_values[len(gp_values) // 2]

        # -------------------------------------------------------------------
        # Pass 1: raw components per candidate (WEV, drop value, form)
        # -------------------------------------------------------------------
        candidates = []

        for player in available_players:
            games = player_schedules.get(player.player_id, 0)
            if games == 0:
                continue

            player_z = fa_z_scores.get(player.player_id, {})

            weekly_value = self._calculate_weekly_expected_value(
                player, player_z, games, category_marginal_values, matchup_context
            )

            # Recent form: evidence or nothing (H.6). There is no quality-proxy
            # fallback — "we don't know recent form" always means weight
            # redistribution, never a disguised second copy of season quality.
            form_raw: Optional[float] = None
            is_hot = False
            is_cold = False
            trend_direction = "stable"
            trend_acceleration = 0.0
            consistency = 0.5
            has_real_trends = False
            sample_confidence = 0.0
            recent_games_count = 0

            if recent_performance and player.player_id in recent_performance:
                recent_weeks = recent_performance[player.player_id]
                profile = self.performance_analyzer.analyze_player(
                    season_stats=player,
                    recent_weeks=recent_weeks,
                    categories=list(matchup_context.category_standings.keys())
                )
                has_real_trends = True
                sample_confidence = profile.sample_confidence
                recent_games_count = profile.recent_games_count
                trend_direction = profile.trend_direction
                trend_acceleration = profile.trend_acceleration
                consistency = profile.consistency_score

                # Gate on sample confidence (Bug #6 fix): low-confidence trend
                # data is treated exactly like absent trend data
                if sample_confidence >= TREND_CONFIDENCE_GATE:
                    form_raw = profile.trend_strength * profile.sample_confidence
                    is_hot = profile.is_hot_streak
                    is_cold = profile.is_cold_streak

            # Slot simulation with the preliminary drop candidate, then a
            # single corrective pass if the final candidate differs (H.7)
            (weekly_value, effective_games, startable, bench, slot_warn,
             drop_candidate, drop_wev, mvor,
             drop_season_value, drop_is_high_value, drop_warning) = (
                self._resolve_drop_and_slots(
                    player, player_z, games, weekly_value,
                    matchup_context, roster_z_scores, player_schedules,
                    category_marginal_values, daily_schedule, roster_positions,
                )
            )

            # Drop value = what the recommended drop surrenders (WEV + keep
            # bias). Derived from MVOR so elite protection stays in one place.
            drop_value_raw = weekly_value - mvor if drop_candidate else 0.0

            # Inactivity: a data-quality red flag, NOT a score penalty (H.5).
            # Flagged players hard-sink below all non-flagged in the sort.
            is_inactive = False
            if (has_real_trends
                    and recent_games_count == 0
                    and sample_confidence < 0.05):
                is_inactive = True
                is_cold = False  # Not a cold streak — they're not playing
                logger.debug(
                    f"{player.player_name}: inactive (confidence="
                    f"{sample_confidence:.2f}, recent_games={recent_games_count})"
                )

            candidates.append({
                "player": player,
                "games": games,
                "player_z": player_z,
                "weekly_value": weekly_value,
                "form_raw": form_raw,
                "is_hot": is_hot,
                "is_cold": is_cold,
                "trend_direction": trend_direction,
                "trend_acceleration": trend_acceleration,
                "consistency": consistency,
                "effective_games": effective_games,
                "startable": startable,
                "bench": bench,
                "slot_warn": slot_warn,
                "drop_candidate": drop_candidate,
                "drop_wev": drop_wev,
                "mvor": mvor,
                "drop_value_raw": drop_value_raw,
                "drop_season_value": drop_season_value,
                "drop_is_high_value": drop_is_high_value,
                "drop_warning": drop_warning,
                "is_inactive": is_inactive,
            })

        # -------------------------------------------------------------------
        # Pass 2: z-normalize each component across the FA pool (ADR-0001)
        # -------------------------------------------------------------------
        norm_wev = self._pool_normalizer([c["weekly_value"] for c in candidates])
        norm_drop = self._pool_normalizer([c["drop_value_raw"] for c in candidates])
        norm_form = self._pool_normalizer(
            [c["form_raw"] for c in candidates if c["form_raw"] is not None]
        )

        # -------------------------------------------------------------------
        # Pass 3: weighted base score + additive σ-offsets (H.5)
        # -------------------------------------------------------------------
        recommendations = []

        for c in candidates:
            player = c["player"]
            wev_n = norm_wev(c["weekly_value"])
            drop_n = norm_drop(c["drop_value_raw"])

            if c["form_raw"] is not None:
                form_n = norm_form(c["form_raw"])
                total_score = (
                    weights["fa_wev"] * wev_n
                    - weights["drop_value"] * drop_n
                    + weights["recent_form"] * form_n
                )
            else:
                # No trend evidence: redistribute the form weight (H.6)
                form_n = 0.0
                other_total = weights["fa_wev"] + weights["drop_value"]
                w_fa = weights["fa_wev"] * (1 + weights["recent_form"] / other_total)
                w_drop = weights["drop_value"] * (1 + weights["recent_form"] / other_total)
                total_score = w_fa * wev_n - w_drop * drop_n

            # --- Additive offsets in normalized (σ) units ---

            # GP-confidence: slightly favor fewer-GP players (more upside)
            gp_ratio = player.games_played / max(median_gp, 1)
            total_score += (
                -0.05 * max(0.0, gp_ratio - 1.0) + 0.02 * max(0.0, 1.0 - gp_ratio)
            )

            # Multi-week hold/stream classification (regular season only)
            future_games_list = None
            hold_classification = None
            if multi_week_schedules is not None and player.team in multi_week_schedules:
                team_future = multi_week_schedules[player.team]
                week2_games = team_future.get('week2', 0)
                week3_games = team_future.get('week3', 0)
                future_games_list = [week2_games, week3_games]

                if not self.playoff_mode:
                    future_avg = (week2_games + week3_games) / 2.0
                    if future_avg >= 3.0:
                        hold_classification = "Hold"
                        total_score += MULTI_WEEK_HOLD_OFFSET
                    elif future_avg <= 1.5 and c["games"] >= 3:
                        hold_classification = "Stream"
                        total_score += MULTI_WEEK_STREAM_OFFSET

            # Trending: behavioral hint, small capped offset
            is_trending = False
            if trending_players and player.player_name in trending_players:
                add_count = trending_players[player.player_name]
                if add_count >= 1:
                    trending_offset = min(
                        add_count * TRENDING_OFFSET_PER_ADD, TRENDING_OFFSET_CAP
                    )
                    total_score += trending_offset
                    is_trending = True
                    logger.debug(
                        f"{player.player_name} trending: added {add_count}x "
                        f"-> +{trending_offset:.2f}σ offset"
                    )

            # Bench cost: real, roughly linear (playoff only — WEV already
            # scales with startable games in both modes)
            if self.playoff_mode and c["effective_games"] < c["games"]:
                bench_count = c["games"] - c["effective_games"]
                total_score -= BENCH_OFFSET_PER_GAME * bench_count

            # Plays today (playoff only)
            player_plays_today = False
            if self.playoff_mode and plays_today_teams and player.team in plays_today_teams:
                player_plays_today = True
                total_score += PLAYS_TODAY_OFFSET
                logger.debug(
                    f"{player.player_name} ({player.team}) plays today: "
                    f"+{PLAYS_TODAY_OFFSET:.2f}σ offset"
                )

            # z-based Category Impacts (judgment) + raw projected stats (display)
            category_impacts = self._calculate_category_impacts(
                player, c["player_z"], category_marginal_values, matchup_context
            )
            projected_stats = {}
            for category in c["player_z"]:
                per_game = self._get_per_game_stat(player, category)
                projected_stats[category] = per_game * c["effective_games"]

            # Swing categories where the player has meaningful z (H.8)
            category_wins_impact = self._count_swing_impacts(
                c["player_z"], matchup_context
            )

            primary_reason, detailed_reasons = self._build_reasoning(
                player, c["effective_games"], c["is_hot"], c["is_cold"],
                matchup_context, category_impacts,
                plays_today=player_plays_today,
                is_inactive=c["is_inactive"],
            )

            category_alignment_score = (
                sum(v for v in category_impacts.values() if v > 0)
                / max(len(category_impacts), 1)
            )

            recommendation = EnhancedWaiverRecommendation(
                player=player,
                base_value=c["weekly_value"],
                schedule_score=float(c["games"]),
                recent_form_score=form_n,
                category_alignment_score=category_alignment_score,
                opponent_target_score=0.0,
                total_score=total_score,
                games_this_week=c["games"],
                is_hot_streak=c["is_hot"],
                is_cold_streak=c["is_cold"],
                trend_direction=c["trend_direction"],
                trend_acceleration=c["trend_acceleration"],
                consistency_score=c["consistency"],
                category_impacts=category_impacts,
                best_drop_candidate=c["drop_candidate"],
                drop_candidate_value=c["drop_wev"],
                net_value_gain=c["mvor"],
                primary_reason=primary_reason,
                detailed_reasoning=detailed_reasons,
                drop_season_value=c["drop_season_value"],
                drop_is_high_value=c["drop_is_high_value"],
                drop_warning=c["drop_warning"],
                startable_games=c["startable"],
                bench_games=c["bench"],
                slot_warning=c["slot_warn"],
                future_games=future_games_list,
                hold_classification=hold_classification,
                is_trending=is_trending,
                category_wins_impact=category_wins_impact,
                plays_today=player_plays_today,
                projected_stats=projected_stats,
                is_inactive=c["is_inactive"],
            )

            recommendations.append(recommendation)

        # Sort: inactive players hard-sink below ALL non-flagged players (H.5),
        # then by score within each group
        recommendations.sort(key=lambda x: (x.is_inactive, -x.total_score))

        top_recommendations = recommendations[:top_n]

        self.log_analysis_complete(len(top_recommendations))
        return top_recommendations

    @staticmethod
    def _pool_normalizer(values: List[float]):
        """Build a z-normalizer over the given pool values (ADR-0001).

        Returns a function mapping a raw value to (value − mean) / std.
        Degenerate pools (fewer than 2 values, or zero spread) normalize
        everything to 0.0 so weights and offsets still compose.
        """
        if len(values) < 2:
            return lambda _v: 0.0

        mean = sum(values) / len(values)
        variance = sum((v - mean) ** 2 for v in values) / len(values)
        std = variance ** 0.5

        if std == 0:
            return lambda _v: 0.0

        return lambda v: (v - mean) / std

    def _resolve_drop_and_slots(
        self,
        player: PlayerStats,
        player_z: Dict[str, float],
        games: int,
        weekly_value: float,
        matchup_context: MatchupContext,
        roster_z_scores: Dict[int, Dict[str, float]],
        player_schedules: Dict[int, int],
        category_marginal_values: Dict[str, float],
        daily_schedule: Optional[Dict[str, set]],
        roster_positions: Optional[Dict[str, int]],
    ) -> Tuple:
        """Resolve slot simulation and the final drop candidate together (H.7).

        Slot simulation needs a drop candidate to build the hypothetical
        roster, but the drop candidate depends on WEV which depends on
        startable games. Sequence: preliminary MVOR → slot-sim → WEV with
        startable games → final MVOR. If the final drop differs from the
        preliminary one, redo slot-sim → WEV → MVOR ONCE with the final
        candidate and accept the result — no fixpoint loop.
        """
        def _slot_sim(drop_name: Optional[str]) -> Tuple[int, int, Optional[str]]:
            if daily_schedule and roster_positions and drop_name:
                return self._simulate_startable_games(
                    fa_player=player,
                    drop_name=drop_name,
                    roster=matchup_context.your_roster,
                    daily_schedule=daily_schedule,
                    roster_positions=roster_positions,
                )
            return games, 0, None

        def _wev(effective: int) -> float:
            if effective == games:
                return weekly_value
            return self._calculate_weekly_expected_value(
                player, player_z, effective, category_marginal_values, matchup_context
            )

        def _mvor(wev: float) -> Tuple:
            result = self._calculate_mvor(
                player, wev, matchup_context.your_roster,
                roster_z_scores, player_schedules,
                category_marginal_values, matchup_context,
            )
            if result[0] is None:
                # No compatible drop candidate: neutral drop economics
                return (None, 0.0, 0.0, 0.0, False, None)
            return result

        (prelim_drop, *_rest) = self._calculate_mvor(
            player, weekly_value, matchup_context.your_roster,
            roster_z_scores, player_schedules,
            category_marginal_values, matchup_context,
        )

        startable, bench, slot_warn = _slot_sim(prelim_drop)
        effective_games = startable if startable is not None else games
        wev = _wev(effective_games)

        (drop_candidate, drop_wev, mvor,
         drop_season_value, drop_is_high_value, drop_warning) = _mvor(wev)

        # Single corrective pass: the simulated roster move must be the
        # recommended roster move
        if drop_candidate is not None and drop_candidate != prelim_drop:
            startable, bench, slot_warn = _slot_sim(drop_candidate)
            effective_games = startable if startable is not None else games
            wev = _wev(effective_games)
            (drop_candidate, drop_wev, mvor,
             drop_season_value, drop_is_high_value, drop_warning) = _mvor(wev)

        return (wev, effective_games, startable, bench, slot_warn,
                drop_candidate, drop_wev, mvor,
                drop_season_value, drop_is_high_value, drop_warning)

    def _calculate_category_marginal_values(
        self, context: MatchupContext, playoff_mode: bool = False,
    ) -> Dict[str, float]:
        """Delegate to the shared marginal-value system (H.2).

        The canonical implementation lives on MatchupContext so the waiver
        analyzer and lineup optimizer can never disagree on category value.
        """
        return context.marginal_values(playoff_mode=playoff_mode)

    def _calculate_weekly_expected_value(
        self,
        player: PlayerStats,
        player_z: Dict[str, float],
        games: int,
        category_marginal_values: Dict[str, float],
        matchup_context: MatchupContext
    ) -> float:
        """
        Calculate Weekly Expected Value (WEV) for a player.

        WEV = Σ(per_game_z_score × games × category_marginal_value) / divisor

        In regular mode, divisor = total categories (flat average).
        In playoff mode, divisor = sum of marginal values (marginal-weighted average).
        This naturally amplifies signal from important categories without completely
        dropping winning_big categories that still contribute real value.
        """
        total_wev = 0.0
        total_marginal = 0.0

        for category, z_score in player_z.items():
            marginal_value = self._get_marginal_value(category, category_marginal_values)
            category_wev = z_score * games * marginal_value
            total_wev += category_wev
            total_marginal += marginal_value

        if self.playoff_mode:
            # Marginal-weighted divisor: categories that matter for the matchup
            # weight more in the denominator too, preventing winning_big (0.1)
            # from diluting the signal as much as a flat count would.
            if total_marginal > 0:
                total_wev = total_wev / total_marginal
        else:
            # Regular: flat average across all categories
            if len(player_z) > 0:
                total_wev = total_wev / len(player_z)

        return total_wev

    def _calculate_mvor(
        self,
        fa_player: PlayerStats,
        fa_weekly_value: float,
        roster: List[PlayerStats],
        roster_z_scores: Dict[int, Dict[str, float]],
        schedules: Dict[int, int],
        category_marginal_values: Dict[str, float],
        matchup_context: MatchupContext
    ) -> Tuple[Optional[str], float, float, float, bool, Optional[str]]:
        """
        Calculate Marginal Value Over Replacement (MVOR) with long-term considerations.

        MVOR now factors in:
        1. Weekly matchup value (immediate gain)
        2. Season value of player being dropped (long-term cost)
        3. Replaceability risk (will another team claim them?)

        Returns:
            Tuple of (drop_candidate_name, drop_candidate_wev, mvor,
                     drop_season_value, is_high_value, warning_message)
        """
        best_drop = None
        best_drop_wev = float('inf')
        best_mvor = -float('inf')
        best_drop_season_value = 0.0
        best_drop_is_high_value = False
        best_drop_warning = None

        for roster_player in roster:
            # Skip IR players
            if roster_player.selected_position in ['IR', 'IR+']:
                continue

            # Check position compatibility
            if not self._positions_compatible(fa_player.position, roster_player.position):
                continue

            # Get roster player's z-scores
            roster_z = roster_z_scores.get(roster_player.player_id, {})
            roster_composite = self.z_score_calc.calculate_composite_score(roster_z)

            # Elite player protection (hard block)
            # In playoff mode, threshold is higher — only truly elite are protected
            elite_threshold = (
                PLAYOFF_ELITE_ZSCORE_THRESHOLD if self.playoff_mode
                else self.ELITE_ZSCORE_THRESHOLD
            )
            if roster_composite > elite_threshold:
                logger.debug(f"Skipping {roster_player.player_name} for drop - elite z-score: {roster_composite:.2f}")
                continue

            if roster_player.position != 'G' and roster_player.games_played > 0:
                ppg = roster_player.points / roster_player.games_played
                if ppg > self.ELITE_PPG_THRESHOLD:
                    logger.debug(f"Skipping {roster_player.player_name} for drop - elite PPG: {ppg:.2f}")
                    continue

            # Calculate roster player's weekly value
            roster_games = schedules.get(roster_player.player_id, 0)
            roster_wev = self._calculate_weekly_expected_value(
                roster_player, roster_z, roster_games,
                category_marginal_values, matchup_context
            )

            # Calculate season value (z-score without matchup context)
            # This represents the player's long-term value to your team
            season_value = roster_composite

            # Apply "keep bias" for high-value players
            # Higher season value = harder to recommend for drop
            # This creates a penalty that makes high-value players less attractive to drop
            keep_bias = 0.0
            is_high_value = season_value > self.HIGH_VALUE_THRESHOLD
            warning = None

            if is_high_value:
                # Penalty scales with how valuable the player is
                # A player with z-score 0.8 gets more protection than 0.5
                keep_bias = season_value * self.REPLACEABILITY_PENALTY
                logger.debug(f"{roster_player.player_name}: season_value={season_value:.2f}, keep_bias={keep_bias:.2f}")

            # Adjusted MVOR = (FA weekly value) - (roster weekly value + keep bias)
            # The keep bias makes it harder to justify dropping high-value players
            adjusted_roster_value = roster_wev + keep_bias
            mvor = fa_weekly_value - adjusted_roster_value

            # Build warning message for high-value drops
            if is_high_value and mvor > 0:
                if season_value > 0.7:
                    warning = f"⚠️ {roster_player.player_name} is a high-value player (z={season_value:.2f}) who will likely be claimed if dropped"
                else:
                    warning = f"⚠️ Consider: {roster_player.player_name} has good season value (z={season_value:.2f})"

            # Track best drop candidate (highest adjusted MVOR)
            if mvor > best_mvor:
                best_drop = roster_player.player_name
                best_drop_wev = roster_wev
                best_mvor = mvor
                best_drop_season_value = season_value
                best_drop_is_high_value = is_high_value
                best_drop_warning = warning

        return (best_drop, best_drop_wev, best_mvor,
                best_drop_season_value, best_drop_is_high_value, best_drop_warning)

    def _calculate_category_impacts(
        self,
        player: PlayerStats,
        player_z: Dict[str, float],
        category_marginal_values: Dict[str, float],
        matchup_context: MatchupContext
    ) -> Dict[str, float]:
        """Calculate z-based Category Impacts: z × marginal value (H.8).

        Judgment metric only — used for reasoning text and thresholds. Raw
        stat units made volume stats (SOG, HIT) dominate ~20× over goals;
        human-readable numbers live in projected_stats instead.
        """
        impacts = {}

        for category, z_score in player_z.items():
            marginal_value = self._get_marginal_value(category, category_marginal_values)
            impacts[category] = z_score * marginal_value

        return impacts

    def _count_swing_impacts(
        self,
        player_z: Dict[str, float],
        matchup_context: MatchupContext,
    ) -> int:
        """Count Swing Categories (LOSING_CLOSE ∪ TIED) where the player has
        a meaningful z (H.8). `impact > 0` counted nearly every category —
        "helps in N swing categories" was close to meaningless.
        """
        from fantasy_hockey.config.constants import SWING_Z_THRESHOLD
        from fantasy_hockey.core.models import MatchupState, matchup_state

        swing_states = {MatchupState.LOSING_CLOSE, MatchupState.TIED}
        count = 0

        for category, z_score in player_z.items():
            if z_score < SWING_Z_THRESHOLD:
                continue

            standing = matchup_context.category_standings.get(category)
            if standing is not None:
                if matchup_state(standing) in swing_states:
                    count += 1
            elif (category in matchup_context.losing_categories
                    or category in matchup_context.close_categories):
                count += 1

        return count

    @staticmethod
    def _get_marginal_value(
        category: str, category_marginal_values: Dict[str, float]
    ) -> float:
        """Look up a category's marginal value, failing loud on drift (ADR-0002).

        A silent default of 1.0 is how non-league categories were scored unnoticed
        for months — any category being scored MUST have a marginal value derived
        from the matchup context.
        """
        try:
            return category_marginal_values[category]
        except KeyError:
            raise AnalysisError(
                f"Category '{category}' has a z-score but no marginal value — "
                f"scored categories and matchup context have drifted apart. "
                f"Known categories: {sorted(category_marginal_values)}"
            ) from None

    def _positions_compatible(self, pos1: str, pos2: str) -> bool:
        """Check if two positions are compatible for drops."""
        # Handle multi-position eligibility
        pos1_set = set(pos1.split(','))
        pos2_set = set(pos2.split(','))

        # Any overlap means compatible
        return bool(pos1_set & pos2_set)

    def _simulate_startable_games(
        self,
        fa_player: PlayerStats,
        drop_name: str,
        roster: List[PlayerStats],
        daily_schedule: Dict[str, set],  # {date: set_of_teams_playing}
        roster_positions: Dict[str, int],  # {position: count} from league settings
    ) -> Tuple[int, int, Optional[str]]:
        """
        Simulate how many games the FA can actually be started given position slot limits.

        For each game day, builds a hypothetical roster (drop candidate removed, FA added)
        and greedily assigns players to slots. Returns how many days the FA gets an active slot.

        Returns:
            Tuple of (startable_games, bench_games, warning_message)
        """
        # Build hypothetical roster: remove drop candidate, add FA
        hypo_roster = [p for p in roster if p.player_name != drop_name]
        hypo_roster.append(fa_player)

        # Build active slot counts (exclude BN, IR)
        active_slots = {}
        for pos, count in roster_positions.items():
            if pos not in ('BN', 'IR', 'IR+'):
                active_slots[pos] = count

        startable = 0
        total_game_days = 0

        for game_date, teams_playing in sorted(daily_schedule.items()):
            # Find players with games today
            players_with_games = [
                p for p in hypo_roster
                if p.team in teams_playing
                and p.selected_position not in ('IR', 'IR+')
            ]

            fa_has_game = fa_player.team in teams_playing
            if not fa_has_game:
                continue

            total_game_days += 1

            # Greedy slot assignment: assign players to their specific position slots first
            remaining_slots = dict(active_slots)
            assigned = set()
            fa_started = False

            # Pass 1: Assign to exact position slots (C to C, LW to LW, etc.)
            # Sort so FA is assigned last (gives existing players priority for scarce slots)
            non_fa = [p for p in players_with_games if p.player_id != fa_player.player_id]
            for player in non_fa:
                positions = [pos.strip() for pos in player.position.split(',')]
                for pos in positions:
                    if pos in remaining_slots and remaining_slots[pos] > 0:
                        remaining_slots[pos] -= 1
                        assigned.add(player.player_id)
                        break

            # Try to assign FA to a position slot
            fa_positions = [pos.strip() for pos in fa_player.position.split(',')]
            for pos in fa_positions:
                if pos in remaining_slots and remaining_slots[pos] > 0:
                    remaining_slots[pos] -= 1
                    fa_started = True
                    break

            # Pass 2: If FA not yet assigned, try UTIL slot
            if not fa_started and 'UTIL' in remaining_slots and remaining_slots['UTIL'] > 0:
                # Check if FA is a skater (UTIL is for skaters only, not goalies)
                if fa_player.position != 'G':
                    remaining_slots['UTIL'] -= 1
                    fa_started = True

            if fa_started:
                startable += 1

        bench_games = total_game_days - startable
        warning = None
        if bench_games > 0:
            warning = f"Can only start {startable} of {total_game_days} games ({fa_player.position} slot conflict)"

        return startable, bench_games, warning

    def _build_reasoning(
        self,
        player: PlayerStats,
        games: int,
        is_hot: bool,
        is_cold: bool,
        context: MatchupContext,
        impacts: Dict[str, float],
        plays_today: bool = False,
        is_inactive: bool = False,
    ) -> Tuple[str, List[str]]:
        """
        Build human-readable reasoning for recommendation.

        Returns:
            Tuple of (primary_reason, detailed_reasons_list)
        """
        reasons = []
        primary = ""

        # Inactivity warning (highest priority — user needs to know)
        if is_inactive:
            reasons.append("⚠️ Limited recent activity — may be scratched/inactive")
            primary = "Limited recent activity"

        # Plays today (top priority reason in playoff mode)
        if plays_today and self.playoff_mode:
            reasons.append("🏒 Plays today — can start immediately")
            if not primary:
                primary = "Plays today"

        # Games
        if games >= 4:
            reasons.append(f"🗓️  {games} games this week (excellent schedule)")
            if not primary:
                primary = f"{games} games - great streaming value"
        elif games >= 3:
            reasons.append(f"🗓️  {games} games this week (good schedule)")
            if not primary:
                primary = f"{games} games this week"
        else:
            reasons.append(f"🗓️  {games} games this week")

        # Recent form
        if is_hot:
            reasons.append("🔥 HOT STREAK - Performing above season average")
            if not primary:
                primary = "Hot streak - performing well recently"
        elif is_cold:
            reasons.append("❄️  Cold streak - below season average")

        # Category alignment — impacts are z × marginal (H.8), one unified
        # threshold for both modes: playoff amplification comes from the
        # amplified marginal values, not a second threshold constant.
        from fantasy_hockey.config.constants import (
            REASONING_ELITE_THRESHOLD,
            REASONING_IMPACT_THRESHOLD,
        )
        impact_threshold = REASONING_IMPACT_THRESHOLD
        elite_threshold = REASONING_ELITE_THRESHOLD

        top_impacts = sorted(
            [(cat, impact) for cat, impact in impacts.items()],
            key=lambda x: x[1],
            reverse=True
        )[:3]

        strong_in_needed_cats = []
        for cat, impact in top_impacts:
            # Include both losing AND close categories (both get realism boost)
            if impact > impact_threshold and (cat in context.losing_categories or cat in context.close_categories):
                strong_in_needed_cats.append(cat)

        if strong_in_needed_cats:
            cats_str = ", ".join(strong_in_needed_cats)
            reasons.append(f"💪 Strong in categories you need: {cats_str}")
            if not primary:
                primary = f"Helps in {cats_str}"

        # Opponent targeting
        strong_vs_opponent = []
        for cat, impact in top_impacts:
            if impact > impact_threshold and cat in context.opponent_weaknesses:
                strong_vs_opponent.append(cat)

        if strong_vs_opponent:
            cats_str = ", ".join(strong_vs_opponent)
            reasons.append(f"🎯 Exploits opponent weakness in {cats_str}")

        # Overall strengths
        if top_impacts:
            cat, impact = top_impacts[0]
            if impact > elite_threshold:
                reasons.append(f"⭐ Elite {cat} producer")

        if not primary:
            primary = "Good value available"

        return primary, reasons
