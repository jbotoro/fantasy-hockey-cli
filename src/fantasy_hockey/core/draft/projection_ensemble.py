"""Projection ensemble construction."""

from __future__ import annotations

from dataclasses import replace

from fantasy_hockey.core.draft.models import DraftPlayerProjection
from fantasy_hockey.core.identity import normalize_player_name, normalize_team_abbreviation


class ProjectionEnsemble:
    """Combine multiple projection sources into one player projection set."""

    def build(
        self,
        projections: list[DraftPlayerProjection],
        source_weights: dict[str, float] | None = None,
    ) -> list[DraftPlayerProjection]:
        """Build an ensemble projection per player."""
        source_weights = source_weights or {}
        grouped: dict[str, list[DraftPlayerProjection]] = {}

        for projection in projections:
            grouped.setdefault(projection_identity_key(projection), []).append(projection)

        ensembled = [
            self._combine_player(player_projections, source_weights)
            for player_projections in grouped.values()
        ]
        ensembled.sort(key=lambda projection: projection.player_name)
        return ensembled

    def _combine_player(
        self,
        projections: list[DraftPlayerProjection],
        source_weights: dict[str, float],
    ) -> DraftPlayerProjection:
        first = projections[0]
        weights = [source_weights.get(p.projection_source, 1.0) for p in projections]

        category_names = sorted(
            {
                category
                for projection in projections
                for category in projection.category_projections
            }
        )
        category_projections = {}
        for category in category_names:
            values = []
            value_weights = []
            for projection, weight in zip(projections, weights):
                if category in projection.category_projections:
                    values.append(projection.category_projections[category])
                    value_weights.append(weight)
            category_projections[category] = weighted_median(values, value_weights)

        positions = tuple(
            sorted(
                {
                    position
                    for projection in projections
                    for position in projection.eligible_positions
                }
            )
        )
        projected_games = weighted_median(
            [p.projected_games for p in projections if p.projected_games],
            [w for p, w in zip(projections, weights) if p.projected_games],
        )
        adp_values = [
            (p.adp, weight)
            for p, weight in zip(projections, weights)
            if p.adp is not None
        ]
        rank_values = [
            (p.market_rank, weight)
            for p, weight in zip(projections, weights)
            if p.market_rank is not None
        ]

        return replace(
            first,
            player_key=next((p.player_key for p in projections if p.player_key), ""),
            eligible_positions=positions or first.eligible_positions,
            nhl_team=next((p.nhl_team for p in projections if p.nhl_team), first.nhl_team),
            projection_source="ensemble",
            projected_games=projected_games or first.projected_games,
            category_projections=category_projections,
            adp=weighted_median(
                [value for value, _ in adp_values],
                [weight for _, weight in adp_values],
            ) if adp_values else None,
            market_rank=round(
                weighted_median(
                    [value for value, _ in rank_values],
                    [weight for _, weight in rank_values],
                )
            ) if rank_values else None,
            tier=min((p.tier for p in projections if p.tier is not None), default=None),
        )


def weighted_median(values: list[float], weights: list[float]) -> float:
    """Return weighted median for values with matching positive weights."""
    if not values:
        return 0.0

    weighted_values = sorted(
        (float(value), max(float(weight), 0.0))
        for value, weight in zip(values, weights)
    )
    total_weight = sum(weight for _, weight in weighted_values)
    if total_weight <= 0:
        return weighted_values[len(weighted_values) // 2][0]

    midpoint = total_weight / 2
    cumulative = 0.0
    for value, weight in weighted_values:
        cumulative += weight
        if cumulative >= midpoint:
            return value
    return weighted_values[-1][0]


def projection_identity_key(projection: DraftPlayerProjection) -> str:
    """Return the best available identity key for a projection row."""
    if projection.player_key:
        return f"key:{projection.player_key}"
    normalized_name = normalize_player_name(projection.player_name)
    team = normalize_team_abbreviation(projection.nhl_team)
    return f"name:{normalized_name}|team:{team}"
