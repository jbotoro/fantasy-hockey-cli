"""League-specific baseline value calculation for draft projections."""

from __future__ import annotations

from dataclasses import replace
from statistics import mean, pstdev

from fantasy_hockey.config.constants import INVERTED_STATS
from fantasy_hockey.core.context import LeagueContext
from fantasy_hockey.core.draft.models import DraftPlayerProjection


class DraftValueEngine:
    """Convert category projections into league-specific baseline values."""

    def value_players(
        self,
        projections: list[DraftPlayerProjection],
        context: LeagueContext,
    ) -> list[DraftPlayerProjection]:
        """Return projections with category z-scores and base values populated."""
        if not projections:
            return []

        categories = self._categories_for_context(projections, context)
        z_scores = self._calculate_z_scores(projections, categories)
        base_values = {
            projection.player_key or projection.player_name: self._composite_score(
                z_scores.get(projection.player_key or projection.player_name, {}),
                categories,
            )
            for projection in projections
        }
        replacement_baselines = self._replacement_baselines(
            projections=projections,
            base_values=base_values,
            context=context,
        )

        valued = []
        for projection in projections:
            key = projection.player_key or projection.player_name
            group = self._projection_group(projection)
            base_value = base_values[key]
            replacement_value = base_value - replacement_baselines.get(group, 0.0)
            valued.append(
                replace(
                    projection,
                    category_z_scores=z_scores.get(key, {}),
                    base_value=base_value,
                    replacement_value=replacement_value,
                    risk_adjusted_value=base_value,
                )
            )

        valued.sort(key=lambda projection: projection.replacement_value, reverse=True)
        return valued

    def _categories_for_context(
        self,
        projections: list[DraftPlayerProjection],
        context: LeagueContext,
    ) -> tuple[str, ...]:
        if context.stat_categories:
            return context.stat_categories
        return tuple(
            sorted(
                {
                    category
                    for projection in projections
                    for category in projection.category_projections
                }
            )
        )

    def _calculate_z_scores(
        self,
        projections: list[DraftPlayerProjection],
        categories: tuple[str, ...],
    ) -> dict[str, dict[str, float]]:
        groups = {"skater": [], "goalie": []}
        for projection in projections:
            groups[self._projection_group(projection)].append(projection)

        results: dict[str, dict[str, float]] = {}
        for group_projections in groups.values():
            for category in categories:
                values = [
                    projection.category_projections.get(category)
                    for projection in group_projections
                    if category in projection.category_projections
                ]
                values = [value for value in values if value is not None]
                if len(values) < 2:
                    for projection in group_projections:
                        results.setdefault(
                            projection.player_key or projection.player_name, {}
                        )[category] = 0.0
                    continue

                category_mean = mean(values)
                category_std = pstdev(values)
                if category_std == 0:
                    category_std = 1.0

                for projection in group_projections:
                    key = projection.player_key or projection.player_name
                    value = projection.category_projections.get(category)
                    if value is None:
                        z_score = 0.0
                    elif category in INVERTED_STATS:
                        z_score = -(value - category_mean) / category_std
                    else:
                        z_score = (value - category_mean) / category_std
                    results.setdefault(key, {})[category] = z_score

        return results

    def _composite_score(self, z_scores: dict[str, float], categories: tuple[str, ...]) -> float:
        if not categories:
            return 0.0
        return sum(z_scores.get(category, 0.0) for category in categories) / len(categories)

    def _replacement_baselines(
        self,
        *,
        projections: list[DraftPlayerProjection],
        base_values: dict[str, float],
        context: LeagueContext,
    ) -> dict[str, float]:
        baselines = {}
        for group in ("skater", "goalie"):
            group_values = sorted(
                (
                    base_values[projection.player_key or projection.player_name]
                    for projection in projections
                    if self._projection_group(projection) == group
                ),
                reverse=True,
            )
            if not group_values:
                baselines[group] = 0.0
                continue

            demand = self._replacement_demand(group, context)
            if demand <= 0:
                baselines[group] = group_values[len(group_values) // 2]
                continue
            baselines[group] = group_values[min(len(group_values) - 1, demand - 1)]

        return baselines

    def _replacement_demand(self, group: str, context: LeagueContext) -> int:
        if context.num_teams <= 0:
            return 0

        active_slots = context.active_roster_slots
        if not active_slots:
            return 0

        if group == "goalie":
            slot_count = sum(slot.count for slot in active_slots if slot.position == "G")
        else:
            slot_count = sum(
                slot.count
                for slot in active_slots
                if slot.position not in {"G", "BN", "IR", "IR+"}
            )
        return slot_count * context.num_teams

    def _projection_group(self, projection: DraftPlayerProjection) -> str:
        return "goalie" if "G" in projection.eligible_positions else "skater"

