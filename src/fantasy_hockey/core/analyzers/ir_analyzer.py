"""IR (Injured Reserve) slot analyzer for smart injury management.

This module provides intelligent analysis of IR slot usage and recommendations
for keep/drop decisions on injured players.
"""

from dataclasses import dataclass
from typing import Dict, List, Optional, Tuple

from fantasy_hockey.core.models import PlayerStats
from fantasy_hockey.core.scorers.z_score import ZScoreCalculator
from fantasy_hockey.utils.logger import get_logger

logger = get_logger(__name__)


# IR slot configuration
IR_SLOTS_TOTAL = 2

# Keep score thresholds
KEEP_SCORE_DEFINITE_HOLD = 80
KEEP_SCORE_PROBABLY_HOLD = 60
KEEP_SCORE_TOUGH_CALL = 40
KEEP_SCORE_PROBABLY_DROP = 20

# Quality assessment thresholds
MIN_GAMES_FOR_RELIABLE_STATS = 20  # Below this, current season stats unreliable

# Status-based quality floors for players with limited games
# Bug #7 Fix: Only apply to players with elite production rates
# DTD players are likely elite (returning very soon)
# IR players with very few games were rostered for a reason
QUALITY_FLOOR_DTD = 35.0          # Day-to-day: "Very Good" minimum
QUALITY_FLOOR_IR_MINIMAL = 32.0   # IR with <10 games: Higher floor
QUALITY_FLOOR_IR_LIMITED = 30.0   # IR with 10-20 games: "Good" floor
QUALITY_FLOOR_OTHER = 25.0        # Other statuses: "Above Average" floor

# Bug #7 Fix: Production rate thresholds for quality floor eligibility
# Only apply quality floors if a player has elite-level production
ELITE_PPG_THRESHOLD = 0.9   # Points per game (elite forwards)
ELITE_GPG_THRESHOLD = 0.4   # Goals per game (elite scorers)

# Injury timeline estimates (days)
INJURY_TIMELINE_ESTIMATES = {
    'DTD': 3,      # Day-to-day: ~3 days
    'O': 7,        # Out: ~1 week
    'IR': 14,      # Injured Reserve: ~2 weeks minimum
    'IR+': 42,     # Long-term IR: ~6 weeks minimum
    'NA': 0,       # Not injured
}

# Injury statuses
INJURED_STATUSES = ['IR', 'IR+', 'DTD', 'O']
HEALTHY_STATUSES = ['NA', '', None]


@dataclass
class IRPlayerAnalysis:
    """Analysis result for a single IR player."""

    player: PlayerStats
    status: str
    days_until_return: int
    keep_score: int  # 0-100
    recommendation: str  # HOLD, EVALUATE, DROP
    reasoning: List[str]

    # Score components (for transparency)
    quality_score: float  # 0-40
    timeline_score: float  # 0-30
    replacement_score: float  # 0-20
    team_needs_score: float  # 0-10


@dataclass
class IRSlotAnalysis:
    """Overall IR slot analysis for the team."""

    total_ir_slots: int
    used_ir_slots: int
    available_ir_slots: int
    ir_players: List[IRPlayerAnalysis]

    # Swap opportunities
    ir_swap_recommendations: List[Dict]  # {drop: player, pickup: player, net_benefit: float}


