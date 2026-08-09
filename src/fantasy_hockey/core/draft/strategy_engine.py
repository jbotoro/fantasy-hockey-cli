"""Draft recommendation strategy engine."""

from __future__ import annotations

from collections import defaultdict

from fantasy_hockey.core.context import LeagueContext
from fantasy_hockey.core.draft.board import DraftBoardService
from fantasy_hockey.core.draft.models import (
    DraftPick,
    DraftPlayerProjection,
    DraftRecommendation,
    DraftSession,
    DraftTeamState,
)
from fantasy_hockey.core.draft.scarcity import DraftScarcityAnalyzer


BENCH_POSITIONS = {"BN", "IR", "IR+"}


class DraftStrategyEngine:
    """Generate explainable pick recommendations from current draft state."""

    def __init__(self):
        self.board = DraftBoardService()
        self.scarcity = DraftScarcityAnalyzer()

    def recommend(
        self,
        session: DraftSession,
        projections: list[DraftPlayerProjection],
        top_n: int = 10,
    ) -> list[DraftRecommendation]:
        """Return ranked recommendations for the current draft state."""
        available = self.board.available_players(session, projections)
        team_state = self.build_team_state(session, projections, session.user_team_key)
        picks_until_next = self.picks_until_next_user_turn_after_current_pick(session)

        recommendations = [
            self._score_player(player, available, team_state, session, picks_until_next)
            for player in available
        ]
        recommendations.sort(key=lambda rec: rec.draft_score, reverse=True)

        for rank, recommendation in enumerate(recommendations, 1):
            recommendation.rank = rank

        return recommendations[:top_n]

    def build_team_state(
        self,
        session: DraftSession,
        projections: list[DraftPlayerProjection],
        team_key: str,
    ) -> DraftTeamState:
        """Build team state from current picks and known projections."""
        picks = tuple(pick for pick in session.picks if pick.team_key == team_key)
        projection_lookup = self._projection_lookup(projections)
        filled_slots = self._allocate_filled_slots(session.league_context, picks)
        open_slots = self._open_slots(session.league_context, filled_slots)
        position_exposure = defaultdict(int)
        category_totals = defaultdict(float)

        for pick in picks:
            for position in pick.positions:
                position_exposure[position] += 1
            projection = self._projection_for_pick(pick, projection_lookup)
            if projection:
                for category, value in projection.category_projections.items():
                    category_totals[category] += value

        return DraftTeamState(
            team_key=team_key,
            team_name=team_key,
            picks=picks,
            filled_slots=dict(filled_slots),
            open_slots=open_slots,
            category_totals=dict(category_totals),
            category_z={},
            position_exposure=dict(position_exposure),
            goalie_exposure=position_exposure.get("G", 0),
        )

    def picks_until_next_user_turn_after_current_pick(self, session: DraftSession) -> int:
        """Count picks between the current pick and the user's following turn."""
        if not session.draft_order or session.user_team_key not in session.draft_order:
            return max(session.num_teams - 1, 1)

        count = 0
        pick_number = session.current_pick + 1
        limit = session.current_pick + (session.num_teams * 2) + 1
        while pick_number <= limit:
            team_index = self.board._snake_index(pick_number, session.num_teams)
            team_key = session.draft_order[team_index]
            if team_key == session.user_team_key:
                return count
            count += 1
            pick_number += 1
        return count

    def _score_player(
        self,
        player: DraftPlayerProjection,
        available: list[DraftPlayerProjection],
        team_state: DraftTeamState,
        session: DraftSession,
        picks_until_next: int,
    ) -> DraftRecommendation:
        why = []
        warnings = []

        roster_fit_bonus, fit_reason = self._roster_fit_bonus(player, team_state)
        if fit_reason:
            why.append(fit_reason)

        overbuild_penalty, overbuild_warning = self._overbuild_penalty(player, team_state)
        if overbuild_warning:
            warnings.append(overbuild_warning)

        scarcity_bonus, scarcity_reason = self.scarcity.position_scarcity_bonus(
            player, available, picks_until_next
        )
        if scarcity_reason:
            why.append(scarcity_reason)

        tier_bonus, tier_reason = self.scarcity.tier_dropoff_bonus(
            player, available, picks_until_next
        )
        if tier_reason:
            why.append(tier_reason)

        category_bonus, category_reason = self._category_fit_bonus(player, team_state, session)
        if category_reason:
            why.append(category_reason)

        adp_bonus, adp_reason = self._adp_value_bonus(player, session.current_pick)
        if adp_reason:
            why.append(adp_reason)

        risk_penalty = 0.35 * len(player.risk_flags)
        if risk_penalty:
            warnings.append(f"risk flags: {', '.join(player.risk_flags)}")

        draft_score = (
            player.replacement_value
            + roster_fit_bonus
            + scarcity_bonus
            + tier_bonus
            + category_bonus
            + adp_bonus
            - overbuild_penalty
            - risk_penalty
        )

        if not why:
            why.append("best remaining league-adjusted value")

        return DraftRecommendation(
            player_key=player.player_key,
            player_name=player.player_name,
            draft_score=draft_score,
            positions=player.eligible_positions,
            nhl_team=player.nhl_team,
            base_value=player.base_value,
            replacement_value=player.replacement_value,
            scarcity_bonus=scarcity_bonus,
            tier_dropoff_bonus=tier_bonus,
            roster_fit_bonus=roster_fit_bonus,
            category_fit_bonus=category_bonus,
            adp_value_bonus=adp_bonus,
            risk_penalty=risk_penalty,
            overbuild_penalty=overbuild_penalty,
            why=tuple(why),
            warnings=tuple(warnings),
        )

    def _roster_fit_bonus(
        self,
        player: DraftPlayerProjection,
        team_state: DraftTeamState,
    ) -> tuple[float, str | None]:
        if not team_state.open_slots:
            return 0.0, None

        best_open_position = None
        best_open_count = 0
        for position in player.eligible_positions:
            open_count = team_state.open_slots.get(position, 0)
            if open_count > best_open_count:
                best_open_position = position
                best_open_count = open_count

        if best_open_position:
            bonus = min(0.55, 0.25 + (0.10 * best_open_count))
            return bonus, f"fills open {best_open_position} need"

        if team_state.open_slots.get("UTIL", 0) and not self._is_goalie(player):
            return 0.15, "fits remaining utility slot"

        return 0.0, None

    def _overbuild_penalty(
        self,
        player: DraftPlayerProjection,
        team_state: DraftTeamState,
    ) -> tuple[float, str | None]:
        if not team_state.filled_slots:
            return 0.0, None

        if any(team_state.open_slots.get(pos, 0) > 0 for pos in player.eligible_positions):
            return 0.0, None

        if team_state.open_slots.get("UTIL", 0) and not self._is_goalie(player):
            return 0.0, None

        positions = "/".join(player.eligible_positions) or "position"
        return 0.80, f"would overfill {positions} compared with current roster slots"

    def _category_fit_bonus(
        self,
        player: DraftPlayerProjection,
        team_state: DraftTeamState,
        session: DraftSession,
    ) -> tuple[float, str | None]:
        if not team_state.picks:
            return 0.0, None

        categories = session.league_context.stat_categories
        if not categories:
            return 0.0, None

        weakest = sorted(
            categories,
            key=lambda category: team_state.category_totals.get(category, 0.0),
        )[: max(1, len(categories) // 3)]
        positive_scores = [
            max(player.category_z_scores.get(category, 0.0), 0.0)
            for category in weakest
        ]
        if not positive_scores:
            return 0.0, None

        bonus = min(0.45, sum(positive_scores) / len(positive_scores) * 0.20)
        if bonus <= 0:
            return 0.0, None
        return bonus, f"helps weaker category target(s): {', '.join(weakest)}"

    def _adp_value_bonus(
        self,
        player: DraftPlayerProjection,
        current_pick: int,
    ) -> tuple[float, str | None]:
        if player.adp is None:
            return 0.0, None
        delta = current_pick - player.adp
        if delta < 6:
            return 0.0, None
        bonus = min(0.40, delta / 80)
        return bonus, f"falling past market ADP by {delta:.0f} picks"

    def _allocate_filled_slots(
        self,
        context: LeagueContext,
        picks: tuple[DraftPick, ...],
    ) -> dict[str, int]:
        slot_limits = self._active_slot_limits(context)
        filled = {position: 0 for position in slot_limits}

        for pick in picks:
            assigned = False
            for position in pick.positions:
                if filled.get(position, 0) < slot_limits.get(position, 0):
                    filled[position] = filled.get(position, 0) + 1
                    assigned = True
                    break
            if not assigned and "UTIL" in slot_limits and "G" not in pick.positions:
                if filled.get("UTIL", 0) < slot_limits["UTIL"]:
                    filled["UTIL"] = filled.get("UTIL", 0) + 1

        return filled

    def _open_slots(self, context: LeagueContext, filled_slots: dict[str, int]) -> dict[str, int]:
        slot_limits = self._active_slot_limits(context)
        return {
            position: max(0, limit - filled_slots.get(position, 0))
            for position, limit in slot_limits.items()
        }

    def _active_slot_limits(self, context: LeagueContext) -> dict[str, int]:
        limits = defaultdict(int)
        for slot in context.active_roster_slots:
            if slot.position not in BENCH_POSITIONS:
                limits[slot.position] += slot.count
        return dict(limits)

    def _projection_lookup(
        self,
        projections: list[DraftPlayerProjection],
    ) -> dict[str, DraftPlayerProjection]:
        lookup = {}
        for projection in projections:
            if projection.player_key:
                lookup[f"key:{projection.player_key}"] = projection
            lookup[f"name:{projection.player_name.lower()}"] = projection
        return lookup

    def _projection_for_pick(
        self,
        pick: DraftPick,
        lookup: dict[str, DraftPlayerProjection],
    ) -> DraftPlayerProjection | None:
        if pick.player_key and f"key:{pick.player_key}" in lookup:
            return lookup[f"key:{pick.player_key}"]
        return lookup.get(f"name:{pick.player_name.lower()}")

    def _is_goalie(self, player: DraftPlayerProjection) -> bool:
        return "G" in player.eligible_positions

