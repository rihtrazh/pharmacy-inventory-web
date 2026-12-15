"""receipt_document_kind_guard

Revision ID: 270a2109e296
Revises: 4aa115a2f0d8
Create Date: 2026-12-10 18:18:48.317291+00:00

"""

from collections.abc import Sequence

# revision identifiers, used by Alembic.
revision: str = "270a2109e296"
down_revision: str | Sequence[str] | None = "4aa115a2f0d8"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Record the completed fix; document-kind validation needs no schema changes."""
    pass


def downgrade() -> None:
    """Restore the previous release checkpoint; no schema or data changes."""
    pass
