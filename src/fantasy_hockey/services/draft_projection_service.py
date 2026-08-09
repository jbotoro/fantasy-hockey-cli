"""Projection import and normalization for draft sources."""

from __future__ import annotations

import csv
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from fantasy_hockey.config.constants import ALL_CATEGORIES
from fantasy_hockey.core.draft.models import DraftPlayerProjection
from fantasy_hockey.core.identity import (
    normalize_player_name,
    normalize_positions,
    normalize_team_abbreviation,
)
from fantasy_hockey.services.draft_source_registry import DraftSource


CATEGORY_ALIASES = {
    "G": {"g", "goals", "goal"},
    "A": {"a", "assists", "assist"},
    "PTS": {"pts", "points", "p"},
    "+/-": {"+/-", "plus_minus", "plusminus", "+-", "plus/minus"},
    "PIM": {"pim", "penalty_minutes"},
    "PPP": {"ppp", "power_play_points", "powerplaypoints", "pp points"},
    "SHP": {"shp", "short_handed_points", "short handed points"},
    "SOG": {"sog", "shots", "shots_on_goal"},
    "HIT": {"hit", "hits"},
    "BLK": {"blk", "blocks", "blocked_shots"},
    "FW": {"fw", "faceoff_wins"},
    "W": {"w", "wins"},
    "GAA": {"gaa"},
    "SV%": {"sv%", "svpct", "save_percentage", "save %"},
    "SHO": {"sho", "so", "shutouts"},
    "SV": {"sv", "saves"},
}

FIELD_ALIASES = {
    "player_name": {"player_name", "player", "name", "full_name"},
    "player_key": {"player_key", "yahoo_player_key"},
    "nhl_player_id": {"nhl_player_id", "nhl_id"},
    "position": {"position", "positions", "pos", "eligible_positions"},
    "nhl_team": {"nhl_team", "team", "tm"},
    "projected_games": {"projected_games", "games", "gp", "games_played"},
    "adp": {"adp", "avg_draft_position"},
    "market_rank": {"market_rank", "rank", "overall_rank", "ecr"},
    "tier": {"tier"},
    "projection_source": {"projection_source", "source"},
    "source_updated_at": {"source_updated_at", "updated_at"},
    "source_weight": {"source_weight", "weight"},
}


@dataclass
class ProjectionImportResult:
    """Result of importing one source file."""

    source: DraftSource
    projections: list[DraftPlayerProjection]
    unmatched_rows: list[dict[str, Any]]
    row_count: int

    @property
    def matched_count(self) -> int:
        return len(self.projections)

    @property
    def unmatched_count(self) -> int:
        return len(self.unmatched_rows)

    def audit(self) -> dict[str, Any]:
        return {
            "source_name": self.source.source_name,
            "source_type": self.source.source_type,
            "row_count": self.row_count,
            "matched_count": self.matched_count,
            "unmatched_count": self.unmatched_count,
            "unmatched_players": [
                row.get("player_name") or row.get("name") or row.get("player")
                for row in self.unmatched_rows
            ],
        }


