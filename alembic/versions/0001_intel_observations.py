"""League Intelligence observation tables (spec §1, ADR-0005).

Revision ID: 0001_intel_observations
Revises:
Create Date: 2026-08-08
"""

from alembic import op

from fantasy_hockey.db import intel_models  # noqa: F401 — registers tables
from fantasy_hockey.db.models import Base

revision = "0001_intel_observations"
down_revision = None
branch_labels = None
depends_on = None

INTEL_TABLES = [
    "intel_managers",
    "intel_team_seasons",
    "intel_matchup_results",
    "intel_transactions",
    "intel_draft_picks",
    "intel_roster_snapshots",
    "intel_projection_snapshots",
]


def upgrade() -> None:
    """Create the seven observation tables from the model metadata.

    checkfirst keeps this idempotent with init_db()'s create_all — an existing
    installation that already ran create_all simply no-ops here.
    """
    bind = op.get_bind()
    tables = [Base.metadata.tables[name] for name in INTEL_TABLES]
    Base.metadata.create_all(bind=bind, tables=tables, checkfirst=True)


def downgrade() -> None:
    bind = op.get_bind()
    tables = [Base.metadata.tables[name] for name in INTEL_TABLES]
    Base.metadata.drop_all(bind=bind, tables=tables, checkfirst=True)
