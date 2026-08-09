"""
Goalie-specific analysis for fantasy hockey.

Provides advanced goalie metrics including:
- Workload tracking (games per week, starter/backup classification)
- Tandem situation analysis (1A/1B identification)
- Quality of starts metrics
- Streaming recommendations (via GoalieStreamingAnalyzer)
"""

from datetime import datetime, timedelta
from typing import Dict, List, Optional, Tuple

from fantasy_hockey.api.nhl.client import NHLAPIClient
from fantasy_hockey.core.analyzers.goalie_models import (
    BACKUP_THRESHOLD,
    HIGH_WORKLOAD_GPW,
    STARTER_THRESHOLD,
    WORKLOAD_WEEKS,
    GoalieStreamingRecommendation,
    GoalieWorkload,
    QualityOfStart,
    TandemSituation,
)
from fantasy_hockey.core.analyzers.goalie_streaming import GoalieStreamingAnalyzer
from fantasy_hockey.core.models import PlayerStats
from fantasy_hockey.services.player_id_mapper import PlayerIDMapper
from fantasy_hockey.utils.logger import get_logger

logger = get_logger(__name__)


class GoalieAnalyzer:
    """Analyzer for goalie-specific metrics and recommendations."""

    def __init__(
        self,
        nhl_client: Optional[NHLAPIClient] = None,
        player_id_mapper: Optional[PlayerIDMapper] = None,
    ):
        """
        Initialize goalie analyzer.

        Args:
            nhl_client: NHL API client
            player_id_mapper: Player ID mapper service
        """
        self.nhl_client = nhl_client or NHLAPIClient()
        self.player_id_mapper = player_id_mapper or PlayerIDMapper()
        self._streaming_analyzer = GoalieStreamingAnalyzer(self)

    def analyze_workload(
        self,
        goalie: PlayerStats,
        season: Optional[str] = None
    ) -> GoalieWorkload:
        """
        Analyze goalie workload patterns.

        Args:
            goalie: Goalie player stats
            season: NHL season (e.g., "20252026")

        Returns:
            GoalieWorkload analysis
        """
        if not season:
            season = self.nhl_client.get_current_season()

        logger.info(f"Analyzing workload for {goalie.player_name}")

        # Get NHL player ID
        nhl_id = self.player_id_mapper.get_nhl_player_id(goalie.player_name, goalie.team)
        if not nhl_id:
            logger.warning(f"Could not find NHL ID for {goalie.player_name}")
            return self._create_fallback_workload(goalie)

        # Fetch game log
        try:
            game_log = self.nhl_client.get_player_game_log(nhl_id, season, game_type=2)
        except Exception as e:
            logger.error(f"Failed to fetch game log for {goalie.player_name}: {e}")
            return self._create_fallback_workload(goalie)

        if not game_log:
            logger.warning(f"Empty game log for {goalie.player_name}")
            return self._create_fallback_workload(goalie)

        # Parse game log for workload metrics
        workload_metrics = self._calculate_workload_metrics(game_log, goalie.team)

        # Classify goalie role
        role, confidence = self._classify_goalie_role(workload_metrics)

        # Analyze workload trend
        trend, change_pct = self._analyze_workload_trend(workload_metrics)

        # Check for fatigue indicators
        is_overworked = workload_metrics["recent_gpw"] > HIGH_WORKLOAD_GPW

        # Generate notes
        notes = self._generate_workload_notes(workload_metrics, role, trend)

        return GoalieWorkload(
            player_id=goalie.player_id,
            player_name=goalie.player_name,
            team=goalie.team,
            role=role,
            confidence=confidence,
            games_played_season=workload_metrics["games_season"],
            games_played_recent=workload_metrics["games_recent"],
            team_games_season=workload_metrics["team_games_season"],
            team_games_recent=workload_metrics["team_games_recent"],
            season_start_pct=workload_metrics["season_pct"],
            recent_start_pct=workload_metrics["recent_pct"],
            games_per_week_season=workload_metrics["season_gpw"],
            games_per_week_recent=workload_metrics["recent_gpw"],
            workload_trend=trend,
            workload_change_pct=change_pct,
            is_overworked=is_overworked,
            rest_days_avg=workload_metrics["avg_rest"],
            back_to_back_count=workload_metrics["b2b_count"],
            notes=notes,
        )

    def _calculate_workload_metrics(
        self,
        game_log: List[Dict],
        team_abbrev: str
    ) -> Dict:
        """
        Calculate workload metrics from game log.

        Args:
            game_log: NHL API game log entries
            team_abbrev: Team abbreviation

        Returns:
            Dictionary of workload metrics
        """
        # Filter games where goalie actually started
        # NHL API game log includes games where player was dressed but didn't play
        starts = [
            game for game in game_log
            if game.get("toi", "0:00") != "0:00"  # Time on ice > 0
        ]

        if not starts:
            return self._empty_workload_metrics()

        # Get season dates from game log
        game_dates = [
            datetime.strptime(game.get("gameDate"), "%Y-%m-%d")
            for game in starts
            if game.get("gameDate")
        ]

        if not game_dates:
            return self._empty_workload_metrics()

        # Calculate season span
        season_start = min(game_dates)
        season_end = max(game_dates)
        season_weeks = max((season_end - season_start).days / 7, 1)

        # Calculate recent window (last 4 weeks)
        cutoff_date = datetime.now() - timedelta(weeks=WORKLOAD_WEEKS)
        recent_starts = [
            (game, dt) for game, dt in zip(starts, game_dates)
            if dt >= cutoff_date
        ]

        # Count games
        games_season = len(starts)
        games_recent = len(recent_starts)

        # Estimate team games (approximate based on NHL schedule)
        # Average ~3.5 games per week during season
        team_games_season = int(season_weeks * 3.5)
        team_games_recent = int(WORKLOAD_WEEKS * 3.5)

        # Calculate percentages
        season_pct = games_season / team_games_season if team_games_season > 0 else 0
        recent_pct = games_recent / team_games_recent if team_games_recent > 0 else 0

        # Games per week
        season_gpw = games_season / season_weeks if season_weeks > 0 else 0
        recent_gpw = games_recent / WORKLOAD_WEEKS if games_recent > 0 else 0

        # Rest days between starts
        if len(game_dates) >= 2:
            rest_days = [(game_dates[i] - game_dates[i-1]).days - 1
                        for i in range(1, len(game_dates))]
            avg_rest = sum(rest_days) / len(rest_days)
        else:
            avg_rest = 0

        # Back-to-back count (in recent period)
        b2b_count = 0
        if len(recent_starts) >= 2:
            recent_dates = [dt for _, dt in recent_starts]
            for i in range(1, len(recent_dates)):
                if (recent_dates[i] - recent_dates[i-1]).days == 1:
                    b2b_count += 1

        return {
            "games_season": games_season,
            "games_recent": games_recent,
            "team_games_season": team_games_season,
            "team_games_recent": team_games_recent,
            "season_pct": season_pct,
            "recent_pct": recent_pct,
            "season_gpw": season_gpw,
            "recent_gpw": recent_gpw,
            "avg_rest": avg_rest,
            "b2b_count": b2b_count,
        }

    def _empty_workload_metrics(self) -> Dict:
        """Return empty workload metrics."""
        return {
            "games_season": 0,
            "games_recent": 0,
            "team_games_season": 0,
            "team_games_recent": 0,
            "season_pct": 0.0,
            "recent_pct": 0.0,
            "season_gpw": 0.0,
            "recent_gpw": 0.0,
            "avg_rest": 0.0,
            "b2b_count": 0,
        }

    def _classify_goalie_role(
        self,
        metrics: Dict
    ) -> Tuple[str, float]:
        """
        Classify goalie role based on workload.

        Args:
            metrics: Workload metrics

        Returns:
            Tuple of (role, confidence)
        """
        season_pct = metrics["season_pct"]
        recent_pct = metrics["recent_pct"]

        # Use recent data if available, otherwise season
        primary_pct = recent_pct if metrics["games_recent"] >= 5 else season_pct

        # Clear starter: 60%+ of games
        if primary_pct >= STARTER_THRESHOLD:
            confidence = min(primary_pct, 0.95)
            return "Starter", confidence

        # Backup: 35-60% of games
        elif primary_pct >= BACKUP_THRESHOLD:
            # Check if it's a true 1A/1B split (45-55%)
            if 0.45 <= primary_pct <= 0.55:
                return "1A/1B", 0.70
            else:
                return "Backup", 0.75

        # Third string: <35% of games
        else:
            return "3rd String", 0.80

    def _analyze_workload_trend(
        self,
        metrics: Dict
    ) -> Tuple[str, float]:
        """
        Analyze workload trend (increasing/decreasing/stable).

        Args:
            metrics: Workload metrics

        Returns:
            Tuple of (trend, change_pct)
        """
        season_pct = metrics["season_pct"]
        recent_pct = metrics["recent_pct"]

        if metrics["games_recent"] < 3:
            # Not enough recent data
            return "Stable", 0.0

        # Calculate percentage point change
        change_pct = recent_pct - season_pct

        # Classify trend
        if change_pct > 0.10:  # 10+ percentage points increase
            return "Increasing", change_pct
        elif change_pct < -0.10:  # 10+ percentage points decrease
            return "Decreasing", change_pct
        else:
            return "Stable", change_pct

    def _generate_workload_notes(
        self,
        metrics: Dict,
        role: str,
        trend: str
    ) -> List[str]:
        """
        Generate human-readable workload notes.

        Args:
            metrics: Workload metrics
            role: Classified role
            trend: Workload trend

        Returns:
            List of note strings
        """
        notes = []

        # Role note
        gpw = metrics["recent_gpw"]
        if role == "Starter":
            notes.append(f"Clear starter - {gpw:.1f} games/week recently")
        elif role == "1A/1B":
            notes.append(f"Tandem situation - {gpw:.1f} games/week")
        elif role == "Backup":
            notes.append(f"Backup role - {gpw:.1f} games/week")
        else:
            notes.append(f"Limited playing time - {gpw:.1f} games/week")

        # Trend note
        if trend == "Increasing":
            notes.append(f"Workload trending up (+{metrics['recent_pct'] - metrics['season_pct']:.1%})")
        elif trend == "Decreasing":
            notes.append(f"Workload trending down ({metrics['recent_pct'] - metrics['season_pct']:.1%})")

        # Fatigue note
        if metrics["recent_gpw"] > HIGH_WORKLOAD_GPW:
            notes.append(f"⚠️ Heavy workload - {metrics['b2b_count']} B2B starts recently")

        # Rest note
        if metrics["avg_rest"] < 2.0 and metrics["games_season"] > 10:
            notes.append(f"Limited rest - avg {metrics['avg_rest']:.1f} days between starts")

        return notes

    def _create_fallback_workload(self, goalie: PlayerStats) -> GoalieWorkload:
        """
        Create fallback workload when API data unavailable.

        Args:
            goalie: Goalie player stats

        Returns:
            GoalieWorkload with estimated values
        """
        # Estimate based on games played
        games = goalie.games_played

        # Rough classification based on GP
        if games >= 20:
            role = "Starter"
            confidence = 0.50
        elif games >= 10:
            role = "Backup"
            confidence = 0.40
        else:
            role = "3rd String"
            confidence = 0.30

        return GoalieWorkload(
            player_id=goalie.player_id,
            player_name=goalie.player_name,
            team=goalie.team,
            role=role,
            confidence=confidence,
            games_played_season=games,
            games_played_recent=0,
            team_games_season=0,
            team_games_recent=0,
            season_start_pct=0.0,
            recent_start_pct=0.0,
            games_per_week_season=0.0,
            games_per_week_recent=0.0,
            workload_trend="Unknown",
            workload_change_pct=0.0,
            is_overworked=False,
            rest_days_avg=0.0,
            back_to_back_count=0,
            notes=["⚠️ Using estimated workload (API data unavailable)"],
        )

    # ========================================================================
    # Tandem Situation Analysis
    # ========================================================================

    def analyze_tandem(
        self,
        goalies: List[PlayerStats],
        team: str,
        season: Optional[str] = None
    ) -> TandemSituation:
        """
        Analyze goalie tandem situation for a team.

        Args:
            goalies: List of goalies on the team
            team: Team abbreviation
            season: NHL season

        Returns:
            TandemSituation analysis
        """
        if not goalies:
            return TandemSituation(
                team=team,
                situation_type="Unknown",
                analysis="No goalie data available"
            )

        logger.info(f"Analyzing tandem situation for {team}")

        # Get workload for each goalie
        workloads = []
        for goalie in goalies:
            try:
                workload = self.analyze_workload(goalie, season)
                workloads.append((goalie, workload))
            except Exception as e:
                logger.warning(f"Failed to analyze {goalie.player_name}: {e}")
                continue

        if not workloads:
            return TandemSituation(
                team=team,
                situation_type="Unknown",
                analysis="Unable to fetch goalie data"
            )

        # Sort by games played (most to least)
        workloads.sort(key=lambda x: x[1].games_played_season, reverse=True)

        # Classify situation based on workload distribution
        situation = self._classify_tandem_situation(workloads)

        # Analyze usage patterns
        self._analyze_usage_patterns(situation, workloads, season)

        return situation

    def _classify_tandem_situation(
        self,
        workloads: List[Tuple[PlayerStats, GoalieWorkload]]
    ) -> TandemSituation:
        """
        Classify the tandem situation.

        Args:
            workloads: List of (goalie, workload) tuples

        Returns:
            TandemSituation with classification
        """
        team = workloads[0][1].team if workloads else "UNK"

        # Single goalie with significant playing time
        if len(workloads) == 1:
            goalie, workload = workloads[0]
            return TandemSituation(
                team=team,
                situation_type="Clear Starter",
                primary_goalie=goalie.player_name,
                primary_start_pct=workload.season_start_pct,
                analysis=f"{goalie.player_name} is the clear starter ({workload.season_start_pct:.1%} of games)"
            )

        # Multiple goalies - analyze distribution
        primary_goalie, primary_workload = workloads[0]
        secondary_goalie, secondary_workload = workloads[1]

        primary_pct = primary_workload.season_start_pct
        secondary_pct = secondary_workload.season_start_pct

        # Check for third-string presence
        third_goalie = None
        if len(workloads) > 2:
            third_goalie = workloads[2][0].player_name

        # Clear starter (60%+ vs <35%)
        if primary_pct >= STARTER_THRESHOLD and secondary_pct < BACKUP_THRESHOLD:
            return TandemSituation(
                team=team,
                situation_type="Clear Starter",
                primary_goalie=primary_goalie.player_name,
                primary_start_pct=primary_pct,
                secondary_goalie=secondary_goalie.player_name,
                secondary_start_pct=secondary_pct,
                third_goalie=third_goalie,
                analysis=f"{primary_goalie.player_name} is the clear starter ({primary_pct:.1%}), "
                        f"{secondary_goalie.player_name} is backup ({secondary_pct:.1%})"
            )

        # True 1A/1B tandem (both 40-60%)
        elif 0.40 <= primary_pct <= 0.60 and 0.40 <= secondary_pct <= 0.60:
            return TandemSituation(
                team=team,
                situation_type="1A/1B",
                primary_goalie=primary_goalie.player_name,
                primary_start_pct=primary_pct,
                secondary_goalie=secondary_goalie.player_name,
                secondary_start_pct=secondary_pct,
                third_goalie=third_goalie,
                analysis=f"True tandem: {primary_goalie.player_name} ({primary_pct:.1%}) "
                        f"and {secondary_goalie.player_name} ({secondary_pct:.1%}) split time evenly"
            )

        # Platoon (both playing but uneven split)
        elif primary_pct > 0.35 and secondary_pct > 0.25:
            return TandemSituation(
                team=team,
                situation_type="Platoon",
                primary_goalie=primary_goalie.player_name,
                primary_start_pct=primary_pct,
                secondary_goalie=secondary_goalie.player_name,
                secondary_start_pct=secondary_pct,
                third_goalie=third_goalie,
                analysis=f"{primary_goalie.player_name} gets more starts ({primary_pct:.1%}) "
                        f"but {secondary_goalie.player_name} plays regularly ({secondary_pct:.1%})"
            )

        # Uncertain (games distributed among 3+ goalies)
        else:
            return TandemSituation(
                team=team,
                situation_type="Uncertain",
                primary_goalie=primary_goalie.player_name,
                primary_start_pct=primary_pct,
                secondary_goalie=secondary_goalie.player_name,
                secondary_start_pct=secondary_pct,
                third_goalie=third_goalie,
                analysis=f"Unclear situation - starts distributed among multiple goalies"
            )

    def _analyze_usage_patterns(
        self,
        situation: TandemSituation,
        workloads: List[Tuple[PlayerStats, GoalieWorkload]],
        season: Optional[str]
    ) -> None:
        """
        Analyze usage patterns to detect rest-based, opponent-based, or hot-hand usage.

        Args:
            situation: TandemSituation to update
            workloads: List of (goalie, workload) tuples
            season: NHL season

        Note:
            Modifies situation in-place with pattern analysis
        """
        # Only analyze patterns for tandem/platoon situations
        if situation.situation_type not in ["1A/1B", "Platoon"]:
            return

        if len(workloads) < 2:
            return

        primary_goalie, primary_workload = workloads[0]
        secondary_goalie, secondary_workload = workloads[1]

        # Check for rest-based pattern
        # If both goalies have good rest (avg 2+ days), likely rest-based rotation
        avg_rest = (primary_workload.rest_days_avg + secondary_workload.rest_days_avg) / 2
        if avg_rest >= 2.0:
            situation.rest_based = True
            situation.analysis += " | Appears to be rest-based rotation"

        # Check for hot-hand pattern
        # Recent workload significantly different from season = hot hand
        primary_trend_change = abs(primary_workload.workload_change_pct)
        secondary_trend_change = abs(secondary_workload.workload_change_pct)

        if primary_trend_change > 0.15 or secondary_trend_change > 0.15:
            situation.hot_hand = True
            if primary_workload.workload_trend == "Increasing":
                situation.analysis += f" | {primary_goalie.player_name} getting more starts recently"
            elif secondary_workload.workload_trend == "Increasing":
                situation.analysis += f" | {secondary_goalie.player_name} getting more starts recently"

        # Note: Opponent-based analysis would require fetching game-by-game opponent data
        # and correlating with goalie starts. This is complex and may not be worth it.
        # Leaving as False for now, but could be implemented later.

    def predict_next_start(
        self,
        goalies: List[PlayerStats],
        team: str,
        days_since_last_start: Dict[str, int],
        season: Optional[str] = None
    ) -> Dict[str, float]:
        """
        Predict probability of each goalie starting next game.

        Args:
            goalies: List of goalies on team
            team: Team abbreviation
            days_since_last_start: Dict mapping goalie name to days since last start
            season: NHL season

        Returns:
            Dict mapping goalie name to start probability (0.0-1.0)
        """
        # Analyze tandem situation
        tandem = self.analyze_tandem(goalies, team, season)

        # Get workloads
        workloads = {
            goalie.player_name: self.analyze_workload(goalie, season)
            for goalie in goalies
        }

        probabilities = {}

        # Clear starter situation
        if tandem.situation_type == "Clear Starter":
            # Starter gets 75% probability, backup 25%
            probabilities[tandem.primary_goalie] = 0.75
            if tandem.secondary_goalie:
                probabilities[tandem.secondary_goalie] = 0.25

        # 1A/1B situation
        elif tandem.situation_type == "1A/1B":
            # Base probabilities on season percentages
            total_pct = tandem.primary_start_pct + tandem.secondary_start_pct
            if total_pct > 0:
                probabilities[tandem.primary_goalie] = tandem.primary_start_pct / total_pct
                probabilities[tandem.secondary_goalie] = tandem.secondary_start_pct / total_pct
            else:
                probabilities[tandem.primary_goalie] = 0.50
                probabilities[tandem.secondary_goalie] = 0.50

            # Adjust based on rest
            if tandem.rest_based:
                # Favor goalie with more rest
                for goalie_name, days_rest in days_since_last_start.items():
                    if goalie_name in probabilities:
                        # Bonus for rest (0.1 per day of rest, max +0.3)
                        rest_bonus = min(days_rest * 0.1, 0.3)
                        probabilities[goalie_name] = min(probabilities[goalie_name] + rest_bonus, 0.95)

                # Re-normalize to sum to 1.0
                total = sum(probabilities.values())
                if total > 0:
                    probabilities = {k: v/total for k, v in probabilities.items()}

            # Adjust based on hot hand
            if tandem.hot_hand:
                # Favor goalie with increasing trend
                for goalie_name, workload in workloads.items():
                    if goalie_name in probabilities and workload.workload_trend == "Increasing":
                        probabilities[goalie_name] = min(probabilities[goalie_name] + 0.15, 0.95)

                # Re-normalize
                total = sum(probabilities.values())
                if total > 0:
                    probabilities = {k: v/total for k, v in probabilities.items()}

        # Platoon situation
        elif tandem.situation_type == "Platoon":
            # Use season percentages
            total_pct = tandem.primary_start_pct + tandem.secondary_start_pct
            if total_pct > 0:
                probabilities[tandem.primary_goalie] = tandem.primary_start_pct / total_pct
                probabilities[tandem.secondary_goalie] = tandem.secondary_start_pct / total_pct
            else:
                probabilities[tandem.primary_goalie] = 0.60
                probabilities[tandem.secondary_goalie] = 0.40

        # Uncertain situation - equal probability
        else:
            num_goalies = len([g for g in goalies if g.games_played > 0])
            if num_goalies > 0:
                prob = 1.0 / num_goalies
                for goalie in goalies:
                    if goalie.games_played > 0:
                        probabilities[goalie.player_name] = prob

        return probabilities

    # ========================================================================
    # Quality of Starts (delegated to GoalieStreamingAnalyzer)
    # ========================================================================

    def analyze_quality_of_starts(
        self,
        goalie: PlayerStats,
        season: Optional[str] = None
    ) -> QualityOfStart:
        """
        Analyze quality of starts for a goalie.

        Considers team defense strength, expected vs actual save percentage,
        and upcoming schedule difficulty.

        Args:
            goalie: Goalie player stats
            season: NHL season

        Returns:
            QualityOfStart analysis
        """
        return self._streaming_analyzer.analyze_quality_of_starts(goalie, season)

    # ========================================================================
    # Goalie Streaming Recommendations (delegated to GoalieStreamingAnalyzer)
    # ========================================================================

    def get_streaming_recommendations(
        self,
        available_goalies: List[PlayerStats],
        season: Optional[str] = None,
        top_n: int = 10
    ) -> List[GoalieStreamingRecommendation]:
        """
        Get goalie streaming recommendations for the week.

        Combines workload analysis, quality metrics, and schedule difficulty
        to recommend goalies for streaming.

        Args:
            available_goalies: List of available goalies (free agents)
            season: NHL season
            top_n: Number of top recommendations to return

        Returns:
            List of GoalieStreamingRecommendation sorted by streaming score
        """
        return self._streaming_analyzer.get_streaming_recommendations(
            available_goalies, season, top_n
        )
