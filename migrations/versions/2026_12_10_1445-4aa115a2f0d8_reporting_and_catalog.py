"""reporting_and_catalog

Revision ID: 4aa115a2f0d8
Revises: 6f7be89c8670
Create Date: 2026-12-10 14:45:09.037401+00:00

"""

from collections.abc import Sequence

# revision identifiers, used by Alembic.
revision: str = "4aa115a2f0d8"
down_revision: str | Sequence[str] | None = "6f7be89c8670"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade schema."""
    # Release checkpoint requested for each completed step.
    # Reports and catalog commands reuse existing tables; no schema or data changes.
    pass


def downgrade() -> None:
    """Downgrade schema."""
    # Release checkpoint requested for each completed step.
    # Reports and catalog commands reuse existing tables; no schema or data changes.
    pass