class DraftProjectionService:
    """Import source spreadsheets into normalized draft projections."""

    def import_csv(
        self,
        path: Path | str,
        source: DraftSource,
    ) -> ProjectionImportResult:
        """Import projections from a CSV file."""
        path = Path(path)
        projections: list[DraftPlayerProjection] = []
        unmatched_rows: list[dict[str, Any]] = []

        with path.open(newline="", encoding="utf-8-sig") as handle:
            reader = csv.DictReader(handle)
            for row in reader:
                normalized = self.normalize_row(row, source)
                if not normalized.get("player_name"):
                    unmatched_rows.append(row)
                    continue
                projections.append(self.to_projection(normalized, source))

        return ProjectionImportResult(
            source=source,
            projections=projections,
            unmatched_rows=unmatched_rows,
            row_count=len(projections) + len(unmatched_rows),
        )

    def write_normalized_csv(
        self,
        projections: list[DraftPlayerProjection],
        path: Path | str,
    ) -> Path:
        """Write normalized projections to CSV."""
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        category_names = sorted(
            {
                category
                for projection in projections
                for category in projection.category_projections
            }
        )
        fields = [
            "player_key",
            "player_name",
            "eligible_positions",
            "nhl_team",
            "projection_source",
            "projected_games",
            "adp",
            "market_rank",
            "tier",
            *category_names,
        ]
        with path.open("w", newline="", encoding="utf-8") as handle:
            writer = csv.DictWriter(handle, fieldnames=fields)
            writer.writeheader()
            for projection in projections:
                row = {
                    "player_key": projection.player_key,
                    "player_name": projection.player_name,
                    "eligible_positions": ",".join(projection.eligible_positions),
                    "nhl_team": projection.nhl_team,
                    "projection_source": projection.projection_source,
                    "projected_games": projection.projected_games,
                    "adp": projection.adp,
                    "market_rank": projection.market_rank,
                    "tier": projection.tier,
                }
                row.update(projection.category_projections)
                writer.writerow(row)
        return path

    def diff_projection_sets(
        self,
        previous: list[DraftPlayerProjection],
        current: list[DraftPlayerProjection],
        swing_threshold: float = 5.0,
    ) -> dict[str, Any]:
        """Compare two normalized projection sets."""
        previous_by_key = {projection_identity_key(projection): projection for projection in previous}
        current_by_key = {projection_identity_key(projection): projection for projection in current}

        added_keys = sorted(set(current_by_key) - set(previous_by_key))
        removed_keys = sorted(set(previous_by_key) - set(current_by_key))
        changed = []

        for key in sorted(set(previous_by_key) & set(current_by_key)):
            old = previous_by_key[key]
            new = current_by_key[key]
            category_deltas = {}
            for category in sorted(
                set(old.category_projections) | set(new.category_projections)
            ):
                old_value = old.category_projections.get(category, 0.0)
                new_value = new.category_projections.get(category, 0.0)
                delta = new_value - old_value
                if abs(delta) >= swing_threshold:
                    category_deltas[category] = delta

            games_delta = new.projected_games - old.projected_games
            if category_deltas or abs(games_delta) >= swing_threshold:
                changed.append(
                    {
                        "player_key": new.player_key or old.player_key,
                        "player_name": new.player_name,
                        "projected_games_delta": games_delta,
                        "category_deltas": category_deltas,
                    }
                )

        return {
            "added": [current_by_key[key].player_name for key in added_keys],
            "removed": [previous_by_key[key].player_name for key in removed_keys],
            "changed": changed,
        }

    def normalize_row(self, row: dict[str, Any], source: DraftSource) -> dict[str, Any]:
        """Normalize one imported CSV row to internal names."""
        normalized_row = {normalize_column_name(k): v for k, v in row.items()}
        mapped: dict[str, Any] = {}

        for internal_field, aliases in FIELD_ALIASES.items():
            value = self._lookup_value(normalized_row, aliases, source.column_mapping)
            if value not in (None, ""):
                mapped[internal_field] = value

        categories = {}
        for category, aliases in CATEGORY_ALIASES.items():
            value = self._lookup_value(normalized_row, aliases, source.column_mapping)
            if value not in (None, ""):
                categories[category] = parse_float(value)

        mapped["category_projections"] = {
            category: value
            for category, value in categories.items()
            if value is not None and category in ALL_CATEGORIES
        }
        return mapped

    def to_projection(
        self,
        normalized: dict[str, Any],
        source: DraftSource,
    ) -> DraftPlayerProjection:
        """Convert a normalized row to a DraftPlayerProjection."""
        player_name = str(normalized.get("player_name", "")).strip()
        positions = normalize_positions(normalized.get("position"))
        source_name = normalized.get("projection_source") or source.source_name

        return DraftPlayerProjection(
            player_key=str(normalized.get("player_key", "") or ""),
            player_name=player_name,
            eligible_positions=positions,
            nhl_team=normalize_team_abbreviation(normalized.get("nhl_team")),
            projection_source=str(source_name),
            projected_games=parse_float(normalized.get("projected_games")) or 0.0,
            category_projections=normalized.get("category_projections", {}),
            adp=parse_float(normalized.get("adp")),
            market_rank=parse_int(normalized.get("market_rank")),
            tier=parse_int(normalized.get("tier")),
        )

    def _lookup_value(
        self,
        normalized_row: dict[str, Any],
        aliases: set[str],
        column_mapping: dict[str, str],
    ) -> Any:
        normalized_aliases = {normalize_column_name(alias) for alias in aliases}
        for source_column, target_column in column_mapping.items():
            if normalize_column_name(target_column) in normalized_aliases:
                value = normalized_row.get(normalize_column_name(source_column))
                if value not in (None, ""):
                    return value

        for alias in aliases:
            value = normalized_row.get(normalize_column_name(alias))
            if value not in (None, ""):
                return value
        return None


def normalize_column_name(column: str | None) -> str:
    """Normalize source column names for flexible CSV imports."""
    if not column:
        return ""
    return (
        column.strip()
        .lower()
        .replace(" ", "_")
        .replace("-", "_")
        .replace("/", "_")
    )


def projection_identity_key(projection: DraftPlayerProjection) -> str:
    """Return the best available identity key for a projection row."""
    if projection.player_key:
        return f"key:{projection.player_key}"
    normalized_name = normalize_player_name(projection.player_name)
    team = normalize_team_abbreviation(projection.nhl_team)
    return f"name:{normalized_name}|team:{team}"


def parse_float(value: Any) -> float | None:
    """Parse floats from common spreadsheet values."""
    if value in (None, ""):
        return None
    try:
        if isinstance(value, str):
            value = value.strip().replace(",", "")
            if value.endswith("%"):
                return float(value[:-1]) / 100
        return float(value)
    except (TypeError, ValueError):
        return None


def parse_int(value: Any) -> int | None:
    """Parse ints from common spreadsheet values."""
    parsed = parse_float(value)
    return int(parsed) if parsed is not None else None
