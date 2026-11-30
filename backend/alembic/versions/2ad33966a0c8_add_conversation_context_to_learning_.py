"""add conversation_context to learning_sessions

Revision ID: 2ad33966a0c8
Revises: 20260529_0007
Create Date: 2026-05-28 12:58:16.878255
"""

from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision: str = '2ad33966a0c8'
down_revision: str | Sequence[str] | None = '20260529_0007'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Add conversation_context JSONB column to learning_sessions.

    Uses a server_default so existing rows get an empty object, satisfying
    the NOT NULL constraint at the time the column is added.
    """
    op.add_column(
        'learning_sessions',
        sa.Column(
            'conversation_context',
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
    )


def downgrade() -> None:
    """Remove conversation_context column from learning_sessions."""
    op.drop_column('learning_sessions', 'conversation_context')
