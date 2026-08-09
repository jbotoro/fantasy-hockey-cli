"""Draft projection source registry and manifests."""

from __future__ import annotations

import json
import shutil
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from fantasy_hockey.config.settings import settings


@dataclass
class DraftSource:
    """Metadata for a projection/ranking/deployment source."""

    source_name: str
    source_type: str = "projection"
    source_weight: float = 1.0
    source_url: str = ""
    source_owner: str = ""
    license_note: str = ""
    season: str = ""
    version: str = "v1"
    published_at: str = ""
    downloaded_at: str = ""
    imported_at: str = ""
    stale_after: str = ""
    is_aggregate: bool = False
    category_weights: dict[str, float] = field(default_factory=dict)
    column_mapping: dict[str, str] = field(default_factory=dict)
    unmatched_player_count: int = 0
    notes: str = ""

    @property
    def slug(self) -> str:
        """Filesystem-safe source slug."""
        return slugify_source_name(self.source_name)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "DraftSource":
        return cls(**data)


class DraftSourceRegistry:
    """Manage draft source watchlists and manifests."""

    def __init__(self, root_dir: Path | None = None):
        self.root_dir = root_dir or (settings.data_dir / "draft_sources")
        self.root_dir.mkdir(parents=True, exist_ok=True)
        self.raw_dir.mkdir(parents=True, exist_ok=True)
        self.normalized_dir.mkdir(parents=True, exist_ok=True)
        self.manifest_dir.mkdir(parents=True, exist_ok=True)
        self.audit_dir.mkdir(parents=True, exist_ok=True)

    @property
    def watchlist_path(self) -> Path:
        return self.root_dir / "watchlist.json"

    @property
    def manifest_dir(self) -> Path:
        return self.root_dir / "manifests"

    @property
    def raw_dir(self) -> Path:
        return self.root_dir / "raw"

    @property
    def normalized_dir(self) -> Path:
        return self.root_dir / "normalized"

    @property
    def audit_dir(self) -> Path:
        return self.root_dir / "audits"

    def default_watchlist(self, season: str = "") -> list[DraftSource]:
        """Return default high-priority draft sources."""
        return [
            DraftSource(
                source_name="Crome Aggregate Projections",
                source_type="aggregate_projection",
                source_weight=1.15,
                season=season,
                is_aggregate=True,
                notes=(
                    "User-trusted aggregate spreadsheet from most recent draft; "
                    "avoid double-counting if component sources are imported."
                ),
            ),
            DraftSource(
                source_name="DtZ Fantasy Projections",
                source_type="projection",
                source_weight=1.1,
                season=season,
                notes="User-trusted comprehensive spreadsheet from two drafts ago.",
            ),
            DraftSource(
                source_name="FreshSheets/Scott Cullen-style Projections",
                source_type="projection",
                source_weight=1.1,
                season=season,
                notes="High-priority fantasy-hockey-specific spreadsheet source.",
            ),
            DraftSource(
                source_name="Dobber/Fantasy Hockey Geek",
                source_type="projection",
                source_weight=1.0,
                season=season,
                notes="High-priority fantasy-hockey-specific projection source.",
            ),
            DraftSource(
                source_name="RotoWire Export",
                source_type="projection",
                source_weight=1.0,
                season=season,
                notes="Strong paid/user-export projection source when available.",
            ),
        ]

    def ensure_watchlist(self, season: str = "") -> list[DraftSource]:
        """Load watchlist, seeding defaults if none exists."""
        if self.watchlist_path.exists():
            return self.load_watchlist()
        watchlist = self.default_watchlist(season=season)
        self.save_watchlist(watchlist)
        return watchlist

    def save_watchlist(self, sources: list[DraftSource]) -> Path:
        """Persist source watchlist."""
        self.watchlist_path.write_text(
            json.dumps([source.to_dict() for source in sources], indent=2, sort_keys=True),
            encoding="utf-8",
        )
        return self.watchlist_path

    def load_watchlist(self) -> list[DraftSource]:
        """Load source watchlist."""
        data = json.loads(self.watchlist_path.read_text(encoding="utf-8"))
        return [DraftSource.from_dict(item) for item in data]

    def save_manifest(self, source: DraftSource) -> Path:
        """Persist one source manifest."""
        path = self.manifest_path(source)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(
            json.dumps(source.to_dict(), indent=2, sort_keys=True),
            encoding="utf-8",
        )
        return path

    def load_manifest(self, source_name: str, version: str = "v1") -> DraftSource:
        """Load a source manifest by name/version."""
        path = self.manifest_dir / f"{slugify_source_name(source_name)}-{version}.json"
        data = json.loads(path.read_text(encoding="utf-8"))
        return DraftSource.from_dict(data)

    def manifest_path(self, source: DraftSource) -> Path:
        return self.manifest_dir / f"{source.slug}-{source.version}.json"

    def write_audit(self, source: DraftSource, audit: dict[str, Any]) -> Path:
        """Write a source audit report."""
        path = self.audit_dir / f"{source.slug}-{source.version}-audit.json"
        path.write_text(json.dumps(audit, indent=2, sort_keys=True), encoding="utf-8")
        return path

    def archive_raw_source(self, source: DraftSource, source_path: Path | str) -> Path:
        """Copy a raw source file into versioned draft source storage."""
        source_path = Path(source_path)
        season = source.season or "unknown-season"
        destination_dir = self.raw_dir / season / source.slug / source.version
        destination_dir.mkdir(parents=True, exist_ok=True)
        destination = destination_dir / source_path.name
        shutil.copy2(source_path, destination)
        return destination

    def normalized_path(self, source: DraftSource) -> Path:
        """Return the normalized CSV path for a source version."""
        season = source.season or "unknown-season"
        destination_dir = self.normalized_dir / season / source.slug
        destination_dir.mkdir(parents=True, exist_ok=True)
        return destination_dir / f"{source.version}.csv"


def slugify_source_name(source_name: str) -> str:
    """Return a lowercase filesystem-safe source name."""
    chars = []
    previous_dash = False
    for char in source_name.lower():
        if char.isalnum():
            chars.append(char)
            previous_dash = False
        elif not previous_dash:
            chars.append("-")
            previous_dash = True
    return "".join(chars).strip("-")
