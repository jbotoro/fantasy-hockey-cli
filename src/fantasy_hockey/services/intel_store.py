"""Write path for League Intelligence observations (spec §1, ADR-0005).

All observation writes go through these helpers. Semantics: insert-or-ignore —
an observation, once written, is never updated. The single sanctioned
exception is the current week's projection snapshot (issue I.2).
"""

from typing import Dict, List, Type

from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.orm import Session

from fantasy_hockey.db.intel_models import IntelProjectionSnapshot
from fantasy_hockey.db.models import Base
from fantasy_hockey.utils.logger import get_logger

logger = get_logger(__name__)


def insert_observations(
    session: Session,
    model: Type[Base],
    rows: List[Dict],
) -> int:
    """Insert observation rows, silently ignoring duplicates.

    Duplicate = conflict on the model's primary key or any unique constraint.
    The stored row always wins — observations are immutable (ADR-0005).

    Returns:
        Number of rows actually inserted.
    """
    if not rows:
        return 0

    inserted = 0
    for row in rows:
        statement = (
            sqlite_insert(model.__table__)
            .values(**row)
            .on_conflict_do_nothing()
        )
        result = session.execute(statement)
        inserted += result.rowcount

    if inserted < len(rows):
        logger.debug(
            f"{model.__tablename__}: ignored {len(rows) - inserted} duplicate "
            f"observation(s) of {len(rows)}"
        )

    return inserted


def upsert_projection_snapshot(
    session: Session,
    season: str,
    week: int,
    category: str,
    projected_value: float,
    model_version: str,
) -> None:
    """Write the current week's projection snapshot (issue I.2).

    The one sanctioned same-key overwrite: re-running predict within a week
    updates that week's row for the same model version. Rows for other weeks
    or versions are separate observations and are never touched.
    """
    statement = (
        sqlite_insert(IntelProjectionSnapshot.__table__)
        .values(
            season=season,
            week=week,
            category=category,
            projected_value=projected_value,
            model_version=model_version,
        )
    )
    statement = statement.on_conflict_do_update(
        index_elements=["season", "week", "category", "model_version"],
        set_={"projected_value": statement.excluded.projected_value},
    )
    session.execute(statement)
