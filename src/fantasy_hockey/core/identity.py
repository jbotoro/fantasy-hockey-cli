"""Identity and normalization helpers shared across data sources."""

from __future__ import annotations

import hashlib
import re
import unicodedata
from dataclasses import dataclass, field
from typing import Iterable


TEAM_ABBREVIATION_ALIASES = {
    "ANH": "ANA",
    "ANA": "ANA",
    "ARI": "UTA",
    "UTA": "UTA",
    "BOS": "BOS",
    "BUF": "BUF",
    "CAL": "CGY",
    "CGY": "CGY",
    "CAR": "CAR",
    "CHI": "CHI",
    "CLB": "CBJ",
    "CBJ": "CBJ",
    "COL": "COL",
    "DAL": "DAL",
    "DET": "DET",
    "EDM": "EDM",
    "FLA": "FLA",
    "LA": "LAK",
    "LAK": "LAK",
    "MIN": "MIN",
    "MON": "MTL",
    "MTL": "MTL",
    "NAS": "NSH",
    "NSH": "NSH",
    "NJ": "NJD",
    "NJD": "NJD",
    "NYI": "NYI",
    "NYR": "NYR",
    "OTT": "OTT",
    "PHI": "PHI",
    "PIT": "PIT",
    "SJ": "SJS",
    "SJS": "SJS",
    "SEA": "SEA",
    "STL": "STL",
    "TB": "TBL",
    "TBL": "TBL",
    "TOR": "TOR",
    "VAN": "VAN",
    "VGK": "VGK",
    "WAS": "WSH",
    "WSH": "WSH",
    "WPG": "WPG",
}


@dataclass(frozen=True)
class PlayerIdentity:
    """Stable identity for joining Yahoo, NHL, projections, and news."""

    player_key: str = ""
    yahoo_player_id: str = ""
    nhl_player_id: str = ""
    name: str = ""
    normalized_name: str = ""
    nhl_team: str = ""
    positions: tuple[str, ...] = field(default_factory=tuple)

    @classmethod
    def from_yahoo_player(cls, player: dict) -> "PlayerIdentity":
        """Create identity from a parsed Yahoo player dictionary."""
        name = player.get("name", "") or ""
        return cls(
            player_key=player.get("player_key") or "",
            yahoo_player_id=str(player.get("player_id") or ""),
            name=name,
            normalized_name=normalize_player_name(name),
            nhl_team=normalize_team_abbreviation(player.get("team")),
            positions=tuple(player.get("positions") or ()),
        )


def normalize_player_name(name: str | None) -> str:
    """Normalize player names for best-effort cross-source matching."""
    if not name:
        return ""

    normalized = unicodedata.normalize("NFKD", name)
    ascii_name = normalized.encode("ascii", "ignore").decode("ascii")
    ascii_name = ascii_name.lower()
    ascii_name = re.sub(r"[^a-z0-9 ]+", " ", ascii_name)
    ascii_name = re.sub(r"\b(jr|sr|ii|iii|iv)\b", " ", ascii_name)
    ascii_name = re.sub(r"\s+", " ", ascii_name).strip()
    return ascii_name


def normalize_team_abbreviation(team: str | None) -> str:
    """Normalize Yahoo/NHL/team-source abbreviations to one canonical form."""
    if not team:
        return ""
    cleaned = team.strip().upper()
    return TEAM_ABBREVIATION_ALIASES.get(cleaned, cleaned)


def stable_numeric_player_id(
    *,
    player_key: str | None = None,
    yahoo_player_id: str | int | None = None,
    name: str | None = None,
    team: str | None = None,
) -> int:
    """Return a stable integer for legacy code that still expects player_id."""
    if yahoo_player_id not in (None, ""):
        try:
            return int(yahoo_player_id)
        except (TypeError, ValueError):
            pass

    if player_key:
        key_tail = player_key.rsplit(".", 1)[-1]
        try:
            return int(key_tail)
        except ValueError:
            pass

    raw_key = "|".join(
        part for part in (player_key, normalize_player_name(name), normalize_team_abbreviation(team)) if part
    )
    digest = hashlib.sha1(raw_key.encode("utf-8")).hexdigest()
    return int(digest[:10], 16)


def normalize_positions(positions: Iterable[str] | str | None) -> tuple[str, ...]:
    """Normalize a position list or comma-separated string."""
    if positions is None:
        return tuple()
    if isinstance(positions, str):
        raw_positions = positions.split(",")
    else:
        raw_positions = positions
    return tuple(pos.strip().upper() for pos in raw_positions if pos and pos.strip())

