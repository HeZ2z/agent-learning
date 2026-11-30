"""Add code_case value to resource_type enum.

Revision ID: 20260613_2339
Revises: 20260610_0011
Create Date: 2026-06-13 23:39
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = "20260613_2339"
down_revision: Union[str, None] = "20260610_0011"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.execute("ALTER TYPE resource_type ADD VALUE IF NOT EXISTS 'code_case'")


def downgrade() -> None:
    # PostgreSQL does not support removing a value from an enum.
    # Downgrade is a no-op.
    pass
