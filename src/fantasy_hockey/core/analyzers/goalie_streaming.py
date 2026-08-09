"""
Goalie streaming recommendations and quality-of-starts analysis for fantasy hockey.

Combines workload analysis, quality metrics, and schedule difficulty
to recommend goalies for streaming pickups.
"""

from typing import Dict, List, Optional, Tuple

from fantasy_hockey.core.analyzers.goalie_models import (
    GoalieStreamingRecommendation,
    GoalieWorkload,
    QualityOfStart,
)
from fantasy_hockey.core.models import PlayerStats
from fantasy_hockey.utils.logger import get_logger

logger = get_logger(__name__)


class GoalieStreamingAnalyzer:
    """Analyzer for goalie quality-of-starts and streaming recommendations."""

    def __init__(self, goalie_analyzer: "GoalieAnalyzer"):  # noqa: F821
        self._analyzer = goalie_analyzer

    @property
    def nhl_client(self):
        return self._analyzer.nhl_client

    # ========================================================================
    # Quality of Starts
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
        if not season:
            season = self.nhl_client.get_current_season()

        logger.info(f"Analyzing quality of starts for {goalie.player_name}")

        # Get team defensive stats
        team_defense = self._get_team_defense_stats(goalie.team, season)

        # Calculate expected save percentage
        expected_sv_pct = self._calculate_expected_save_pct(team_defense)

        # Get actual save percentage
        actual_sv_pct = goalie.save_percentage or 0.0

        # Calculate save percentage over expected (GSAA-like)
        sv_pct_over_expected = actual_sv_pct - expected_sv_pct

        # Get upcoming schedule
        next_opponents = self._get_upcoming_opponents(goalie.team, season)

        # Calculate schedule difficulty
        schedule_difficulty = self._calculate_schedule_difficulty(next_opponents, season)

        # Calculate overall quality score (0-100)
        quality_score = self._calculate_quality_score(
            sv_pct_over_expected,
            team_defense["rank"],
            schedule_difficulty
        )

        return QualityOfStart(
            player_id=goalie.player_id,
            player_name=goalie.player_name,
            team_goals_against_per_game=team_defense["gaa"],
            team_defensive_rank=team_defense["rank"],
            expected_save_pct=expected_sv_pct,
            actual_save_pct=actual_sv_pct,
            save_pct_over_expected=sv_pct_over_expected,
            next_opponents=next_opponents,
            schedule_difficulty=schedule_difficulty,
            quality_score=quality_score,
        )

    def _get_team_defense_stats(
        self,
        team_abbrev: str,
        season: str
    ) -> Dict[str, float]:
        """
        Get team defensive statistics.

        Args:
            team_abbrev: Team abbreviation
            season: NHL season

        Returns:
            Dict with defensive stats (gaa, rank, etc.)
        """
        try:
            # Get current standings which include goals against
            standings = self.nhl_client.get_standings()

            # Find team in standings
            team_stats = None
            for standing in standings.get("standings", []):
                if standing.get("teamAbbrev", {}).get("default") == team_abbrev:
                    team_stats = standing
                    break

            if not team_stats:
                logger.warning(f"Team {team_abbrev} not found in standings")
                return {"gaa": 3.0, "rank": 16}  # League average defaults

            # Calculate goals against per game
            games_played = team_stats.get("gamesPlayed", 1)
            goals_against = team_stats.get("goalAgainst", 0)
            gaa = goals_against / games_played if games_played > 0 else 3.0

            # Get defensive rank (lower GAA = better = lower rank number)
            # We'll estimate rank based on GAA relative to league average
            # League average GAA is roughly 3.0
            if gaa < 2.5:
                rank = 5  # Top tier defense
            elif gaa < 2.75:
                rank = 10  # Above average
            elif gaa < 3.0:
                rank = 16  # Average
            elif gaa < 3.25:
                rank = 23  # Below average
            else:
                rank = 28  # Poor defense

            return {"gaa": gaa, "rank": rank}

        except Exception as e:
            logger.error(f"Failed to get team defense stats: {e}")
            return {"gaa": 3.0, "rank": 16}  # Default to league average

    def _calculate_expected_save_pct(
        self,
        team_defense: Dict[str, float]
    ) -> float:
        """
        Calculate expected save percentage based on team defense.

        Better team defense = higher expected save percentage.

        Args:
            team_defense: Team defensive stats

        Returns:
            Expected save percentage (0.0-1.0)
        """
        # League average save percentage is roughly 0.905
        league_avg_sv_pct = 0.905

        # Adjust based on team GAA
        team_gaa = team_defense["gaa"]
        league_avg_gaa = 3.0

        # For every 0.25 goals below/above league average,
        # adjust expected SV% by 0.005 (0.5 percentage points)
        gaa_diff = league_avg_gaa - team_gaa
        sv_pct_adjustment = (gaa_diff / 0.25) * 0.005

        expected_sv_pct = league_avg_sv_pct + sv_pct_adjustment

        # Clamp to reasonable range (0.880 - 0.930)
        return max(0.880, min(expected_sv_pct, 0.930))

    def _get_upcoming_opponents(
        self,
        team_abbrev: str,
        season: str,
        num_games: int = 3
    ) -> List[str]:
        """
        Get upcoming opponents for a team.

        Args:
            team_abbrev: Team abbreviation
            season: NHL season
            num_games: Number of upcoming games to fetch

        Returns:
            List of opponent team abbreviations
        """
        try:
            from datetime import date, timedelta

            # Get schedule for next 2 weeks
            start_date = date.today()
            end_date = start_date + timedelta(days=14)

            games = self.nhl_client.get_schedule(
                team_abbrev=team_abbrev,
                start_date=start_date,
                end_date=end_date
            )

            # Extract opponents
            opponents = []
            for game in games[:num_games]:
                # Determine opponent
                home_abbrev = game.home_team.get("abbrev") if isinstance(game.home_team, dict) else game.home_team.abbrev
                away_abbrev = game.away_team.get("abbrev") if isinstance(game.away_team, dict) else game.away_team.abbrev

                if home_abbrev == team_abbrev:
                    opponent = away_abbrev
                else:
                    opponent = home_abbrev
                opponents.append(opponent)

            return opponents

        except Exception as e:
            logger.error(f"Failed to get upcoming opponents: {e}")
            return []

    def _calculate_schedule_difficulty(
        self,
        opponents: List[str],
        season: str
    ) -> str:
        """
        Calculate schedule difficulty based on opponent offensive strength.

        Args:
            opponents: List of opponent team abbreviations
            season: NHL season

        Returns:
            Difficulty rating: "Easy", "Average", "Hard"
        """
        if not opponents:
            return "Average"

        try:
            # Get standings to find opponent offensive stats
            standings = self.nhl_client.get_standings()

            opponent_goals_per_game = []
            for opp in opponents:
                for standing in standings.get("standings", []):
                    if standing.get("teamAbbrev", {}).get("default") == opp:
                        games = standing.get("gamesPlayed", 1)
                        goals = standing.get("goalFor", 0)
                        gpg = goals / games if games > 0 else 3.0
                        opponent_goals_per_game.append(gpg)
                        break

            if not opponent_goals_per_game:
                return "Average"

            # Calculate average opponent GPG
            avg_opp_gpg = sum(opponent_goals_per_game) / len(opponent_goals_per_game)

            # League average is roughly 3.0 GPG
            # Easy: opponents < 2.8 GPG
            # Hard: opponents > 3.2 GPG
            if avg_opp_gpg < 2.8:
                return "Easy"
            elif avg_opp_gpg > 3.2:
                return "Hard"
            else:
                return "Average"

        except Exception as e:
            logger.error(f"Failed to calculate schedule difficulty: {e}")
            return "Average"

    def _calculate_quality_score(
        self,
        sv_pct_over_expected: float,
        team_rank: int,
        schedule_difficulty: str
    ) -> float:
        """
        Calculate overall quality score (0-100).

        Args:
            sv_pct_over_expected: Save percentage above/below expected
            team_rank: Team defensive rank (1-32)
            schedule_difficulty: "Easy", "Average", "Hard"

        Returns:
            Quality score (0-100)
        """
        # Base score starts at 50
        score = 50.0

        # Component 1: Performance vs Expected (±30 points)
        # +0.020 SV% over expected = +30 points
        # -0.020 SV% below expected = -30 points
        performance_score = (sv_pct_over_expected / 0.020) * 30
        score += performance_score

        # Component 2: Team Defense (+20 points for top defense, -20 for bottom)
        # Rank 1 = +20, Rank 16 = 0, Rank 32 = -20
        defense_score = (16 - team_rank) * (20 / 15)
        score += defense_score

        # Component 3: Schedule Difficulty (±10 points)
        if schedule_difficulty == "Easy":
            score += 10
        elif schedule_difficulty == "Hard":
            score -= 10
        # Average = no change

        # Clamp to 0-100 range
        return max(0.0, min(score, 100.0))

    # ========================================================================
    # Goalie Streaming Recommendations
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
        if not season:
            season = self.nhl_client.get_current_season()

        logger.info(f"Generating streaming recommendations for {len(available_goalies)} goalies")

        recommendations = []

        for goalie in available_goalies:
            try:
                rec = self._create_streaming_recommendation(goalie, season)
                recommendations.append(rec)
            except Exception as e:
                logger.warning(f"Failed to create recommendation for {goalie.player_name}: {e}")
                continue

        # Sort by streaming score (highest first)
        recommendations.sort(key=lambda x: x.streaming_score, reverse=True)

        return recommendations[:top_n]

    def _create_streaming_recommendation(
        self,
        goalie: PlayerStats,
        season: str
    ) -> GoalieStreamingRecommendation:
        """
        Create streaming recommendation for a goalie.

        Args:
            goalie: Goalie player stats
            season: NHL season

        Returns:
            GoalieStreamingRecommendation
        """
        from datetime import date, timedelta

        # Get workload analysis
        workload = self._analyzer.analyze_workload(goalie, season)

        # Get quality of starts
        quality = self.analyze_quality_of_starts(goalie, season)

        # Get upcoming games this week
        today = date.today()
        week_end = today + timedelta(days=7)

        games = self.nhl_client.get_schedule(
            team_abbrev=goalie.team,
            start_date=today,
            end_date=week_end
        )

        # Extract opponents and their offensive strength
        opponents = []
        opponent_gpg = []

        try:
            standings = self.nhl_client.get_standings()

            for game in games:
                # Determine opponent
                home_abbrev = game.home_team.get("abbrev") if isinstance(game.home_team, dict) else game.home_team.abbrev
                away_abbrev = game.away_team.get("abbrev") if isinstance(game.away_team, dict) else game.away_team.abbrev

                if home_abbrev == goalie.team:
                    opp_abbrev = away_abbrev
                else:
                    opp_abbrev = home_abbrev

                opponents.append(opp_abbrev)

                # Get opponent offensive stats
                for standing in standings.get("standings", []):
                    if standing.get("teamAbbrev", {}).get("default") == opp_abbrev:
                        opp_games = standing.get("gamesPlayed", 1)
                        opp_goals = standing.get("goalFor", 0)
                        gpg = opp_goals / opp_games if opp_games > 0 else 3.0
                        opponent_gpg.append(gpg)
                        break

        except Exception as e:
            logger.warning(f"Failed to get opponent data: {e}")

        # Calculate average opponent strength (0-100, lower = weaker = better for goalie)
        if opponent_gpg:
            avg_gpg = sum(opponent_gpg) / len(opponent_gpg)
            # Scale: 2.5 GPG = 0 (easiest), 3.5 GPG = 100 (hardest)
            avg_opponent_strength = min(100, max(0, (avg_gpg - 2.5) * 100))
        else:
            avg_opponent_strength = 50.0  # Average

        # Predict likely starts
        likely_starts = self._predict_weekly_starts(workload, len(games))

        # Check for rest advantage (well-rested vs tired opponents on B2B)
        rest_advantage = self._check_rest_advantage(goalie.team, games, season)

        # Calculate streaming score (0-100)
        streaming_score = self._calculate_streaming_score(
            workload=workload,
            quality_score=quality.quality_score,
            games_this_week=len(games),
            likely_starts=likely_starts,
            avg_opponent_strength=avg_opponent_strength,
            rest_advantage=rest_advantage
        )

        # Determine recommendation level
        recommendation, reasoning = self._determine_recommendation(
            streaming_score=streaming_score,
            workload=workload,
            quality_score=quality.quality_score,
            likely_starts=likely_starts,
            opponents=opponents,
            avg_opponent_strength=avg_opponent_strength
        )

        # Get recent stats
        recent_sv_pct = goalie.save_percentage or 0.0
        recent_gaa = goalie.gaa or 3.0

        return GoalieStreamingRecommendation(
            player_id=goalie.player_id,
            player_name=goalie.player_name,
            team=goalie.team,
            games_this_week=len(games),
            opponents=opponents,
            opponent_goals_per_game=opponent_gpg,
            avg_opponent_strength=avg_opponent_strength,
            recent_save_pct=recent_sv_pct,
            recent_gaa=recent_gaa,
            quality_score=quality.quality_score,
            likely_starts=likely_starts,
            rest_advantage=rest_advantage,
            streaming_score=streaming_score,
            recommendation=recommendation,
            reasoning=reasoning,
        )

    def _predict_weekly_starts(
        self,
        workload: GoalieWorkload,
        games_this_week: int
    ) -> int:
        """
        Predict number of starts this week based on workload.

        Args:
            workload: Goalie workload analysis
            games_this_week: Number of team games this week

        Returns:
            Predicted number of starts
        """
        if games_this_week == 0:
            return 0

        # Use recent start percentage
        start_pct = workload.recent_start_pct if workload.games_played_recent >= 3 else workload.season_start_pct

        # Predict starts
        predicted_starts = games_this_week * start_pct

        # Round to nearest integer
        return round(predicted_starts)

    def _check_rest_advantage(
        self,
        team_abbrev: str,
        games: List,
        season: str
    ) -> bool:
        """
        Check if goalie's team has rest advantage in upcoming games.

        Args:
            team_abbrev: Team abbreviation
            games: List of upcoming games
            season: NHL season

        Returns:
            True if team has rest advantage in multiple games
        """
        # This is a simplified version
        # Full implementation would check:
        # - Days of rest for both teams before each game
        # - Opponent playing back-to-back
        # For now, return False (no advantage assumed)
        return False

    def _calculate_streaming_score(
        self,
        workload: GoalieWorkload,
        quality_score: float,
        games_this_week: int,
        likely_starts: int,
        avg_opponent_strength: float,
        rest_advantage: bool
    ) -> float:
        """
        Calculate overall streaming score (0-100).

        Args:
            workload: Goalie workload analysis
            quality_score: Quality of starts score
            games_this_week: Number of games this week
            likely_starts: Predicted starts this week
            avg_opponent_strength: Average opponent strength (0-100)
            rest_advantage: Has rest advantage

        Returns:
            Streaming score (0-100)
        """
        # Component 1: Volume (30% weight)
        # 3+ starts = 30 points, 2 starts = 20, 1 start = 10, 0 starts = 0
        volume_score = min(likely_starts * 10, 30)

        # Component 2: Quality (40% weight)
        # Use quality score directly (0-100) and scale to 40 points
        quality_component = (quality_score / 100) * 40

        # Component 3: Matchup (25% weight)
        # Lower opponent strength = better matchup
        # 0 strength = 25 points, 100 strength = 0 points
        matchup_score = ((100 - avg_opponent_strength) / 100) * 25

        # Component 4: Role/Reliability (5% weight)
        # Starter = 5 points, 1A/1B = 3, Backup = 1
        if workload.role == "Starter":
            role_score = 5
        elif workload.role in ["1A/1B", "Backup"]:
            role_score = 3
        else:
            role_score = 0

        # Bonus for rest advantage
        rest_bonus = 5 if rest_advantage else 0

        # Total score
        total_score = volume_score + quality_component + matchup_score + role_score + rest_bonus

        return min(100.0, total_score)

    def _determine_recommendation(
        self,
        streaming_score: float,
        workload: GoalieWorkload,
        quality_score: float,
        likely_starts: int,
        opponents: List[str],
        avg_opponent_strength: float
    ) -> Tuple[str, List[str]]:
        """
        Determine recommendation level and reasoning.

        Args:
            streaming_score: Overall streaming score
            workload: Goalie workload analysis
            quality_score: Quality of starts score
            likely_starts: Predicted starts
            opponents: List of opponents
            avg_opponent_strength: Average opponent strength

        Returns:
            Tuple of (recommendation level, reasoning list)
        """
        reasoning = []

        # Strong Add (75+)
        if streaming_score >= 75:
            recommendation = "Strong Add"
            if likely_starts >= 3:
                reasoning.append(f"Heavy workload: {likely_starts} starts expected")
            if avg_opponent_strength < 40:
                reasoning.append(f"Favorable matchups vs {', '.join(opponents)}")
            if quality_score > 60:
                reasoning.append(f"Performing above expected (quality: {quality_score:.0f}/100)")

        # Good Stream (60-74)
        elif streaming_score >= 60:
            recommendation = "Good Stream"
            if likely_starts >= 2:
                reasoning.append(f"{likely_starts} starts expected this week")
            if avg_opponent_strength < 50:
                reasoning.append("Above average matchups")
            if workload.role == "Starter":
                reasoning.append(f"Clear starter ({workload.recent_start_pct:.0%} of games)")

        # Risky (50-59)
        elif streaming_score >= 50:
            recommendation = "Risky"
            if likely_starts <= 1:
                reasoning.append(f"Limited volume ({likely_starts} start expected)")
            if workload.role in ["1A/1B", "Backup"]:
                reasoning.append(f"Tandem situation - {workload.role}")
            if quality_score < 50:
                reasoning.append(f"Below average quality (score: {quality_score:.0f}/100)")
            reasoning.append("Only stream if desperate for goalie stats")

        # Avoid (<50)
        else:
            recommendation = "Avoid"
            if likely_starts == 0:
                reasoning.append("Not expected to start this week")
            elif avg_opponent_strength > 60:
                reasoning.append(f"Tough matchups vs {', '.join(opponents)}")
            if quality_score < 40:
                reasoning.append(f"Poor quality metrics ({quality_score:.0f}/100)")
            if workload.role == "3rd String":
                reasoning.append("Third string goalie - unreliable volume")

        # Add workload notes if relevant
        if workload.is_overworked and streaming_score >= 60:
            reasoning.append(f"⚠️ Heavy recent workload - fatigue risk")

        if workload.workload_trend == "Increasing" and streaming_score >= 60:
            reasoning.append(f"✅ Workload trending up")

        return recommendation, reasoning
