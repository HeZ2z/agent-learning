"""add course_fact_node_id to learning_path_nodes

Revision ID: 81146927e252
Revises: 20260613_2339
Create Date: 2026-06-22 02:58:44.398462
"""

from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa


revision: str = '81146927e252'
down_revision: str | Sequence[str] | None = '20260613_2339'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column('learning_path_nodes', sa.Column('course_fact_node_id', sa.String(length=255), nullable=True, comment='Stable reference to the CourseFactNode.node_id for typed-anchor lookup'))


def downgrade() -> None:
    op.drop_column('learning_path_nodes', 'course_fact_node_id')
