"""Last-day-of-matchup analyzer: optimal lineup decisions when only today matters."""

from typing import Dict, List, Optional, Set

from fantasy_hockey.core.analyzers.last_day_models import (
    CategoryClassification,
    CategoryStatus,
    GamedayAnalysis,
    GoalieGamedayRec,
    OpponentIntel,
    PlayerContribution,
    StreamingStrategy,
    StreamingTarget,
)
from fantasy_hockey.core.models import PlayerStats
from fantasy_hockey.utils.logger import get_logger

logger = get_logger(__name__)

# Single-field stat mapping: category abbreviation -> PlayerStats field name
_FIELD_MAP: Dict[str, str] = {
    "G": "goals",
    "A": "assists",
    "PTS": "points",
    "+/-": "plus_minus",
    "PIM": "pim",
    "PPG": "ppg",
    "PPA": "ppa",
    "SOG": "shots",
    "FW": "faceoff_wins",
    "HIT": "hits",
    "BLK": "blocks",
    "W": "wins",
    "SV": "saves",
    "SHO": "shutouts",
}

# Composite categories (sum of multiple fields)
_COMPOSITE_MAP: Dict[str, tuple] = {
    "PPP": ("ppg", "ppa"),
    "SHP": ("shg", "sha"),
}

# Rate stats that cannot be summed directly
_RATE_STATS: Set[str] = {"SV%", "GAA"}

# Goalie counting stats (benefit from starting a goalie)
_GOALIE_COUNTING: Set[str] = {"W", "SV", "SHO"}

# Goalie rate stats (risky — starting can hurt your lead)
_GOALIE_RATE: Set[str] = {"SV%", "GAA"}

# Variance factor: a player can produce up to ~1.5x their average in one game
_VARIANCE_FACTOR = 1.5

# Rate stat thresholds: gap above which a rate stat is considered unflippable
_SV_PCT_CONCEDE_GAP = 0.020
_GAA_CONCEDE_GAP = 0.50


def _get_stat_value(player: PlayerStats, category: str) -> float:
    """Get the raw stat value for a category from a PlayerStats object."""
    if category in _FIELD_MAP:
        return getattr(player, _FIELD_MAP[category], 0) or 0
    if category in _COMPOSITE_MAP:
        return sum(getattr(player, f, 0) or 0 for f in _COMPOSITE_MAP[category])
    return 0.0


def _get_per_game_rate(player: PlayerStats, category: str) -> float:
    """Get per-game production rate for a counting category."""
    if player.games_played == 0:
        return 0.0
    if category in _RATE_STATS:
        val = getattr(player, _FIELD_MAP.get(category, ""), None)
        return val if val is not None else 0.0
    return _get_stat_value(player, category) / player.games_played


def sum_weekly_stats(
    roster: List[PlayerStats], categories: List[str],
) -> Dict[str, float]:
    """Sum weekly PlayerStats into team category totals.

    Counting stats are summed directly.  Rate stats (SV%, GAA) are
    computed from underlying counting stats.
    """
    totals: Dict[str, float] = {}

    for cat in categories:
        if cat in _RATE_STATS:
            continue  # handled below
        totals[cat] = sum(_get_stat_value(p, cat) for p in roster)

    # SV% = total_saves / total_shots_against
    if "SV%" in categories:
        total_sv = sum((p.saves or 0) for p in roster)
        total_ga = sum((p.goals_against or 0) for p in roster)
        total_sa = total_sv + total_ga
        totals["SV%"] = total_sv / total_sa if total_sa > 0 else 0.0

    # GAA = total_goals_against / goalie_games
    if "GAA" in categories:
        total_ga = sum((p.goals_against or 0) for p in roster)
        goalie_gp = sum(
            (p.wins or 0) + (p.losses or 0)
            for p in roster if "G" in p.position
        )
        totals["GAA"] = total_ga / max(goalie_gp, 1)

    return totals


