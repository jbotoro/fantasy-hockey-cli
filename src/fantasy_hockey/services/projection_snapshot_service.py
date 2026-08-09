"""Persist matchup projections as observations (spec §3, issue I.2).

Every `matchup predict` run writes its per-category projections to
intel_projection_snapshots. Independent of Yahoo API availability and of the
intel sync path — this is the tool banking its own predictions so
self-calibration has something to learn from.
"""

from datetime import date
from typing import Optional

from sqlalchemy.orm import Session

from fantasy_hockey.config.constants import PROJECTION_MODEL_VERSION
from fantasy_hockey.services.intel_store import upsert_projection_snapshot
from fantasy_hockey.utils.logger import get_logger

logger = get_logger(__name__)

SEASON_ROLLOVER_MONTH = 8  # Aug onward counts as the upcoming season


def current_season(today: Optional[date] = None) -> str:
    """NHL season label: the season's starting year.

    A season spans Oct–Apr; from August onward we're in (or preparing) the
    season that starts that calendar year.
    """
    today = today or date.today()
    year = today.year if today.month >= SEASON_ROLLOVER_MONTH else today.year - 1
    return str(year)


def persist_projection_snapshots(
    prediction: object,
    week: int,
    session: Session,
    today: Optional[date] = None,
) -> int:
    """Write one snapshot row per projected category for this week.

    Re-running within the same week updates that week's rows (the one
    sanctioned same-key overwrite — past weeks are never touched).

    Args:
        prediction: Object with a ``category_predictions`` dict
            (category -> {"team_value": float, ...}).
        week: Matchup week number.
        session: Database session (caller commits).
        today: Injectable date for season derivation (tests).

    Returns:
        Number of category snapshots written.
    """
    season = current_season(today)
    category_predictions = getattr(prediction, "category_predictions", None) or {}

    written = 0
    for category, values in category_predictions.items():
        team_value = values.get("team_value")
        if team_value is None:
            logger.debug(f"projection snapshot: no team_value for {category}, skipping")
            continue

        upsert_projection_snapshot(
            session,
            season=season,
            week=week,
            category=category,
            projected_value=float(team_value),
            model_version=PROJECTION_MODEL_VERSION,
        )
        written += 1

    logger.debug(f"projection snapshots written: {written} (week {week}, season {season})")
    return written
