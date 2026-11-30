"""add code lab submission attempts and normalized snapshots

Revision ID: 20260525_0003
Revises: 20260522_0002
Create Date: 2026-05-25 00:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "20260525_0003"
down_revision: str | Sequence[str] | None = "20260522_0002"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

code_submission_input_mode = postgresql.ENUM(
    "function_definition",
    "function_body",
    "unknown",
    name="code_submission_input_mode",
    create_type=False,
)
code_submission_attempt_status = postgresql.ENUM(
    "accepted",
    "rejected",
    name="code_submission_attempt_status",
    create_type=False,
)
code_submission_rejection_code = postgresql.ENUM(
    "invalid_syntax",
    "wrong_function_name",
    "wrong_parameter_list",
    "unsupported_top_level_construct",
    "disallowed_import",
    "disallowed_call",
    "disallowed_name",
    "normalization_failed",
    "static_validation_failed",
    name="code_submission_rejection_code",
    create_type=False,
)


def upgrade() -> None:
    """Persist rejected attempts and accepted normalized submission snapshots."""
    bind = op.get_bind()
    code_submission_input_mode.create(bind, checkfirst=True)
    code_submission_attempt_status.create(bind, checkfirst=True)
    code_submission_rejection_code.create(bind, checkfirst=True)

    op.create_table(
        "code_lab_submission_attempts",
        sa.Column("learning_session_id", sa.UUID(), nullable=False),
        sa.Column("resource_item_id", sa.UUID(), nullable=False),
        sa.Column("raw_code", sa.Text(), nullable=False),
        sa.Column(
            "input_mode",
            code_submission_input_mode,
            nullable=False,
        ),
        sa.Column("normalizer_version", sa.String(length=64), nullable=False),
        sa.Column(
            "status",
            code_submission_attempt_status,
            nullable=False,
        ),
        sa.Column(
            "rejection_code",
            code_submission_rejection_code,
            nullable=True,
        ),
        sa.Column(
            "violations",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'[]'::jsonb"),
            nullable=False,
        ),
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(
            ["learning_session_id"],
            ["learning_sessions.id"],
            name=op.f("fk_code_lab_submission_attempts_learning_session_id_learning_sessions"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["resource_item_id"],
            ["resource_items.id"],
            name=op.f("fk_code_lab_submission_attempts_resource_item_id_resource_items"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_code_lab_submission_attempts")),
    )
    op.create_index(
        op.f("ix_code_lab_submission_attempts_learning_session_id"),
        "code_lab_submission_attempts",
        ["learning_session_id"],
    )
    op.create_index(
        op.f("ix_code_lab_submission_attempts_resource_item_id"),
        "code_lab_submission_attempts",
        ["resource_item_id"],
    )
    op.create_index(
        "ix_code_lab_submission_attempts_session_created",
        "code_lab_submission_attempts",
        ["learning_session_id", "created_at"],
    )

    op.add_column("code_lab_submissions", sa.Column("attempt_id", sa.UUID(), nullable=True))
    op.add_column("code_lab_submissions", sa.Column("normalized_code", sa.Text(), nullable=True))
    op.add_column(
        "code_lab_submissions",
        sa.Column("input_mode", code_submission_input_mode, nullable=True),
    )
    op.add_column(
        "code_lab_submissions",
        sa.Column("normalizer_version", sa.String(length=64), nullable=True),
    )

    op.execute(
        """
        DO $$
        BEGIN
            IF EXISTS (
                SELECT 1 FROM code_lab_submissions WHERE resource_item_id IS NULL
            ) THEN
                RAISE EXCEPTION
                    'Cannot migrate code_lab_submissions with NULL resource_item_id; clean orphan submissions before applying 20260525_0003.';
            END IF;
        END $$
        """
    )
    op.execute(
        """
        CREATE
        TEMPORARY TABLE code_lab_submission_attempt_backfill (
            submission_id UUID PRIMARY KEY,
            attempt_id UUID NOT NULL
        ) ON COMMIT DROP
        """
    )
    op.execute(
        """
        INSERT INTO code_lab_submission_attempt_backfill (submission_id, attempt_id)
        SELECT id, gen_random_uuid()
        FROM code_lab_submissions
        """
    )
    op.execute(
        """
        INSERT INTO code_lab_submission_attempts (id,
                                                  learning_session_id,
                                                  resource_item_id,
                                                  raw_code,
                                                  input_mode,
                                                  normalizer_version,
                                                  status,
                                                  violations,
                                                  created_at,
                                                  updated_at)
        SELECT backfill.attempt_id,
               submissions.learning_session_id,
               submissions.resource_item_id,
               submissions.raw_code,
               'unknown',
               'legacy_unversioned',
               'accepted',
               '[]'::jsonb, submissions.created_at,
               submissions.updated_at
        FROM code_lab_submissions AS submissions
                 JOIN code_lab_submission_attempt_backfill AS backfill
                      ON backfill.submission_id = submissions.id
        """
    )
    op.execute(
        """
        UPDATE code_lab_submissions AS submissions
        SET attempt_id         = backfill.attempt_id,
            normalized_code    = submissions.raw_code,
            input_mode         = 'unknown',
            normalizer_version = 'legacy_unversioned' FROM code_lab_submission_attempt_backfill AS backfill
        WHERE backfill.submission_id = submissions.id
        """
    )

    op.alter_column("code_lab_submissions", "attempt_id", nullable=False)
    op.alter_column("code_lab_submissions", "normalized_code", nullable=False)
    op.alter_column("code_lab_submissions", "input_mode", nullable=False)
    op.alter_column("code_lab_submissions", "normalizer_version", nullable=False)
    op.create_index(
        op.f("ix_code_lab_submissions_attempt_id"),
        "code_lab_submissions",
        ["attempt_id"],
    )
    op.create_unique_constraint(
        "uq_code_lab_submissions_attempt_id",
        "code_lab_submissions",
        ["attempt_id"],
    )
    op.create_foreign_key(
        op.f("fk_code_lab_submissions_attempt_id_code_lab_submission_attempts"),
        "code_lab_submissions",
        "code_lab_submission_attempts",
        ["attempt_id"],
        ["id"],
        ondelete="RESTRICT",
    )
    op.alter_column("code_lab_submission_attempts", "violations", server_default=None)


def downgrade() -> None:
    """Remove code-lab attempt audit records and normalized snapshot fields."""
    op.drop_constraint(
        op.f("fk_code_lab_submissions_attempt_id_code_lab_submission_attempts"),
        "code_lab_submissions",
        type_="foreignkey",
    )
    op.drop_constraint(
        "uq_code_lab_submissions_attempt_id",
        "code_lab_submissions",
        type_="unique",
    )
    op.drop_index(op.f("ix_code_lab_submissions_attempt_id"), table_name="code_lab_submissions")
    op.drop_column("code_lab_submissions", "normalizer_version")
    op.drop_column("code_lab_submissions", "input_mode")
    op.drop_column("code_lab_submissions", "normalized_code")
    op.drop_column("code_lab_submissions", "attempt_id")
    op.drop_index(
        "ix_code_lab_submission_attempts_session_created",
        table_name="code_lab_submission_attempts",
    )
    op.drop_index(
        op.f("ix_code_lab_submission_attempts_resource_item_id"),
        table_name="code_lab_submission_attempts",
    )
    op.drop_index(
        op.f("ix_code_lab_submission_attempts_learning_session_id"),
        table_name="code_lab_submission_attempts",
    )
    op.drop_table("code_lab_submission_attempts")

    bind = op.get_bind()
    code_submission_rejection_code.drop(bind, checkfirst=True)
    code_submission_attempt_status.drop(bind, checkfirst=True)
    code_submission_input_mode.drop(bind, checkfirst=True)
