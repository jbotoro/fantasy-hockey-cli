"""Matchup predictor - predict weekly head-to-head matchup outcomes."""

from datetime import date
from typing import Dict, List, Optional, Tuple

import numpy as np

from fantasy_hockey.config.constants import LEAGUE_AVG_GAA, LEAGUE_AVG_SV_PCT, RATE_STATS
from fantasy_hockey.core.analyzers.base import BaseAnalyzer
from fantasy_hockey.utils.logger import get_logger

logger = get_logger(__name__)
from fantasy_hockey.core.analyzers.performance_analyzer import (
    PerformanceAnalyzer,
    PlayerPerformanceProfile
)
from fantasy_hockey.core.models import MatchupPrediction, PlayerStats
from fantasy_hockey.core.scorers.category_scorer import CategoryScorer
from fantasy_hockey.core.scorers.z_score import ZScoreCalculator


class MatchupPredictor(BaseAnalyzer):
    """Predict head-to-head matchup outcomes category by category with advanced performance analysis."""

    def __init__(self, performance_analyzer: Optional[PerformanceAnalyzer] = None):
        """Initialize matchup predictor."""
        super().__init__("MatchupPredictor")
        self.z_score_calc = ZScoreCalculator()
        self.category_scorer = CategoryScorer()
        self.performance_analyzer = performance_analyzer or PerformanceAnalyzer()

    def analyze(
        self,
        team_roster: List[PlayerStats],
        opponent_roster: List[PlayerStats],
        team_schedule: Dict[int, int],  # {player_id: games_remaining}
        opponent_schedule: Dict[int, int],
        league_players: List[PlayerStats],
        week: int,
        team_name: str = "Your Team",
        opponent_name: str = "Opponent",
        categories: List[str] = None,
        team_weekly_roster: List[PlayerStats] = None,
        opponent_weekly_roster: List[PlayerStats] = None,
    ) -> MatchupPrediction:
        """
        Predict matchup outcome for a week.

        Bug #1 Fix (Jan 2026): Now accepts weekly rosters to calculate
        Total = actual_weekly_stats + projected_remaining_stats

        Args:
            team_roster: Your team's roster (season stats for per-game averages)
            opponent_roster: Opponent's roster (season stats)
            team_schedule: Games remaining for your players
            opponent_schedule: Games remaining for opponent's players
            league_players: All league players (for z-score context)
            week: Week number
            team_name: Your team's name
            opponent_name: Opponent's name
            categories: Categories to predict (default: all)
            team_weekly_roster: Your team's current week stats (optional)
            opponent_weekly_roster: Opponent's current week stats (optional)

        Returns:
            MatchupPrediction object
        """
        self.log_analysis_start(
            week=week,
            team=team_name,
            opponent=opponent_name,
        )

        if categories is None:
            categories = self.category_scorer.categories

        # Create a category scorer with league-specific categories
        scorer = CategoryScorer(categories=categories)

        # Project stats for both teams
        # Bug #1 Fix: Pass weekly rosters for actual + projected calculation
        team_projections = self._project_team_stats(
            team_roster, team_schedule, categories, scorer,
            weekly_roster=team_weekly_roster
        )
        opponent_projections = self._project_team_stats(
            opponent_roster, opponent_schedule, categories, scorer,
            weekly_roster=opponent_weekly_roster
        )

        # Compare category by category
        category_predictions = {}
        wins = 0
        losses = 0
        ties = 0

        for category in categories:
            team_value = team_projections.get(category, 0.0)
            opp_value = opponent_projections.get(category, 0.0)

            # Determine winner
            if category == "GAA":  # Lower is better
                if team_value < opp_value:
                    winner = "team"
                    wins += 1
                elif opp_value < team_value:
                    winner = "opponent"
                    losses += 1
                else:
                    winner = "tie"
                    ties += 1
            else:  # Higher is better
                if team_value > opp_value:
                    winner = "team"
                    wins += 1
                elif opp_value > team_value:
                    winner = "opponent"
                    losses += 1
                else:
                    winner = "tie"
                    ties += 1

            # Bug #2 Fix (Jan 2026): Calculate per-category confidence based on margin
            category_confidence = self._calculate_margin_confidence(
                team_value, opp_value, category
            )

            category_predictions[category] = {
                "team_value": team_value,
                "opponent_value": opp_value,
                "winner": winner,
                "margin": abs(team_value - opp_value),
                "confidence": category_confidence,
            }

        # Calculate confidence (simplified - based on margin of victory)
        if wins + losses + ties > 0:
            win_pct = wins / (wins + losses + ties)
            confidence = win_pct
        else:
            confidence = 0.5

        prediction = MatchupPrediction(
            week=week,
            team_name=team_name,
            opponent_name=opponent_name,
            category_predictions=category_predictions,
            projected_wins=wins,
            projected_losses=losses,
            projected_ties=ties,
            confidence=confidence,
        )

        self.log_analysis_complete()
        return prediction

    def simulate_matchup(
        self,
        team_roster: List[PlayerStats],
        opponent_roster: List[PlayerStats],
        team_schedule: Dict[int, int],
        opponent_schedule: Dict[int, int],
        league_players: List[PlayerStats],
        week: int,
        iterations: int = 1000,
        team_name: str = "Your Team",
        opponent_name: str = "Opponent",
    ) -> Dict[str, any]:
        """
        Run Monte Carlo simulation of matchup outcomes.

        Args:
            team_roster: Your team's roster
            opponent_roster: Opponent's roster
            team_schedule: Games remaining for your players
            opponent_schedule: Games remaining for opponent's players
            league_players: All league players
            week: Week number
            iterations: Number of simulations to run
            team_name: Team name
            opponent_name: Opponent name

        Returns:
            Simulation results with win probabilities
        """
        self.log_analysis_start(
            week=week,
            iterations=iterations,
        )

        team_wins = 0
        opponent_wins = 0
        ties = 0

        category_win_counts = {
            "team": {cat: 0 for cat in self.category_scorer.categories},
            "opponent": {cat: 0 for cat in self.category_scorer.categories},
            "tie": {cat: 0 for cat in self.category_scorer.categories},
        }

        for _ in range(iterations):
            # Add variance to projections (simulate randomness)
            team_sim = self._simulate_team_performance(team_roster, team_schedule)
            opp_sim = self._simulate_team_performance(
                opponent_roster, opponent_schedule
            )

            # Determine winner
            comparison = self.category_scorer.compare_categories(team_sim, opp_sim)

            t_wins, o_wins, t_ties = self.category_scorer.calculate_category_wins(
                team_sim, opp_sim
            )

            if t_wins > o_wins:
                team_wins += 1
            elif o_wins > t_wins:
                opponent_wins += 1
            else:
                ties += 1

            # Track category wins
            for category, result in comparison.items():
                if result == "team1":
                    category_win_counts["team"][category] += 1
                elif result == "team2":
                    category_win_counts["opponent"][category] += 1
                else:
                    category_win_counts["tie"][category] += 1

        # Calculate probabilities
        team_win_prob = team_wins / iterations
        opponent_win_prob = opponent_wins / iterations
        tie_prob = ties / iterations

        # Category win probabilities
        category_probs = {}
        for category in self.category_scorer.categories:
            category_probs[category] = {
                "team_win_prob": category_win_counts["team"][category] / iterations,
                "opponent_win_prob": category_win_counts["opponent"][category]
                / iterations,
                "tie_prob": category_win_counts["tie"][category] / iterations,
            }

        results = {
            "iterations": iterations,
            "team_win_probability": team_win_prob,
            "opponent_win_probability": opponent_win_prob,
            "tie_probability": tie_prob,
            "category_probabilities": category_probs,
            "expected_team_wins": sum(
                p["team_win_prob"] for p in category_probs.values()
            ),
            "expected_opponent_wins": sum(
                p["opponent_win_prob"] for p in category_probs.values()
            ),
        }

        self.log_analysis_complete()
        return results

    def _project_team_stats(
        self,
        roster: List[PlayerStats],
        schedule: Dict[int, int],
        categories: List[str],
        scorer: CategoryScorer = None,
        weekly_roster: List[PlayerStats] = None,
    ) -> Dict[str, float]:
        """
        Project team stats for the week.

        Bug #1 Fix (Jan 2026): Now accepts weekly_roster to calculate
        Total = actual_weekly_stats + projected_remaining_stats

        Args:
            roster: Season stats roster (for per-game averages)
            schedule: Games remaining {player_id: games}
            categories: Categories to project
            scorer: CategoryScorer instance
            weekly_roster: Current week's actual stats (optional)

        Returns:
            Projected team stats for the week
        """
        if scorer is None:
            scorer = self.category_scorer

        # IR Enhancement - Phase 1: Filter out IR players from projections
        # Filter out players in IR or IR+ slots
        active_roster = [p for p in roster if p.selected_position not in ['IR', 'IR+']]

        team_stats = {cat: 0.0 for cat in categories}

        # BUG FIX (Dec 20, 2025) - Bug #3 & #5:
        # Track goalie rate stats separately for proper weighted averaging
        # - Bug #3: Simple averaging of SV%/GAA is mathematically wrong
        # - Bug #5: Was counting goalies from full roster, not active_roster
        goalie_weighted_gaa = 0.0
        goalie_weighted_svp = 0.0
        goalie_total_games = 0

        # Bug #1 Fix: Build lookup for weekly stats by player_id
        weekly_stats_by_id = {}
        if weekly_roster:
            for player in weekly_roster:
                weekly_stats_by_id[player.player_id] = player

        for player in active_roster:
            games = schedule.get(player.player_id, 0)

            # Bug #1 Fix: Get this player's actual weekly stats if available
            weekly_player = weekly_stats_by_id.get(player.player_id)

            # Project stats for REMAINING games only (using season per-game averages)
            if games > 0:
                player_proj = scorer.project_stats(
                    player, games, use_per_game=True
                )

                # Handle goalie rate stats separately (weighted by games)
                if player.position == "G":
                    if "GAA" in player_proj:
                        goalie_weighted_gaa += player_proj["GAA"] * games
                    if "SV%" in player_proj:
                        goalie_weighted_svp += player_proj["SV%"] * games
                    goalie_total_games += games

                # Add projected stats to team totals
                for category, value in player_proj.items():
                    if category in team_stats:
                        # Don't sum rate stats - they'll be calculated as weighted averages
                        if category in ["GAA", "SV%"] and player.position == "G":
                            continue
                        team_stats[category] += value

            # Bug #1 Fix: Add actual weekly stats earned so far
            if weekly_player:
                # Add actual counting stats from this week
                stat_map = {
                    "G": "goals", "A": "assists", "PTS": "points",
                    "+/-": "plus_minus", "PIM": "pim",
                    "PPG": "ppg", "PPA": "ppa", "PPP": "ppp",
                    "SHG": "shg", "SHA": "sha", "SHP": "shp",
                    "SOG": "shots", "HIT": "hits", "BLK": "blocks",
                    "FW": "faceoff_wins",
                    "W": "wins", "SV": "saves", "SHO": "shutouts"
                }

                for category, attr in stat_map.items():
                    if category in team_stats:
                        weekly_value = getattr(weekly_player, attr, 0) or 0
                        team_stats[category] += weekly_value

                # Track goalie rate stats from weekly games for weighted averaging
                if weekly_player.position == "G" and weekly_player.games_played > 0:
                    weekly_games = weekly_player.games_played
                    if weekly_player.gaa is not None:
                        goalie_weighted_gaa += weekly_player.gaa * weekly_games
                    if weekly_player.save_percentage is not None:
                        goalie_weighted_svp += weekly_player.save_percentage * weekly_games
                    goalie_total_games += weekly_games

        # Calculate weighted averages for GAA and SV%
        # Weight by games played (approximation for saves/shots weighting)
        if goalie_total_games > 0:
            if "GAA" in team_stats:
                team_stats["GAA"] = goalie_weighted_gaa / goalie_total_games
            if "SV%" in team_stats:
                team_stats["SV%"] = goalie_weighted_svp / goalie_total_games
        else:
            # Bug #3 Fix: Fallback to league averages when no goalie data
            # Without this, opponent goalie stats show 0 (SV%=0 is worst possible)
            logger.info("No goalie projections available, using league-average fallback")
            if "GAA" in team_stats:
                team_stats["GAA"] = LEAGUE_AVG_GAA
            if "SV%" in team_stats:
                team_stats["SV%"] = LEAGUE_AVG_SV_PCT

        return team_stats

    def _simulate_team_performance(
        self, roster: List[PlayerStats], schedule: Dict[int, int]
    ) -> Dict[str, float]:
        """Simulate team performance with variance."""
        team_stats = {}

        for category in self.category_scorer.categories:
            total = 0.0

            for player in roster:
                games = schedule.get(player.player_id, 0)
                if games == 0:
                    continue

                # Get per-game average
                per_game = player.get_per_game_stat(
                    self.category_scorer._map_category_to_stat(category)
                )

                # Add random variance (±20%)
                variance = np.random.normal(1.0, 0.2)
                simulated_value = per_game * games * max(0, variance)

                total += simulated_value

            team_stats[category] = total

        return team_stats

    def _calculate_margin_confidence(
        self,
        team_value: float,
        opp_value: float,
        category: str
    ) -> float:
        """
        Calculate confidence for a category based on projected margin.

        Bug #2 Fix (Jan 2026): Per-category confidence based on margin size.

        The confidence represents how likely the current leader is to win:
        - 50% = dead even, could go either way
        - 60% = slight edge
        - 75% = solid lead
        - 90%+ = commanding lead

        Args:
            team_value: Your team's projected value
            opp_value: Opponent's projected value
            category: Category name (for special handling of rate stats)

        Returns:
            Confidence score between 0.50 and 0.95
        """
        # Handle zero/zero edge case
        if team_value == 0 and opp_value == 0:
            return 0.50

        # Calculate relative margin
        total = team_value + opp_value
        if total == 0:
            return 0.50

        # Percentage difference from 50-50
        # If values are 60 vs 40, pct_diff = |60-40|/100 = 0.20
        pct_diff = abs(team_value - opp_value) / total

        # Special handling for rate stats (SV%, GAA) - smaller differences matter more
        if category in ["SV%", "GAA"]:
            # For SV%: .920 vs .900 = 2% difference but that's HUGE
            # For GAA: 2.50 vs 3.00 = 0.50 difference is significant
            # Amplify the margin effect for rate stats
            pct_diff = pct_diff * 3.0

        # Convert percentage difference to confidence
        # Using a logistic-like curve:
        # - pct_diff = 0 -> confidence = 0.50
        # - pct_diff = 0.10 -> confidence ~= 0.60
        # - pct_diff = 0.30 -> confidence ~= 0.75
        # - pct_diff = 0.50+ -> confidence ~= 0.90
        confidence = 0.50 + (pct_diff * 0.90)

        # Clamp between 50% and 95%
        return np.clip(confidence, 0.50, 0.95)

    def identify_key_matchups(
        self,
        prediction: MatchupPrediction,
        threshold: float = 0.1,
    ) -> List[Dict]:
        """
        Identify close categories that could swing the matchup.

        Args:
            prediction: Matchup prediction
            threshold: Margin threshold for "close" categories

        Returns:
            List of key matchup categories
        """
        key_matchups = []

        for category, pred in prediction.category_predictions.items():
            team_val = pred["team_value"]
            opp_val = pred["opponent_value"]

            # Calculate percentage difference
            if team_val + opp_val > 0:
                pct_diff = abs(team_val - opp_val) / (team_val + opp_val)

                if pct_diff <= threshold:
                    key_matchups.append(
                        {
                            "category": category,
                            "team_value": team_val,
                            "opponent_value": opp_val,
                            "current_leader": pred["winner"],
                            "closeness": 1.0 - pct_diff,  # Higher = closer
                        }
                    )

        # Sort by closeness
        key_matchups.sort(key=lambda x: x["closeness"], reverse=True)

        return key_matchups

    def analyze_with_performance_data(
        self,
        team_roster: List[PlayerStats],
        opponent_roster: List[PlayerStats],
        team_schedule: Dict[int, int],
        opponent_schedule: Dict[int, int],
        team_recent_performance: Dict[int, List[PlayerStats]],
        opponent_recent_performance: Dict[int, List[PlayerStats]],
        week: int,
        team_name: str = "Your Team",
        opponent_name: str = "Opponent",
        categories: List[str] = None,
    ) -> MatchupPrediction:
        """
        Enhanced matchup prediction using recent performance trends.

        Args:
            team_roster: Your team's current roster
            opponent_roster: Opponent's current roster
            team_schedule: Games remaining for your players
            opponent_schedule: Games remaining for opponent's players
            team_recent_performance: Recent weekly stats for your players
            opponent_recent_performance: Recent weekly stats for opponent
            week: Week number
            team_name: Your team's name
            opponent_name: Opponent's name
            categories: Categories to predict

        Returns:
            Enhanced MatchupPrediction with performance insights
        """
        self.log_analysis_start(
            week=week,
            team=team_name,
            opponent=opponent_name,
        )

        if categories is None:
            categories = self.category_scorer.categories

        # Create performance profiles for all players
        team_profiles = self._create_performance_profiles(
            team_roster, team_recent_performance, categories
        )
        opponent_profiles = self._create_performance_profiles(
            opponent_roster, opponent_recent_performance, categories
        )

        # Project stats using enhanced performance-based projections
        team_projections = self._project_team_stats_enhanced(
            team_roster, team_schedule, team_profiles, categories
        )
        opponent_projections = self._project_team_stats_enhanced(
            opponent_roster, opponent_schedule, opponent_profiles, categories
        )

        # Compare category by category
        category_predictions = {}
        wins = 0
        losses = 0
        ties = 0
        total_confidence = 0.0

        for category in categories:
            team_value = team_projections.get(category, 0.0)
            opp_value = opponent_projections.get(category, 0.0)

            # Determine winner
            if category == "GAA":  # Lower is better
                if team_value < opp_value:
                    winner = "team"
                    wins += 1
                elif opp_value < team_value:
                    winner = "opponent"
                    losses += 1
                else:
                    winner = "tie"
                    ties += 1
            else:  # Higher is better
                if team_value > opp_value:
                    winner = "team"
                    wins += 1
                elif opp_value > team_value:
                    winner = "opponent"
                    losses += 1
                else:
                    winner = "tie"
                    ties += 1

            # Calculate category-specific confidence
            # Bug #2 Fix (Jan 2026): Pass actual values to factor in margin
            category_confidence = self._calculate_category_confidence(
                team_profiles, opponent_profiles, category,
                team_value=team_value, opp_value=opp_value
            )
            total_confidence += category_confidence

            category_predictions[category] = {
                "team_value": team_value,
                "opponent_value": opp_value,
                "winner": winner,
                "margin": abs(team_value - opp_value),
                "confidence": category_confidence,
            }

        # Overall confidence based on margin and player consistency
        if len(categories) > 0:
            avg_confidence = total_confidence / len(categories)
            win_pct = wins / (wins + losses + ties) if (wins + losses + ties) > 0 else 0.5

            # Combine win percentage with average confidence
            overall_confidence = (win_pct * 0.6) + (avg_confidence * 0.4)
        else:
            overall_confidence = 0.5

        prediction = MatchupPrediction(
            week=week,
            team_name=team_name,
            opponent_name=opponent_name,
            category_predictions=category_predictions,
            projected_wins=wins,
            projected_losses=losses,
            projected_ties=ties,
            confidence=overall_confidence,
        )

        self.log_analysis_complete()
        return prediction

    def _create_performance_profiles(
        self,
        roster: List[PlayerStats],
        recent_performance: Dict[int, List[PlayerStats]],
        categories: List[str]
    ) -> Dict[int, PlayerPerformanceProfile]:
        """Create performance profiles for all players."""
        profiles = {}

        for player in roster:
            recent_weeks = recent_performance.get(player.player_id, [])

            # Create profile with performance analysis
            profile = self.performance_analyzer.analyze_player(
                season_stats=player,
                recent_weeks=recent_weeks,
                categories=categories
            )

            profiles[player.player_id] = profile

        return profiles

    def _project_team_stats_enhanced(
        self,
        roster: List[PlayerStats],
        schedule: Dict[int, int],
        profiles: Dict[int, PlayerPerformanceProfile],
        categories: List[str]
    ) -> Dict[str, float]:
        """
        Project team stats using enhanced performance-based projections.

        Uses weighted recent performance instead of simple season averages.
        """
        # IR Enhancement - Phase 1: Filter out IR players from projections
        # Filter out players in IR or IR+ slots
        active_roster = [p for p in roster if p.selected_position not in ['IR', 'IR+']]

        team_stats = {cat: 0.0 for cat in categories}

        # BUG FIX (Dec 20, 2025) - Bug #3 & #5:
        # Track goalie rate stats separately for proper weighted averaging
        goalie_weighted_gaa = 0.0
        goalie_weighted_svp = 0.0
        goalie_total_games = 0

        for player in active_roster:
            games = schedule.get(player.player_id, 0)

            if games == 0:
                continue

            profile = profiles.get(player.player_id)
            if not profile or not profile.weighted_per_game:
                # Fall back to simple projection if no profile
                player_proj = self.category_scorer.project_stats(
                    player, games, use_per_game=True
                )
            else:
                # Use weighted projections from performance profile
                player_proj = {}
                for category in categories:
                    per_game = profile.weighted_per_game.get(category, 0.0)

                    # For rate stats (SV%, GAA, +/-), use as-is
                    if category in RATE_STATS:
                        player_proj[category] = per_game
                    else:
                        # Multiply by games remaining for counting stats
                        player_proj[category] = per_game * games

            # Handle goalie rate stats separately (weighted by games)
            if player.position == "G":
                if "GAA" in player_proj:
                    goalie_weighted_gaa += player_proj["GAA"] * games
                if "SV%" in player_proj:
                    goalie_weighted_svp += player_proj["SV%"] * games
                goalie_total_games += games

            # Add to team totals (skip rate stats for goalies - handled separately)
            for category, value in player_proj.items():
                if category in team_stats:
                    if category in ["GAA", "SV%"] and player.position == "G":
                        continue
                    team_stats[category] += value

        # Calculate weighted averages for GAA and SV%
        if goalie_total_games > 0:
            if "GAA" in team_stats:
                team_stats["GAA"] = goalie_weighted_gaa / goalie_total_games
            if "SV%" in team_stats:
                team_stats["SV%"] = goalie_weighted_svp / goalie_total_games
        else:
            # Bug #3 Fix: Fallback to league averages when no goalie data
            logger.info("No goalie projections available, using league-average fallback")
            if "GAA" in team_stats:
                team_stats["GAA"] = LEAGUE_AVG_GAA
            if "SV%" in team_stats:
                team_stats["SV%"] = LEAGUE_AVG_SV_PCT

        return team_stats

    def _calculate_category_confidence(
        self,
        team_profiles: Dict[int, PlayerPerformanceProfile],
        opponent_profiles: Dict[int, PlayerPerformanceProfile],
        category: str,
        team_value: float = None,
        opp_value: float = None
    ) -> float:
        """
        Calculate confidence for a specific category prediction.

        Bug #2 Fix (Jan 2026): Now factors in the actual margin between teams
        to produce different confidence values per category.

        Higher confidence when:
        - Players are consistent
        - Large sample sizes (many recent games)
        - Large margin between teams (NEW: Bug #2 fix)
        - Players are not on extreme streaks
        """
        # Get average consistency for both teams
        team_consistencies = [
            p.consistency_score for p in team_profiles.values()
        ]
        opp_consistencies = [
            p.consistency_score for p in opponent_profiles.values()
        ]

        avg_team_consistency = np.mean(team_consistencies) if team_consistencies else 0.5
        avg_opp_consistency = np.mean(opp_consistencies) if opp_consistencies else 0.5

        # Average of both teams' consistency
        consistency_factor = (avg_team_consistency + avg_opp_consistency) / 2.0

        # Get average sample confidence (NEW: Step 1.2.5)
        # Lower confidence when recent sample size is small
        team_sample_conf = [
            p.sample_confidence for p in team_profiles.values()
        ]
        opp_sample_conf = [
            p.sample_confidence for p in opponent_profiles.values()
        ]

        avg_sample_confidence = np.mean(team_sample_conf + opp_sample_conf) if (team_sample_conf or opp_sample_conf) else 0.5

        # Check for extreme streaks (reduces confidence)
        team_hot_cold = sum(
            1 for p in team_profiles.values()
            if p.is_hot_streak or p.is_cold_streak
        )
        opp_hot_cold = sum(
            1 for p in opponent_profiles.values()
            if p.is_hot_streak or p.is_cold_streak
        )

        total_players = len(team_profiles) + len(opponent_profiles)
        if total_players > 0:
            streak_factor = 1.0 - (team_hot_cold + opp_hot_cold) / total_players * 0.2
        else:
            streak_factor = 1.0

        # Bug #2 Fix: Factor in the margin between projected values
        # This is what makes each category have different confidence
        margin_confidence = 0.50  # Default if no values provided
        if team_value is not None and opp_value is not None:
            margin_confidence = self._calculate_margin_confidence(
                team_value, opp_value, category
            )

        # Combine factors:
        # - Base consistency/sample/streak factors (same across categories)
        # - Margin factor (varies per category) - weighted more heavily
        base_confidence = consistency_factor * streak_factor * avg_sample_confidence

        # Weight: 40% base factors, 60% margin-based
        # This ensures categories with big margins show high confidence
        # while still accounting for player reliability
        confidence = (base_confidence * 0.4) + (margin_confidence * 0.6)

        return np.clip(confidence, 0.30, 0.95)  # Keep between 30% and 95%

    def get_player_insights(
        self, profile: PlayerPerformanceProfile
    ) -> Dict[str, any]:
        """
        Get actionable insights about a player's performance.

        Returns:
            Dictionary with player insights
        """
        insights = {
            "player_name": profile.player_name,
            "trend": "neutral",
            "trend_direction": profile.trend_direction,  # NEW: Step 2.1.2
            "consistency": "average",
            "confidence_level": profile.confidence_level,  # NEW: Step 1.2.5
            "recent_games": profile.recent_games_count,   # NEW: Step 1.2.5
            "recommendation": "",
        }

        # Determine trend with direction context (Step 2.1.2)
        if profile.is_hot_streak:
            insights["trend"] = "hot"
            # Enhance with trend direction
            if profile.trend_direction == "accelerating":
                insights["recommendation"] = "Heating up! Strong start candidate - performance improving week-over-week"
            elif profile.trend_direction == "decelerating":
                insights["recommendation"] = "Cooling off but still above average - monitor closely"
            else:
                insights["recommendation"] = "Strong start candidate - performing above season average"
        elif profile.is_cold_streak:
            insights["trend"] = "cold"
            # Enhance with trend direction
            if profile.trend_direction == "decelerating":
                insights["recommendation"] = "Avoid - declining performance week-over-week"
            elif profile.trend_direction == "accelerating":
                insights["recommendation"] = "Turning it around - consider if showing improvement"
            else:
                insights["recommendation"] = "Consider benching if better options available"
        else:
            insights["trend"] = "neutral"
            # Even neutral players can have directional trends
            if profile.trend_direction == "accelerating":
                insights["recommendation"] = "Watch closely - performance trending upward"
            elif profile.trend_direction == "decelerating":
                insights["recommendation"] = "Monitor - performance trending downward"

        # Add confidence qualifier to recommendation (NEW: Step 1.2.5)
        if profile.confidence_level == "low":
            insights["recommendation"] += f" (Low confidence - only {profile.recent_games_count} recent games)"
        elif profile.confidence_level == "high":
            insights["recommendation"] += f" (High confidence - {profile.recent_games_count} recent games)"

        # Determine consistency
        if profile.consistency_score > 0.7:
            insights["consistency"] = "high"
            insights["recommendation"] += " - Very reliable"
        elif profile.consistency_score < 0.4:
            insights["consistency"] = "low"
            insights["recommendation"] += " - Inconsistent, risky play"

        return insights
