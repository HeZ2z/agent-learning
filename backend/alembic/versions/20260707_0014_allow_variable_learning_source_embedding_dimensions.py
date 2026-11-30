"""allow variable learning source embedding dimensions

Revision ID: 20260707_0014
Revises: 20260706_0013
Create Date: 2026-07-07 00:30:00.000000
"""

from collections.abc import Sequence

from alembic import op


revision: str = "20260707_0014"
down_revision: str | Sequence[str] | None = "20260706_0013"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute(
        "ALTER TABLE learning_source_embeddings "
        "ALTER COLUMN embedding TYPE vector"
    )


def downgrade() -> None:
    op.execute(
        """
        DO $$
        BEGIN
            IF EXISTS (
                SELECT 1
                FROM learning_source_embeddings
                WHERE embedding IS NOT NULL
                  AND dimensions <> 1536
            ) THEN
                RAISE EXCEPTION
                    'Cannot downgrade learning_source_embeddings.embedding to vector(1536) while non-1536 embeddings exist.';
            END IF;
        END $$;
        """
    )
    op.execute(
        "ALTER TABLE learning_source_embeddings "
        "ALTER COLUMN embedding TYPE vector(1536)"
    )
