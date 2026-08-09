"""JSON persistence for draft sessions."""

from __future__ import annotations

import json
from pathlib import Path

from fantasy_hockey.config.settings import settings
from fantasy_hockey.core.draft.models import DraftSession


class DraftSessionStore:
    """Persist draft sessions as inspectable JSON files."""

    def __init__(self, root_dir: Path | None = None):
        self.root_dir = root_dir or (settings.data_dir / "draft_sessions")
        self.root_dir.mkdir(parents=True, exist_ok=True)

    def save(self, session: DraftSession) -> Path:
        """Save a draft session and return the written path."""
        path = self.path_for(session.session_id)
        path.write_text(
            json.dumps(session.to_dict(), indent=2, sort_keys=True),
            encoding="utf-8",
        )
        return path

    def load(self, session_id: str) -> DraftSession:
        """Load a draft session by ID."""
        path = self.path_for(session_id)
        data = json.loads(path.read_text(encoding="utf-8"))
        return DraftSession.from_dict(data)

    def list_session_ids(self) -> list[str]:
        """Return known session IDs sorted by most recently modified."""
        paths = sorted(
            self.root_dir.glob("*.json"),
            key=lambda path: (path.stat().st_mtime, path.name),
            reverse=True,
        )
        return [path.stem for path in paths]

    def latest(self) -> DraftSession:
        """Load the most recently modified session."""
        session_ids = self.list_session_ids()
        if not session_ids:
            raise FileNotFoundError("No draft sessions found")
        return self.load(session_ids[0])

    def path_for(self, session_id: str) -> Path:
        """Return the JSON path for a session ID."""
        safe_session_id = session_id.replace("/", "_")
        return self.root_dir / f"{safe_session_id}.json"
