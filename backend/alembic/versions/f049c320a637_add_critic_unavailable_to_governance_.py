"""add critic_unavailable to governance review status check constraint

Revision ID: f049c320a637
Revises: 20260717_0020
Create Date: 2026-07-18 10:17:12.175323
"""

from collections.abc import Sequence

from alembic import op


revision: str = 'f049c320a637'
down_revision: str | Sequence[str] | None = '20260717_0020'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # Drop the old check constraint on governance_reviews.status
    op.drop_constraint(
        "ck_governance_review_status_valid",
        "governance_reviews",
        type_="check",
    )
    # Re-create with 'critic_unavailable' added to the allowed values
    op.create_check_constraint(
        "ck_governance_review_status_valid",
        "governance_reviews",
        "status IN ('pending', 'evaluating', 'passed', 'revision_required', "
        "'council_pending', 'blocked', 'unavailable', 'critic_unavailable')",
    )


def downgrade() -> None:
    # Restore the original constraint without 'critic_unavailable'
    op.drop_constraint(
        "ck_governance_review_status_valid",
        "governance_reviews",
        type_="check",
    )
    op.create_check_constraint(
        "ck_governance_review_status_valid",
        "governance_reviews",
        "status IN ('pending', 'evaluating', 'passed', 'revision_required', "
        "'council_pending', 'blocked', 'unavailable')",
    )
