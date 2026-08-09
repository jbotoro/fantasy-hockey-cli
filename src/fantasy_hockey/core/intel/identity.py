"""Manager identity resolution (spec §1 identity rules).

Key on the Yahoo account ``guid``; co-managed teams attribute to the
first-listed manager; a missing GUID mints a synthetic per-season key that
never cross-links seasons. Display names are cosmetic aliases, never keys.
"""

from dataclasses import dataclass
from typing import Dict, List, Union

HIDDEN_NICKNAME = "--hidden--"


@dataclass(frozen=True)
class ManagerIdentity:
    """Resolved identity for one team's manager in one season."""

    key: str
    display_name: str
    is_synthetic: bool


def resolve_manager_identity(
    managers: List[Dict],
    season: str,
    team_id: Union[int, str],
) -> ManagerIdentity:
    """Resolve a team's manager identity from Yahoo's managers list.

    Args:
        managers: Yahoo manager dicts for one team (may be empty or multiple —
            co-managed teams attribute to the first listed).
        season: Season string, used only for the synthetic fallback key.
        team_id: League-local team id, used only for the synthetic fallback.

    Returns:
        ManagerIdentity keyed on guid, or a synthetic ``{season}:{team_id}``
        key (is_synthetic=True) that never cross-links seasons.
    """
    primary = managers[0] if managers else {}
    guid = (primary.get("guid") or "").strip()

    nickname = (primary.get("nickname") or "").strip()
    display_name = "" if nickname == HIDDEN_NICKNAME else nickname

    if guid:
        return ManagerIdentity(
            key=guid, display_name=display_name, is_synthetic=False
        )

    return ManagerIdentity(
        key=f"{season}:{team_id}", display_name=display_name, is_synthetic=True
    )
