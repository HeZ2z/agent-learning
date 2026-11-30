"""placeholder: bridge revision for database state

Revision ID: dcf0bf953b7b
Revises: 2ad33966a0c8
Create Date: 2026-06-06 12:00:00.000000

This placeholder fills a gap between the existing migration tree
and the database state. It performs no schema changes.
"""

from collections.abc import Sequence

from alembic import op

revision: str = "dcf0bf953b7b"
down_revision: str | Sequence[str] | None = "2ad33966a0c8"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    pass


def downgrade() -> None:
    pass
