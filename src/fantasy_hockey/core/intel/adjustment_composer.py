"""Intel Adjustment composer (spec §4, issue I.8, ADR-0006).

Composes the active adjustment set from norms, self-calibration, and the
opponent's Manager Profile. Three types, all "better inputs" — model identity
is never adjusted. Every adjustment carries an evidence sentence and a
passing N-gate; the kill switch (INTEL_ADJUSTMENTS=off env or vanilla flag)
yields an empty set.
"""

import os
from dataclasses import dataclass
from math import sqrt
from typing import List, Optional

from sqlalchemy.orm import Session

from fantasy_hockey.config.constants import (
    INTEL_EFFECT_THRESHOLD_SIGMA,
    INTEL_MIN_LEAGUE_OBSERVATIONS,
)
from fantasy_hockey.core.intel.norms import (
    compute_league_norms,
    compute_self_calibration,
)
from fantasy_hockey.core.intel.profile_analyzer import ManagerProfileAnalyzer
from fantasy_hockey.utils.logger import get_logger

logger = get_logger(__name__)

INTEL_KILL_SWITCH_ENV = "INTEL_ADJUSTMENTS"


@dataclass(frozen=True)
class IntelAdjustment:
    """One bounded, evidence-backed model-input change (CONTEXT.md glossary)."""

    type: str        # sigma | calibration | opponent_shading
    target: str      # category
    value: float     # observed σ | bias pct | band shift (±1)
    n: int           # evidence count
    evidence_sentence: str


def intel_enabled(vanilla: bool = False) -> bool:
    """Kill switch: vanilla flag or INTEL_ADJUSTMENTS=off disables everything."""
    if vanilla:
        return False
    return os.environ.get(INTEL_KILL_SWITCH_ENV, "on").strip().lower() != "off"


def sigma_blend_weight(n: int) -> float:
    """Weight of the observed σ vs the theoretical estimate — no cliffs."""
    if n <= 0:
        return 0.0
    return min(n / INTEL_MIN_LEAGUE_OBSERVATIONS, 1.0)


class AdjustmentComposer:
    """Compose the active Intel Adjustment set from observations."""

    def compose(
        self,
        session: Session,
        current_season: str,
        team_key: Optional[str] = None,
        opponent_guid: Optional[str] = None,
        vanilla: bool = False,
    ) -> List[IntelAdjustment]:
        """Build the active adjustment list.

        Args:
            session: Database session (read-only use).
            current_season: Season anchoring the profile window.
            team_key: Our team — enables self-calibration adjustments.
            opponent_guid: This week's opponent — enables opponent shading.
            vanilla: Kill switch (also honored via INTEL_ADJUSTMENTS=off).
        """
        if not intel_enabled(vanilla):
            logger.debug("Intel adjustments disabled (kill switch)")
            return []

        adjustments: List[IntelAdjustment] = []
        adjustments.extend(self._sigma_adjustments(session))
        if team_key:
            adjustments.extend(self._calibration_adjustments(session, team_key))
        if opponent_guid:
            adjustments.extend(
                self._opponent_shading(session, current_season, opponent_guid)
            )
        return adjustments

    @staticmethod
    def _sigma_adjustments(session: Session) -> List[IntelAdjustment]:
        adjustments = []
        for category, norm in compute_league_norms(session).items():
            if norm.n_team_weeks < 2 or norm.std <= 0:
                continue
            weight = sigma_blend_weight(norm.n_team_weeks)
            adjustments.append(IntelAdjustment(
                type="sigma",
                target=category,
                value=norm.std,
                n=norm.n_team_weeks,
                evidence_sentence=(
                    f"{category} σ: league-observed {norm.std:.1f} from "
                    f"{norm.n_team_weeks} team-weeks (blend weight {weight:.0%})"
                ),
            ))
        return adjustments

    @staticmethod
    def _calibration_adjustments(
        session: Session, team_key: str
    ) -> List[IntelAdjustment]:
        adjustments = []
        for category, entry in compute_self_calibration(
            session, team_key=team_key
        ).items():
            if not entry.active:
                continue
            direction = "low" if entry.bias_pct > 0 else "high"
            adjustments.append(IntelAdjustment(
                type="calibration",
                target=category,
                value=entry.bias_pct,
                n=entry.n_weeks,
                evidence_sentence=(
                    f"{category} projections ran {abs(entry.bias_pct):.0%} "
                    f"{direction} over {entry.n_weeks} weeks — correcting "
                    f"{entry.bias_pct:+.0%}"
                ),
            ))
        return adjustments

    @staticmethod
    def _opponent_shading(
        session: Session, current_season: str, opponent_guid: str
    ) -> List[IntelAdjustment]:
        profiles = ManagerProfileAnalyzer().compute(
            session, current_season=current_season
        )
        profile = profiles.get(opponent_guid)
        if profile is None:
            logger.debug(f"No profile for opponent {opponent_guid} — no shading")
            return []

        adjustments = []
        for category, win_rate in profile.category_build.items():
            n = profile.n_weeks_observed
            if n <= 0:
                continue
            # Binomial z of the win-rate deviation from a coin flip
            z = abs(win_rate - 0.5) / sqrt(0.25 / n)
            if z < INTEL_EFFECT_THRESHOLD_SIGMA:
                continue

            if win_rate > 0.5:
                shift, verb = -1.0, "wins"
            else:
                shift, verb = 1.0, "loses"
            adjustments.append(IntelAdjustment(
                type="opponent_shading",
                target=category,
                value=shift,
                n=n,
                evidence_sentence=(
                    f"Opponent {verb} {category} {win_rate:.0%} of weeks "
                    f"(N={n}) — shifting your {category} outlook one band "
                    f"{'down' if shift < 0 else 'up'}"
                ),
            ))
        return adjustments