class IRSlotAnalyzer:
    """Analyzer for IR slot management and keep/drop decisions."""

    def __init__(self):
        """Initialize IR slot analyzer."""
        self.z_score_calc = ZScoreCalculator()

    def analyze_ir_slots(
        self,
        roster: List[PlayerStats],
        league_players: List[PlayerStats],
        free_agents: Optional[List[PlayerStats]] = None,
        z_scores: Optional[Dict[int, Dict[str, float]]] = None,
        ir_slots_total: int = IR_SLOTS_TOTAL
    ) -> IRSlotAnalysis:
        """
        Analyze IR slot usage and provide recommendations.

        Args:
            roster: Team roster
            league_players: All league players (for z-score context)
            free_agents: Available free agents for swap recommendations
            z_scores: Pre-calculated z-scores (optional)
            ir_slots_total: Total IR slots available

        Returns:
            IRSlotAnalysis with recommendations
        """
        logger.info(f"Analyzing IR slots for roster of {len(roster)} players")

        # Calculate z-scores if not provided
        if z_scores is None:
            # Calculate z-scores for all players at once
            all_players = roster + (free_agents or [])
            z_scores = self.z_score_calc.calculate_z_scores(
                all_players,
                by_position=True
            )

        # Find players in IR slots
        ir_players = [p for p in roster if p.selected_position in ['IR', 'IR+']]

        # Analyze each IR player
        ir_analyses = []
        for player in ir_players:
            analysis = self._analyze_ir_player(
                player=player,
                roster=roster,
                league_players=league_players,
                free_agents=free_agents or [],
                z_scores=z_scores
            )
            ir_analyses.append(analysis)

        # Find swap opportunities
        swap_recommendations = []
        if free_agents:
            swap_recommendations = self.find_ir_swap_opportunities(
                ir_analyses=ir_analyses,
                free_agents=free_agents,
                z_scores=z_scores
            )

        analysis = IRSlotAnalysis(
            total_ir_slots=ir_slots_total,
            used_ir_slots=len(ir_players),
            available_ir_slots=ir_slots_total - len(ir_players),
            ir_players=ir_analyses,
            ir_swap_recommendations=swap_recommendations
        )

        logger.info(f"IR analysis complete: {len(ir_players)} players in {ir_slots_total} slots")
        return analysis

    def _analyze_ir_player(
        self,
        player: PlayerStats,
        roster: List[PlayerStats],
        league_players: List[PlayerStats],
        free_agents: List[PlayerStats],
        z_scores: Dict[int, Dict[str, float]]
    ) -> IRPlayerAnalysis:
        """
        Analyze a single IR player and calculate keep score.

        Args:
            player: IR player to analyze
            roster: Team roster
            league_players: All league players
            free_agents: Available free agents
            z_scores: Z-scores for all players (season totals)

        Returns:
            IRPlayerAnalysis with keep score and recommendation
        """
        # Estimate return timeline
        # BUG FIX (Dec 20, 2025): Healthy players in IR slots should get 0 days, not 42 days
        # Previous logic: Used selected_position (IR/IR+) when status was "NA", giving 42-day timeline
        # Fixed logic: If player is HEALTHY (status in HEALTHY_STATUSES), they can play NOW (0 days)
        if player.status in HEALTHY_STATUSES:
            # Player is healthy but still in IR slot - they can be activated immediately
            actual_status = "NA"
            days_until_return = 0
            logger.debug(f"{player.player_name}: Healthy (status={player.status}) in {player.selected_position} slot - 0 days to return")
        elif player.status in INJURED_STATUSES:
            # Player is actually injured - use their injury status for timeline
            actual_status = player.status
            days_until_return = self._estimate_return_timeline(actual_status)
        else:
            # Unknown status - fall back to selected_position (defensive coding)
            actual_status = player.selected_position
            days_until_return = self._estimate_return_timeline(actual_status)

        # For quality assessment, use PER-GAME z-scores to handle IR players fairly
        # IR players have limited games, so season totals are misleading
        all_players = league_players + [player]
        per_game_z_scores = self.z_score_calc.calculate_z_scores_per_game(
            all_players,
            by_position=True
        )
        player_z_per_game = per_game_z_scores.get(player.player_id, {})

        # Get regular z-scores for other calculations
        player_z = z_scores.get(player.player_id, {})

        # Find best available free agent at same position
        best_fa_value = self._get_best_fa_value(
            player_position=player.position,
            free_agents=free_agents,
            z_scores=z_scores
        )

        # Calculate keep score components
        # Use PER-GAME z-scores for quality (fair for IR players)
        # Pass games_played, status, and selected_position for proper floor application
        # Players in IR slots should get quality floors even if they have many games
        quality_score = self._calculate_quality_score(
            player_z_per_game,
            player.games_played,
            actual_status,
            player.selected_position,  # Pass IR slot status
            player=player,  # Bug #7: Pass player for production rate check
        )
        timeline_score = self._calculate_timeline_score(days_until_return)
        # For IR players with < 10 games, use per-game z-scores for fair comparison
        # Otherwise use season totals
        if player.games_played < MIN_GAMES_FOR_RELIABLE_STATS:
            replacement_score = self._calculate_replacement_score(player_z_per_game, best_fa_value, use_per_game=True)
        else:
            replacement_score = self._calculate_replacement_score(player_z, best_fa_value, use_per_game=False)
        team_needs_score = 0  # Placeholder for Phase 2 (could add playoff race logic)

        # Total keep score (0-100)
        keep_score = int(quality_score + timeline_score + replacement_score + team_needs_score)

        # Determine recommendation
        recommendation = self._get_recommendation(keep_score)

        # Build reasoning
        reasoning = self._build_reasoning(
            player=player,
            keep_score=keep_score,
            quality_score=quality_score,
            timeline_score=timeline_score,
            replacement_score=replacement_score,
            days_until_return=days_until_return,
            best_fa_value=best_fa_value
        )

        return IRPlayerAnalysis(
            player=player,
            status=player.status or 'Unknown',
            days_until_return=days_until_return,
            keep_score=keep_score,
            recommendation=recommendation,
            reasoning=reasoning,
            quality_score=quality_score,
            timeline_score=timeline_score,
            replacement_score=replacement_score,
            team_needs_score=team_needs_score
        )

    def _estimate_return_timeline(self, status: Optional[str]) -> int:
        """
        Estimate days until player returns based on injury status.

        Args:
            status: Injury status (IR, IR+, DTD, O, NA)

        Returns:
            Estimated days until return
        """
        if not status:
            return INJURY_TIMELINE_ESTIMATES['NA']

        return INJURY_TIMELINE_ESTIMATES.get(status, 14)

    def _calculate_quality_score(
        self,
        player_z: Dict[str, float],
        games_played: int,
        status: Optional[str] = None,
        selected_position: Optional[str] = None,
        player: Optional[PlayerStats] = None,
    ) -> float:
        """
        Calculate player quality score (0-40 points).

        Uses PER-GAME z-scores with fallback logic for small samples.

        For players in IR slots, apply status-based quality floors since:
        1. They were rostered for a reason (likely elite/good players)
        2. Limited stats may not reflect true talent level
        3. Returned players still in IR slots (status="NA") need protection

        Quality floors:
        - DTD (day-to-day): Likely elite players returning very soon
        - IR+/IR healthy (status=NA): Returned elite players still in slot
        - IR with <10 games: High floor (limited sample)
        - IR with 10-20 games: Good floor
        - Other: Above average floor

        Args:
            player_z: Player's PER-GAME z-scores by category
            games_played: Number of games played this season
            status: Player's injury status (DTD, IR, IR+, etc.)
            selected_position: Player's roster slot (IR, IR+, etc.)

        Returns:
            Quality score (0-40)
        """
        composite_z = self.z_score_calc.calculate_composite_score(player_z)

        # Calculate base quality score from z-score
        if composite_z > 2.0:
            base_score = 40.0  # Elite (top 2%)
        elif composite_z > 1.5:
            base_score = 35.0  # Very Good
        elif composite_z > 1.0:
            base_score = 30.0  # Good
        elif composite_z > 0.5:
            base_score = 25.0  # Above Average
        elif composite_z > 0:
            base_score = 20.0  # Average
        elif composite_z > -0.5:
            base_score = 15.0  # Below Average
        else:
            base_score = 10.0  # Poor

        # Apply fallback logic for players in IR slots using status-based quality floors
        # IMPORTANT: Check selected_position (IR/IR+) not just games_played
        # This catches returned players (status="NA") still occupying IR slots
        in_ir_slot = selected_position in ['IR', 'IR+']
        needs_quality_floor = games_played < MIN_GAMES_FOR_RELIABLE_STATS or in_ir_slot

        # Bug #7 Fix: Only apply quality floor if player has elite production rate.
        # Depth players (e.g., McNabb) should NOT get inflated to "Elite" just
        # because they're on IR with few games. Check actual per-game production.
        if needs_quality_floor and player is not None and player.games_played > 0:
            ppg_rate = player.points / player.games_played
            gpg_rate = player.goals / player.games_played
            has_elite_production = (
                ppg_rate >= ELITE_PPG_THRESHOLD
                or gpg_rate >= ELITE_GPG_THRESHOLD
            )
            if not has_elite_production:
                logger.info(
                    f"Skipping quality floor: {player.player_name} has low production "
                    f"(PPG={ppg_rate:.2f}, GPG={gpg_rate:.2f})"
                )
                needs_quality_floor = False

        if needs_quality_floor:
            # Determine appropriate quality floor based on injury status and games played
            if status == "DTD":
                # Day-to-day: likely elite if rostered
                quality_floor = QUALITY_FLOOR_DTD
            elif status in ["IR", "IR+"] or (in_ir_slot and status in ["NA", "", None]):
                # IR players OR returned players still in IR slots
                # Returned players (status="NA" in IR+ slot) need protection too!
                if games_played < 10:
                    # Very limited sample: higher floor
                    quality_floor = QUALITY_FLOOR_IR_MINIMAL
                else:
                    # Standard floor for IR players or returned players
                    quality_floor = QUALITY_FLOOR_IR_LIMITED
            else:
                # Other statuses: conservative floor
                quality_floor = QUALITY_FLOOR_OTHER

            quality_score = max(base_score, quality_floor)
            if quality_score > base_score:
                logger.info(
                    f"Applied quality floor ({status}, {games_played} games): "
                    f"adjusted from {base_score:.1f} to {quality_score:.1f}"
                )
            return quality_score

        return base_score

    def _calculate_timeline_score(self, days_until_return: int) -> float:
        """
        Calculate return timeline score (0-30 points).

        Shorter return timeline = higher score:
        - <= 7 days: 30 points (back this week)
        - <= 14 days: 25 points (back next week)
        - <= 21 days: 20 points (2-3 weeks)
        - <= 35 days: 10 points (about a month)
        - > 35 days: 0 points (long-term)

        Args:
            days_until_return: Estimated days until return

        Returns:
            Timeline score (0-30)
        """
        if days_until_return <= 7:
            return 30.0  # Back this week
        elif days_until_return <= 14:
            return 25.0  # Back next week
        elif days_until_return <= 21:
            return 20.0  # 2-3 weeks
        elif days_until_return <= 35:
            return 10.0  # About a month
        else:
            return 0.0   # Long-term

    def _calculate_replacement_score(
        self,
        player_z: Dict[str, float],
        best_fa_value: float,
        use_per_game: bool = False
    ) -> float:
        """
        Calculate replacement value score (0-20 points).

        How much better is this player than best available FA?
        - 1.5x better: 20 points (much better)
        - 1.2x better: 15 points
        - Better: 10 points
        - Same or worse: 0 points

        For IR players with very few games, uses per-game z-scores to avoid
        penalizing them for low season totals due to injury.

        Args:
            player_z: Player's z-scores (season total or per-game)
            best_fa_value: Best FA composite z-score
            use_per_game: If True, indicates z-scores are per-game (small sample fallback)

        Returns:
            Replacement score (0-20)
        """
        player_composite = self.z_score_calc.calculate_composite_score(player_z)

        # For small sample sizes (using per-game), apply quality floor
        # IR players on your roster were likely rostered for a reason
        if use_per_game:
            if player_composite <= 0:
                # Very low/no stats - assume they're valuable anyway
                logger.info(
                    f"Small sample replacement score: applying floor for low stats (composite_z={player_composite:.2f})"
                )
                return 20.0  # Assume much better than FAs
            else:
                # Has some stats - be generous with the replacement value
                # Most rostered IR players are better than waiver wire
                logger.info(
                    f"Small sample replacement score: using per-game z-score with bonus (composite_z={player_composite:.2f})"
                )
                # Add a bonus to account for small sample unreliability
                if player_composite > 0:
                    return min(20.0, 15.0 + (player_composite * 2))  # Bonus for any positive stats

        if best_fa_value <= 0:
            # No good FA available
            return 20.0

        ratio = player_composite / best_fa_value

        if ratio > 1.5:
            return 20.0  # Much better than alternatives
        elif ratio > 1.2:
            return 15.0
        elif ratio > 1.0:
            return 10.0
        else:
            return 0.0  # Not better than FA

    def _get_best_fa_value(
        self,
        player_position: str,
        free_agents: List[PlayerStats],
        z_scores: Dict[int, Dict[str, float]]
    ) -> float:
        """
        Find the best available free agent at the same position.

        Args:
            player_position: Position to match
            free_agents: Available free agents
            z_scores: Z-scores for all players

        Returns:
            Best FA composite z-score (0.0 if none found)
        """
        # Get position(s) - handle multi-position eligibility
        positions = set(player_position.split(','))

        best_value = 0.0

        for fa in free_agents:
            # Check if FA has compatible position
            fa_positions = set(fa.position.split(','))
            if not positions.intersection(fa_positions):
                continue

            # Check if FA is healthy
            if fa.selected_position in ['IR', 'IR+']:
                continue

            # Get FA value
            fa_z = z_scores.get(fa.player_id, {})
            fa_composite = self.z_score_calc.calculate_composite_score(fa_z)

            if fa_composite > best_value:
                best_value = fa_composite

        return best_value

    def _get_recommendation(self, keep_score: int) -> str:
        """
        Get recommendation based on keep score.

        Args:
            keep_score: Keep score (0-100)

        Returns:
            Recommendation string
        """
        if keep_score >= KEEP_SCORE_DEFINITE_HOLD:
            return "HOLD"
        elif keep_score >= KEEP_SCORE_PROBABLY_HOLD:
            return "PROBABLY HOLD"
        elif keep_score >= KEEP_SCORE_TOUGH_CALL:
            return "EVALUATE"
        elif keep_score >= KEEP_SCORE_PROBABLY_DROP:
            return "CONSIDER DROP"
        else:
            return "DROP"

    def _build_reasoning(
        self,
        player: PlayerStats,
        keep_score: int,
        quality_score: float,
        timeline_score: float,
        replacement_score: float,
        days_until_return: int,
        best_fa_value: float
    ) -> List[str]:
        """
        Build human-readable reasoning for the recommendation.

        Args:
            player: IR player
            keep_score: Total keep score
            quality_score: Quality component score
            timeline_score: Timeline component score
            replacement_score: Replacement component score
            days_until_return: Estimated days until return
            best_fa_value: Best FA value

        Returns:
            List of reasoning strings
        """
        reasoning = []

        # Quality assessment
        if quality_score >= 35:
            reasoning.append(f"Elite player (quality: {quality_score:.0f}/40)")
        elif quality_score >= 25:
            reasoning.append(f"Good player (quality: {quality_score:.0f}/40)")
        elif quality_score >= 15:
            reasoning.append(f"Average player (quality: {quality_score:.0f}/40)")
        else:
            reasoning.append(f"Below average player (quality: {quality_score:.0f}/40)")

        # Timeline assessment
        if days_until_return <= 7:
            reasoning.append(f"Back soon (~{days_until_return} days)")
        elif days_until_return <= 21:
            reasoning.append(f"Back in {days_until_return // 7} weeks")
        else:
            reasoning.append(f"Long-term injury (~{days_until_return} days)")

        # Replacement assessment
        if replacement_score >= 15:
            reasoning.append("Much better than available FAs")
        elif replacement_score >= 10:
            reasoning.append("Better than available FAs")
        elif replacement_score > 0:
            reasoning.append("Slightly better than FAs")
        else:
            reasoning.append("Similar FAs available")

        # Overall recommendation context
        if keep_score >= KEEP_SCORE_DEFINITE_HOLD:
            reasoning.append("⭐ Definite hold - don't drop!")
        elif keep_score >= KEEP_SCORE_PROBABLY_HOLD:
            reasoning.append("Probably hold unless desperate")
        elif keep_score >= KEEP_SCORE_TOUGH_CALL:
            reasoning.append("⚖️ Tough call - evaluate replacements")
        else:
            reasoning.append("⚠️ Consider dropping for active player")

        return reasoning

    def find_ir_swap_opportunities(
        self,
        ir_analyses: List[IRPlayerAnalysis],
        free_agents: List[PlayerStats],
        z_scores: Dict[int, Dict[str, float]]
    ) -> List[Dict]:
        """
        Find opportunities to swap IR players for active free agents.

        Args:
            ir_analyses: List of IR player analyses
            free_agents: Available free agents
            z_scores: Z-scores for all players

        Returns:
            List of swap recommendations
        """
        recommendations = []

        for ir_analysis in ir_analyses:
            # Only consider swaps for players with low keep scores
            # Use a lower threshold (40) instead of 60 to be more conservative
            # We don't want to suggest dropping potentially elite players who just have limited stats
            if ir_analysis.keep_score >= KEEP_SCORE_TOUGH_CALL:
                continue

            ir_player = ir_analysis.player
            ir_z = z_scores.get(ir_player.player_id, {})

            # Find active FAs at same position
            eligible_fas = self._find_eligible_fas(
                ir_player=ir_player,
                free_agents=free_agents
            )

            # Evaluate each potential replacement
            for fa in eligible_fas[:3]:  # Top 3 FAs
                fa_z = z_scores.get(fa.player_id, {})

                # Calculate net benefit over injury period
                net_benefit = self._calculate_swap_benefit(
                    ir_player=ir_player,
                    ir_z=ir_z,
                    replacement=fa,
                    replacement_z=fa_z,
                    days_until_return=ir_analysis.days_until_return
                )

                if net_benefit > 0:
                    recommendations.append({
                        'type': 'IR_SWAP',
                        'drop': ir_player,
                        'drop_analysis': ir_analysis,
                        'pickup': fa,
                        'net_benefit': net_benefit,
                        'explanation': self._build_swap_explanation(
                            ir_player, fa, net_benefit, ir_analysis
                        )
                    })

        # Sort by net benefit (highest first)
        recommendations.sort(key=lambda x: x['net_benefit'], reverse=True)

        return recommendations

    def _find_eligible_fas(
        self,
        ir_player: PlayerStats,
        free_agents: List[PlayerStats]
    ) -> List[PlayerStats]:
        """Find free agents eligible to replace IR player."""
        # Get IR player positions
        ir_positions = set(ir_player.position.split(','))

        eligible = []
        for fa in free_agents:
            # Must be healthy
            if fa.selected_position in ['IR', 'IR+']:
                continue

            # Must have compatible position
            fa_positions = set(fa.position.split(','))
            if not ir_positions.intersection(fa_positions):
                continue

            eligible.append(fa)

        return eligible

    def _calculate_swap_benefit(
        self,
        ir_player: PlayerStats,
        ir_z: Dict[str, float],
        replacement: PlayerStats,
        replacement_z: Dict[str, float],
        days_until_return: int
    ) -> float:
        """
        Calculate net benefit of swapping IR player for active FA.

        Benefit = (replacement value × weeks_out) - IR player value

        Args:
            ir_player: Player on IR
            ir_z: IR player z-scores
            replacement: Potential replacement
            replacement_z: Replacement z-scores
            days_until_return: Days until IR player returns

        Returns:
            Net benefit score
        """
        ir_composite = self.z_score_calc.calculate_composite_score(ir_z)
        replacement_composite = self.z_score_calc.calculate_composite_score(replacement_z)

        # Calculate weeks IR player will be out
        weeks_out = days_until_return / 7.0

        # Replacement produces value for those weeks, IR player produces nothing
        replacement_value = replacement_composite * weeks_out

        # After IR player returns, they produce value
        # But for now, we only care about immediate benefit
        net_benefit = replacement_value - 0  # IR player contributes 0 while out

        return net_benefit

    def _build_swap_explanation(
        self,
        ir_player: PlayerStats,
        replacement: PlayerStats,
        net_benefit: float,
        ir_analysis: IRPlayerAnalysis
    ) -> str:
        """Build human-readable explanation for swap recommendation."""
        explanation = (
            f"Drop {ir_player.player_name} (out {ir_analysis.days_until_return} days, "
            f"keep score: {ir_analysis.keep_score}/100) for {replacement.player_name} "
            f"(active now). Net benefit: +{net_benefit:.1f} value over "
            f"{ir_analysis.days_until_return // 7} weeks."
        )
        return explanation
