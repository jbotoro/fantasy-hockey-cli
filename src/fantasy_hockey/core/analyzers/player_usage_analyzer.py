"""Player usage analyzer - detect PP1, top-line, usage patterns."""

from dataclasses import dataclass
from typing import Dict, List, Optional

from fantasy_hockey.core.models import PlayerStats
from fantasy_hockey.utils.logger import get_logger

logger = get_logger(__name__)


@dataclass
class PlayerUsageProfile:
    """Usage profile for a player."""

    player_id: int
    player_name: str
    position: str

    # Powerplay usage
    is_pp1: bool  # Likely on PP1
    pp_rate: float  # % of points that are powerplay
    pp_specialist: bool  # Heavy PP usage

    # Even strength usage
    es_production: float  # Even strength points per game
    is_top_line: bool  # Likely on top line

    # Overall usage indicators
    usage_tier: str  # "Elite", "Top Line", "Secondary", "Limited"
    deployment_notes: str  # Usage description


class PlayerUsageAnalyzer:
    """
    Analyze player usage patterns from stats.

    Detects:
    - PP1 candidates (high PPP rate)
    - Top-line players (high ES production)
    - Usage tiers (elite, top-line, secondary, limited)
    """

    # Thresholds for PP1 detection
    PP1_PPP_RATE_THRESHOLD = 0.30  # 30%+ of points are PP
    PP1_PPP_PER_GAME_THRESHOLD = 0.15  # 0.15+ PPP per game

    # Thresholds for top-line detection
    TOP_LINE_ES_THRESHOLD = 0.50  # 0.5+ ES points per game

    def __init__(self):
        """Initialize player usage analyzer."""
        self.logger = get_logger(__name__)

    def analyze_usage(self, player: PlayerStats) -> PlayerUsageProfile:
        """
        Analyze player's usage based on stats.

        Args:
            player: Player stats

        Returns:
            PlayerUsageProfile
        """
        # Powerplay analysis
        is_pp1, pp_rate, pp_specialist = self._analyze_pp_usage(player)

        # Even strength analysis
        es_production, is_top_line = self._analyze_es_usage(player)

        # Determine usage tier
        usage_tier = self._determine_usage_tier(
            player, is_pp1, is_top_line, pp_specialist
        )

        # Generate deployment notes
        notes = self._generate_deployment_notes(
            is_pp1, is_top_line, pp_specialist, usage_tier
        )

        return PlayerUsageProfile(
            player_id=player.player_id,
            player_name=player.player_name,
            position=player.position,
            is_pp1=is_pp1,
            pp_rate=pp_rate,
            pp_specialist=pp_specialist,
            es_production=es_production,
            is_top_line=is_top_line,
            usage_tier=usage_tier,
            deployment_notes=notes
        )

    def _analyze_pp_usage(
        self, player: PlayerStats
    ) -> tuple[bool, float, bool]:
        """
        Analyze powerplay usage.

        Returns:
            Tuple of (is_pp1, pp_rate, pp_specialist)
        """
        if player.games_played == 0 or player.points == 0:
            return False, 0.0, False

        # Calculate PP points
        pp_points = (player.ppg or 0) + (player.ppa or 0)

        # PP rate (% of points that are PP)
        pp_rate = pp_points / player.points if player.points > 0 else 0.0

        # PP per game
        pp_per_game = pp_points / player.games_played

        # Likely on PP1 if high PP rate or high PP production
        is_pp1 = (
            pp_rate >= self.PP1_PPP_RATE_THRESHOLD or
            pp_per_game >= self.PP1_PPP_PER_GAME_THRESHOLD
        )

        # PP specialist if majority of production is PP
        pp_specialist = pp_rate >= 0.50

        return is_pp1, pp_rate, pp_specialist

    def _analyze_es_usage(
        self, player: PlayerStats
    ) -> tuple[float, bool]:
        """
        Analyze even strength usage.

        Returns:
            Tuple of (es_production, is_top_line)
        """
        if player.games_played == 0:
            return 0.0, False

        # Calculate ES points (total - PP)
        pp_points = (player.ppg or 0) + (player.ppa or 0)
        es_points = player.points - pp_points

        # ES production per game
        es_production = es_points / player.games_played

        # Likely on top line if high ES production
        is_top_line = es_production >= self.TOP_LINE_ES_THRESHOLD

        return es_production, is_top_line

    def _determine_usage_tier(
        self,
        player: PlayerStats,
        is_pp1: bool,
        is_top_line: bool,
        pp_specialist: bool
    ) -> str:
        """Determine overall usage tier."""
        if player.games_played == 0:
            return "Unknown"

        ppg = player.points / player.games_played

        # Elite tier (top line + PP1, high production)
        if is_top_line and is_pp1 and ppg >= 0.80:
            return "Elite"

        # Top line tier (either top line or PP1, good production)
        if (is_top_line or is_pp1) and ppg >= 0.50:
            return "Top Line"

        # Secondary tier (some production, limited deployment)
        if ppg >= 0.30:
            return "Secondary"

        # Limited usage
        return "Limited"

    def _generate_deployment_notes(
        self,
        is_pp1: bool,
        is_top_line: bool,
        pp_specialist: bool,
        tier: str
    ) -> str:
        """Generate deployment notes."""
        notes = []

        if is_pp1:
            notes.append("PP1")
        if is_top_line:
            notes.append("Top line")
        if pp_specialist:
            notes.append("PP specialist")

        if not notes:
            notes.append(tier)

        return ", ".join(notes)

    def find_pp1_candidates(
        self, players: List[PlayerStats], min_games: int = 10
    ) -> List[PlayerUsageProfile]:
        """
        Find likely PP1 players.

        Args:
            players: List of players
            min_games: Minimum games played

        Returns:
            List of PP1 candidates
        """
        candidates = []

        for player in players:
            if player.games_played < min_games:
                continue

            profile = self.analyze_usage(player)

            if profile.is_pp1:
                candidates.append(profile)

        # Sort by PP rate
        candidates.sort(key=lambda x: x.pp_rate, reverse=True)

        return candidates

    def find_top_line_players(
        self, players: List[PlayerStats], min_games: int = 10
    ) -> List[PlayerUsageProfile]:
        """
        Find likely top-line players.

        Args:
            players: List of players
            min_games: Minimum games played

        Returns:
            List of top-line candidates
        """
        candidates = []

        for player in players:
            if player.games_played < min_games:
                continue

            profile = self.analyze_usage(player)

            if profile.is_top_line:
                candidates.append(profile)

        # Sort by ES production
        candidates.sort(key=lambda x: x.es_production, reverse=True)

        return candidates

    def get_usage_summary(
        self, players: List[PlayerStats]
    ) -> Dict[str, int]:
        """
        Get usage summary for a group of players.

        Returns:
            Dictionary with usage tier counts
        """
        summary = {
            "Elite": 0,
            "Top Line": 0,
            "Secondary": 0,
            "Limited": 0,
            "PP1": 0,
            "Top Line ES": 0,
        }

        for player in players:
            if player.games_played == 0:
                continue

            profile = self.analyze_usage(player)

            summary[profile.usage_tier] += 1

            if profile.is_pp1:
                summary["PP1"] += 1
            if profile.is_top_line:
                summary["Top Line ES"] += 1

        return summary
