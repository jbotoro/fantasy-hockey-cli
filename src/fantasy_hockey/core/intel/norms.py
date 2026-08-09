"""League norms and self-calibration (spec §2, issue I.7).

League Norm: what a winning week actually looks like per category in THIS
league, from all teams' history. Self-calibration: the model's per-category
projection bias, from Projection Snapshots vs actuals — capped, N-gated,
silent below the gate. Both recompute statelessly from observations.
"""

import statistics
from dataclasses import dataclass
from typing import Dict, List

from sqlalchemy.orm import Session

from fantasy_hockey.config.constants import (
    INTEL_CALIBRATION_CAP,
    INTEL_MIN_SELF_WEEKS,
)
from fantasy_hockey.db.intel_models import (
    IntelMatchupResult,
    IntelProjectionSnapshot,
)
from fantasy_hockey.utils.logger import get_logger

logger = get_logger(__name__)


@dataclass(frozen=True)
class LeagueNorm:
    """Weekly team-total distribution for one category."""

    category: str
    n_team_weeks: int
    mean: float
    std: float
    p25: float
    p50: float
    p75: float
    winning_value_median: float


@dataclass(frozen=True)
class CalibrationEntry:
    """The model's observed projection bias for one category."""

    category: str
    bias_pct: float  # capped at ±INTEL_CALIBRATION_CAP
    n_weeks: int
    active: bool  # False below INTEL_MIN_SELF_WEEKS — consumers must respect


def _percentile(sorted_values: List[float], fraction: float) -> float:
    """Linear-interpolation percentile on a pre-sorted list."""
    if not sorted_values:
        return 0.0
    if len(sorted_values) == 1:
        return sorted_values[0]
    position = fraction * (len(sorted_values) - 1)
    lower = int(position)
    upper = min(lower + 1, len(sorted_values) - 1)
    weight = position - lower
    return sorted_values[lower] * (1 - weight) + sorted_values[upper] * weight


def compute_league_norms(session: Session) -> Dict[str, LeagueNorm]:
    """Per-category weekly-total distributions across all teams' weeks.

    Consolation weeks are excluded — they don't reflect competitive play.
    """
    rows = (
        session.query(IntelMatchupResult)
        .filter(IntelMatchupResult.is_consolation.is_(False))
        .all()
    )

    values_by_category: Dict[str, List[float]] = {}
    winning_by_category: Dict[str, List[float]] = {}
    for row in rows:
        if row.value is None:
            continue
        values_by_category.setdefault(row.category, []).append(row.value)
        if row.outcome == "won":
            winning_by_category.setdefault(row.category, []).append(row.value)

    norms: Dict[str, LeagueNorm] = {}
    for category, values in values_by_category.items():
        ordered = sorted(values)
        winning = sorted(winning_by_category.get(category, []))
        norms[category] = LeagueNorm(
            category=category,
            n_team_weeks=len(values),
            mean=statistics.mean(values),
            std=statistics.pstdev(values) if len(values) > 1 else 0.0,
            p25=_percentile(ordered, 0.25),
            p50=_percentile(ordered, 0.50),
            p75=_percentile(ordered, 0.75),
            winning_value_median=_percentile(winning, 0.50),
        )
    return norms


def compute_self_calibration(
    session: Session, team_key: str
) -> Dict[str, CalibrationEntry]:
    """Per-category projection bias: mean((actual − projected) / projected).

    Joins Projection Snapshots to our own matchup actuals by (season, week,
    category). Weeks without actuals (the current week) and zero projections
    are skipped. Bias is capped at ±INTEL_CALIBRATION_CAP and inactive below
    INTEL_MIN_SELF_WEEKS.
    """
    snapshots = session.query(IntelProjectionSnapshot).all()
    actuals = {
        (r.season, r.week, r.category): r.value
        for r in session.query(IntelMatchupResult)
        .filter(IntelMatchupResult.team_key == team_key)
        .all()
        if r.value is not None
    }

    errors_by_category: Dict[str, List[float]] = {}
    for snap in snapshots:
        if snap.projected_value == 0:
            continue
        actual = actuals.get((snap.season, snap.week, snap.category))
        if actual is None:
            continue
        error = (actual - snap.projected_value) / snap.projected_value
        errors_by_category.setdefault(snap.category, []).append(error)

    calibration: Dict[str, CalibrationEntry] = {}
    for category, errors in errors_by_category.items():
        raw_bias = statistics.mean(errors)
        capped = max(-INTEL_CALIBRATION_CAP, min(INTEL_CALIBRATION_CAP, raw_bias))
        calibration[category] = CalibrationEntry(
            category=category,
            bias_pct=capped,
            n_weeks=len(errors),
            active=len(errors) >= INTEL_MIN_SELF_WEEKS,
        )
    return calibration