class LastDayAnalyzer:
    """Analyze the final day of a matchup for optimal lineup decisions."""

    def analyze(
        self,
        your_roster_season: List[PlayerStats],
        opponent_roster_season: List[PlayerStats],
        your_weekly: List[PlayerStats],
        opponent_weekly: List[PlayerStats],
        categories: List[str],
        teams_today: Set[str],
        teams_yesterday: Set[str],
        opponent_transactions: List[Dict],
        free_agents_today: List[PlayerStats],
        adds_remaining: int,
        is_last_day: bool = True,
    ) -> GamedayAnalysis:
        """Run the full gameday analysis."""
        # 1. Compute actual standings from weekly stats
        your_totals = sum_weekly_stats(your_weekly, categories)
        opp_totals = sum_weekly_stats(opponent_weekly, categories)

        # 2. Identify who plays today (use season stats for per-game rates)
        your_today = [p for p in your_roster_season
                      if p.team in teams_today
                      and p.selected_position not in ("IR", "IR+")]
        opp_today = [p for p in opponent_roster_season
                     if p.team in teams_today
                     and p.selected_position not in ("IR", "IR+")]
        your_not_playing = [p for p in your_roster_season
                           if p.team not in teams_today
                           or p.selected_position in ("IR", "IR+")]

        # 3. Compute per-game potential for today's players
        your_today_pot = self._sum_potential(your_today, categories)
        opp_today_pot = self._sum_potential(opp_today, categories)

        # 4. Classify every category
        classifications = self._classify_categories(
            your_totals, opp_totals, your_today_pot, opp_today_pot, categories
        )

        # Compute current score
        wins = sum(1 for c in classifications.values()
                   if c.margin > 0)
        losses = sum(1 for c in classifications.values()
                     if c.margin < 0)
        ties = len(categories) - wins - losses
        majority = len(categories) // 2 + 1
        wins_needed = max(0, majority - wins)

        locked_w = sum(1 for c in classifications.values()
                       if c.status == CategoryStatus.LOCKED_WIN)
        locked_l = sum(1 for c in classifications.values()
                       if c.status == CategoryStatus.CONCEDE)
        in_play = sum(1 for c in classifications.values()
                      if c.status in (CategoryStatus.PROTECT, CategoryStatus.FLIP_TARGET))

        # 5. Player contributions
        actionable_cats = {
            cat for cat, cls in classifications.items()
            if cls.status in (CategoryStatus.PROTECT, CategoryStatus.FLIP_TARGET)
        }
        your_contributions = self._build_contributions(
            your_today, categories, actionable_cats
        )
        opp_contributions = self._build_contributions(
            opp_today, categories, actionable_cats
        )

        # 6. Goalie recommendations
        goalie_recs = self._goalie_recommendations(
            your_roster_season, teams_today, teams_yesterday, classifications
        )

        # 7. Opponent intel
        opp_intel = self._build_opponent_intel(
            opp_contributions, opponent_transactions, teams_today
        )

        # 8. Streaming targets (basic list)
        streaming = self._rank_streaming_targets(
            free_agents_today, categories, actionable_cats
        )

        # 9. Streaming strategy (strategic: win-path-aware FA recommendations)
        strategy = self._build_streaming_strategy(
            classifications, free_agents_today, categories,
            wins_needed, wins, adds_remaining,
        )

        return GamedayAnalysis(
            classifications=classifications,
            locked_wins=locked_w,
            locked_losses=locked_l,
            in_play=in_play,
            your_players_today=your_contributions,
            your_players_not_playing=your_not_playing,
            goalie_recommendations=goalie_recs,
            opponent_intel=opp_intel,
            streaming_targets=streaming,
            adds_remaining=adds_remaining,
            is_last_day=is_last_day,
            current_score=f"{wins}-{losses}" + (f"-{ties}" if ties else ""),
            wins_needed=wins_needed,
            streaming_strategy=strategy,
        )

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    def _sum_potential(
        self, players: List[PlayerStats], categories: List[str],
    ) -> Dict[str, float]:
        """Sum expected one-game production across players for each category."""
        pot: Dict[str, float] = {cat: 0.0 for cat in categories}
        for player in players:
            for cat in categories:
                if cat in _RATE_STATS:
                    continue
                pot[cat] += _get_per_game_rate(player, cat)
        return pot

    def _classify_categories(
        self,
        your_totals: Dict[str, float],
        opp_totals: Dict[str, float],
        your_pot: Dict[str, float],
        opp_pot: Dict[str, float],
        categories: List[str],
    ) -> Dict[str, CategoryClassification]:
        """Classify each category as LOCKED / PROTECT / FLIP / CONCEDE."""
        result: Dict[str, CategoryClassification] = {}

        for cat in categories:
            y = your_totals.get(cat, 0.0)
            o = opp_totals.get(cat, 0.0)
            margin = y - o

            yp = your_pot.get(cat, 0.0)
            op = opp_pot.get(cat, 0.0)

            status, action = self._classify_one(cat, margin, yp, op)

            result[cat] = CategoryClassification(
                category=cat,
                status=status,
                your_value=y,
                opponent_value=o,
                margin=margin,
                your_today_potential=yp,
                opponent_today_potential=op,
                action=action,
            )
        return result

    def _classify_one(
        self, cat: str, margin: float, your_pot: float, opp_pot: float,
    ) -> tuple[CategoryStatus, str]:
        """Classify a single category."""
        # Rate stats use gap-based heuristics
        if cat == "SV%":
            return self._classify_sv_pct(margin)
        if cat == "GAA":
            return self._classify_gaa(margin)

        if margin > 0:
            # Winning — can opponent flip it?
            opp_swing = opp_pot * _VARIANCE_FACTOR
            if opp_swing < margin:
                return CategoryStatus.LOCKED_WIN, "Safe — hold lead"
            return CategoryStatus.PROTECT, "Close lead — start everyone"
        elif margin < 0:
            # Losing — can we flip it?
            our_swing = your_pot * _VARIANCE_FACTOR
            if our_swing >= abs(margin):
                return CategoryStatus.FLIP_TARGET, "Closable — start contributors"
            return CategoryStatus.CONCEDE, "Gap too large for today"
        else:
            # Tied
            if your_pot > 0:
                return CategoryStatus.PROTECT, "Tied — any production wins it"
            return CategoryStatus.PROTECT, "Tied — no players today"

    @staticmethod
    def _classify_sv_pct(margin: float) -> tuple[CategoryStatus, str]:
        if margin > _SV_PCT_CONCEDE_GAP:
            return CategoryStatus.LOCKED_WIN, "SV% lead is safe"
        if margin > 0:
            return CategoryStatus.PROTECT, "SV% lead is thin — be careful"
        if abs(margin) > _SV_PCT_CONCEDE_GAP:
            return CategoryStatus.CONCEDE, "SV% gap too wide to close"
        return CategoryStatus.FLIP_TARGET, "SV% is closable with a strong start"

    @staticmethod
    def _classify_gaa(margin: float) -> tuple[CategoryStatus, str]:
        # GAA is inverted: lower is better, so negative margin = winning
        if margin < -_GAA_CONCEDE_GAP:
            return CategoryStatus.LOCKED_WIN, "GAA lead is safe"
        if margin < 0:
            return CategoryStatus.PROTECT, "GAA lead is thin"
        if margin > _GAA_CONCEDE_GAP:
            return CategoryStatus.CONCEDE, "GAA gap too wide"
        return CategoryStatus.FLIP_TARGET, "GAA is closable"

    def _build_contributions(
        self,
        players: List[PlayerStats],
        categories: List[str],
        actionable_cats: Set[str],
    ) -> List[PlayerContribution]:
        """Build PlayerContribution objects sorted by gameday leverage."""
        contributions = []
        for player in players:
            rates: Dict[str, float] = {}
            leverage = 0.0
            helps: List[str] = []
            for cat in categories:
                if cat in _RATE_STATS:
                    continue
                rate = _get_per_game_rate(player, cat)
                rates[cat] = rate
                if cat in actionable_cats and rate > 0:
                    leverage += rate
                    helps.append(cat)

            contributions.append(PlayerContribution(
                player=player,
                per_game_rates=rates,
                gameday_leverage=leverage,
                is_goalie=("G" in player.position),
                helps_categories=helps,
            ))

        contributions.sort(key=lambda c: c.gameday_leverage, reverse=True)
        return contributions

    def _goalie_recommendations(
        self,
        roster: List[PlayerStats],
        teams_today: Set[str],
        teams_yesterday: Set[str],
        classifications: Dict[str, CategoryClassification],
    ) -> List[GoalieGamedayRec]:
        """Generate start/sit recommendations for each goalie."""
        goalies = [p for p in roster if "G" in p.position
                   and p.selected_position not in ("IR", "IR+")]
        recs = []

        for goalie in goalies:
            plays = goalie.team in teams_today
            is_b2b = goalie.team in teams_today and goalie.team in teams_yesterday

            cats_helped: List[str] = []
            cats_risked: List[str] = []

            for cat, cls in classifications.items():
                if cat in _GOALIE_COUNTING and cls.status in (
                    CategoryStatus.FLIP_TARGET, CategoryStatus.PROTECT,
                ):
                    cats_helped.append(cat)
                elif cat in _GOALIE_RATE and cls.status == CategoryStatus.PROTECT:
                    cats_risked.append(cat)

            # Determine recommendation
            if not plays:
                rec = "SIT"
                reasoning = ["Team does not play today"]
            elif is_b2b:
                rec = "LIKELY_BACKUP"
                reasoning = [
                    "Team has back-to-back (played yesterday + today)",
                    "Most teams rest the starter on the 2nd night",
                    "Check DailyFaceoff for confirmed starter",
                ]
                if cats_helped:
                    reasoning.append(
                        f"IF starting: helps {', '.join(cats_helped)}"
                    )
            elif cats_helped and not cats_risked:
                rec = "START"
                reasoning = [f"Helps: {', '.join(cats_helped)}"]
                if any(classifications[c].status == CategoryStatus.CONCEDE
                       for c in _GOALIE_RATE if c in classifications):
                    reasoning.append("Rate stats already conceded — no downside")
            elif cats_risked and not cats_helped:
                rec = "SIT"
                reasoning = [
                    f"Risks losing: {', '.join(cats_risked)}",
                    "No upside in goalie counting stats today",
                ]
            elif cats_helped and cats_risked:
                rec = "START" if len(cats_helped) >= len(cats_risked) else "RISKY"
                reasoning = [
                    f"Upside: {', '.join(cats_helped)}",
                    f"Risk: {', '.join(cats_risked)}",
                ]
            else:
                rec = "START" if plays else "SIT"
                reasoning = ["No specific category upside or risk"]

            recs.append(GoalieGamedayRec(
                player=goalie,
                plays_today=plays,
                is_b2b=is_b2b,
                recommendation=rec,
                reasoning=reasoning,
                categories_helped=cats_helped,
                categories_risked=cats_risked,
            ))

        return recs

    def _build_opponent_intel(
        self,
        opp_contributions: List[PlayerContribution],
        transactions: List[Dict],
        teams_today: Set[str],
    ) -> OpponentIntel:
        """Build opponent intelligence report."""
        adds = [t for t in transactions if t.get("type") == "add"]
        drops = [t for t in transactions if t.get("type") == "drop"]

        # Flag recently added players who play today = opponent is streaming
        streaming_today = [
            t["player_name"] for t in adds
            if t.get("player_team") in teams_today and t.get("days_ago", 99) <= 3
        ]

        return OpponentIntel(
            recent_adds=adds[:5],
            recent_drops=drops[:5],
            players_today=opp_contributions,
            streaming_adds_today=streaming_today,
        )

    def _rank_streaming_targets(
        self,
        free_agents: List[PlayerStats],
        categories: List[str],
        actionable_cats: Set[str],
    ) -> List[StreamingTarget]:
        """Rank free agents by contribution to actionable categories."""
        targets = []
        for fa in free_agents:
            if fa.games_played < 5:
                continue
            rates: Dict[str, float] = {}
            leverage = 0.0
            helps: List[str] = []
            for cat in categories:
                if cat in _RATE_STATS:
                    continue
                rate = _get_per_game_rate(fa, cat)
                rates[cat] = rate
                if cat in actionable_cats and rate > 0:
                    leverage += rate
                    helps.append(cat)

            if leverage > 0:
                targets.append(StreamingTarget(
                    player=fa,
                    per_game_rates=rates,
                    helps_categories=helps,
                    leverage_score=leverage,
                ))

        targets.sort(key=lambda t: t.leverage_score, reverse=True)
        return targets[:8]

    def _build_streaming_strategy(
        self,
        classifications: Dict[str, CategoryClassification],
        free_agents: List[PlayerStats],
        categories: List[str],
        wins_needed: int,
        current_wins: int,
        adds_remaining: int,
    ) -> Optional[StreamingStrategy]:
        """Build a strategic streaming plan: which categories to target and which FAs to add.

        Analyzes the win path (which categories to flip/win to secure the matchup),
        then ranks FAs by their contribution to that path.
        """
        if wins_needed <= 0 or adds_remaining <= 0 or not free_agents:
            return None

        majority = len(categories) // 2 + 1

        # Identify "gettable" categories — in-play categories we can win today
        # Priority: tied (easiest) > FLIP small gap > FLIP large gap > PROTECT lead
        gettable: List[tuple] = []  # (cat, urgency_label, priority_score, gap)
        for cat, cls in classifications.items():
            if cls.status == CategoryStatus.FLIP_TARGET:
                gap = abs(cls.margin)
                # Priority inversely proportional to gap
                priority = 10.0 / max(gap, 0.1)
                gettable.append((cat, "FLIP", priority, gap))
            elif cls.status == CategoryStatus.PROTECT and cls.margin == 0:
                gettable.append((cat, "WIN_TIE", 15.0, 0.0))
            elif cls.status == CategoryStatus.PROTECT and cls.margin > 0:
                gettable.append((cat, "HOLD", 2.0, 0.0))

        # Stretch targets: CONCEDEs with small gaps (counting stats only)
        # A streaming add could potentially push these into FLIP territory
        _STRETCH_THRESHOLD = 5.0
        stretch: List[str] = []
        for cat, cls in classifications.items():
            if (cls.status == CategoryStatus.CONCEDE
                    and cat not in _RATE_STATS
                    and 0 < abs(cls.margin) <= _STRETCH_THRESHOLD):
                stretch.append(cat)

        # Sort by priority (highest first)
        gettable.sort(key=lambda g: -g[2])

        # The win path: the N highest-priority gettable categories
        target_cats = [g[0] for g in gettable]
        is_feasible = len(gettable) >= wins_needed

        # Determine difficulty — only count NEW wins (FLIP, WIN_TIE), not HOLD
        # HOLD categories are already counted in current_wins
        new_wins_available = len([g for g in gettable if g[1] in ("FLIP", "WIN_TIE")])
        if not is_feasible or new_wins_available < wins_needed:
            difficulty = "LONGSHOT"
        elif wins_needed <= len([g for g in gettable if g[1] == "WIN_TIE"]):
            difficulty = "POSSIBLE"
        elif wins_needed <= new_wins_available and all(
            g[3] <= 3 for g in gettable if g[1] == "FLIP"
        ):
            difficulty = "POSSIBLE"
        else:
            difficulty = "TOUGH"

        # Build path description
        flip_cats = [g[0] for g in gettable if g[1] == "FLIP"]
        tie_cats = [g[0] for g in gettable if g[1] == "WIN_TIE"]
        hold_cats = [g[0] for g in gettable if g[1] == "HOLD"]

        parts: List[str] = []
        if flip_cats:
            flip_details = []
            for cat in flip_cats:
                cls = classifications[cat]
                flip_details.append(f"{cat} ({cls.margin:+.0f})"
                                    if cat not in _RATE_STATS
                                    else f"{cat} ({cls.margin:+.3f})")
            parts.append(f"Flip {', '.join(flip_details)}")
        if tie_cats:
            parts.append(f"Win ties: {', '.join(tie_cats)}")
        if hold_cats:
            parts.append(f"Hold: {', '.join(hold_cats)}")

        path_desc = " + ".join(parts) if parts else "No path available"

        # Rank FAs by contribution to win-path categories with strategic weighting
        category_weights: Dict[str, float] = {}
        for cat, urgency, priority, gap in gettable:
            category_weights[cat] = priority
        # Give stretch targets a small weight so FAs that help there get a bump
        for cat in stretch:
            category_weights[cat] = 1.0

        recommended = self._rank_streaming_for_strategy(
            free_agents, categories, category_weights,
        )

        return StreamingStrategy(
            is_feasible=is_feasible,
            wins_needed=wins_needed,
            current_wins=current_wins,
            majority=majority,
            path_description=path_desc,
            target_categories=target_cats,
            stretch_targets=stretch,
            recommended_adds=recommended[:max(adds_remaining, 5)],
            adds_remaining=adds_remaining,
            difficulty=difficulty,
        )

    def _rank_streaming_for_strategy(
        self,
        free_agents: List[PlayerStats],
        categories: List[str],
        category_weights: Dict[str, float],
    ) -> List[StreamingTarget]:
        """Rank FAs by weighted contribution to win-path categories."""
        targets: List[StreamingTarget] = []
        for fa in free_agents:
            if fa.games_played < 5:
                continue

            rates: Dict[str, float] = {}
            leverage = 0.0
            helps: List[str] = []

            for cat in categories:
                if cat in _RATE_STATS:
                    continue
                rate = _get_per_game_rate(fa, cat)
                rates[cat] = rate
                weight = category_weights.get(cat, 0.0)
                if weight > 0 and rate > 0:
                    leverage += rate * weight
                    helps.append(cat)

            if leverage > 0:
                # Sort helps by category weight (most important first)
                helps.sort(key=lambda c: -category_weights.get(c, 0))
                targets.append(StreamingTarget(
                    player=fa,
                    per_game_rates=rates,
                    helps_categories=helps,
                    leverage_score=leverage,
                ))

        targets.sort(key=lambda t: t.leverage_score, reverse=True)
        return targets
