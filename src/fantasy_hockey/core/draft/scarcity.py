"""Position and tier scarcity helpers for draft strategy."""

from __future__ import annotations

from dataclasses import dataclass

from fantasy_hockey.core.draft.models import DraftPlayerProjection


@dataclass(frozen=True)
class ScarcitySnapshot:
    """Remaining player counts for one position."""

    position: str
    remaining: int
    tier_counts: dict[int, int]


class DraftScarcityAnalyzer:
    """Analyze remaining position and tier scarcity."""

    def snapshots(self, available: list[DraftPlayerProjection]) -> dict[str, ScarcitySnapshot]:
        """Return scarcity snapshots by position."""
        position_counts: dict[str, int] = {}
        tier_counts: dict[str, dict[int, int]] = {}

        for player in available:
            for position in player.eligible_positions:
                position_counts[position] = position_counts.get(position, 0) + 1
                if player.tier is not None:
                    tier_counts.setdefault(position, {})
                    tier_counts[position][player.tier] = tier_counts[position].get(player.tier, 0) + 1

        return {
            position: ScarcitySnapshot(
                position=position,
                remaining=count,
                tier_counts=tier_counts.get(position, {}),
            )
            for position, count in position_counts.items()
        }

    def remaining_in_best_position_tier(
        self,
        player: DraftPlayerProjection,
        available: list[DraftPlayerProjection],
    ) -> int | None:
        """Return the smallest same-tier count among a player's eligible positions."""
        if player.tier is None:
            return None

        counts = []
        for position in player.eligible_positions:
            count = sum(
                1
                for other in available
                if other.tier == player.tier and position in other.eligible_positions
            )
            if count:
                counts.append(count)

        return min(counts) if counts else None

    def position_scarcity_bonus(
        self,
        player: DraftPlayerProjection,
        available: list[DraftPlayerProjection],
        teams_between_picks: int,
    ) -> tuple[float, str | None]:
        """Return a small bonus if a player's position is thin enough to matter."""
        snapshots = self.snapshots(available)
        bonuses = []

        for position in player.eligible_positions:
            snapshot = snapshots.get(position)
            if not snapshot:
                continue
            if snapshot.remaining <= max(teams_between_picks, 1):
                bonuses.append((0.45, f"{position} pool could dry up before your next pick"))
            elif snapshot.remaining <= max(teams_between_picks * 2, 2):
                bonuses.append((0.20, f"{position} pool is getting thin"))

        return max(bonuses, default=(0.0, None), key=lambda item: item[0])

    def tier_dropoff_bonus(
        self,
        player: DraftPlayerProjection,
        available: list[DraftPlayerProjection],
        teams_between_picks: int,
    ) -> tuple[float, str | None]:
        """Return a bonus if a player's tier may not survive to the next turn."""
        same_tier_remaining = self.remaining_in_best_position_tier(player, available)
        if same_tier_remaining is None:
            return 0.0, None

        if same_tier_remaining <= max(teams_between_picks, 1):
            return (
                0.65,
                f"only {same_tier_remaining} player(s) remain in this position tier",
            )
        if same_tier_remaining <= max(teams_between_picks * 2, 2):
            return (
                0.30,
                f"tier is likely to thin before your next pick",
            )
        return 0.0, None

