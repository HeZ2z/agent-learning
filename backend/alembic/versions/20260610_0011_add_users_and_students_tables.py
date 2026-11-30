"""ensure users table with name unique and pin_digest nullable

Revision ID: 20260610_0011
Revises: 20260609_0010
Create Date: 2026-06-10 00:00:00.000000

Changes:
- Create users table (name unique, pin_digest nullable) if absent
- Create students table (1:1 FK to users) if absent
- If tables already exist: drop old uq_users_name_pin_digest,
  add uq_users_name, alter pin_digest to nullable

Safety: detects duplicate names after ensuring the table exists
and refuses to proceed with a clear error message.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import context, op

revision: str = "20260610_0011"
down_revision: str | Sequence[str] | None = "20260609_0010"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # ── Create users table if absent (must come first) ────────────────
    op.execute(sa.text(
        "CREATE TABLE IF NOT EXISTS users ("
        "  id UUID PRIMARY KEY DEFAULT gen_random_uuid(),"
        "  name VARCHAR(128) NOT NULL,"
        "  pin_digest VARCHAR(128) NULL DEFAULT '',"
        "  created_at TIMESTAMPTZ NOT NULL DEFAULT now(),"
        "  updated_at TIMESTAMPTZ NOT NULL DEFAULT now()"
        ")"
    ))

    # ── Guard: detect duplicate names in existing data ────────────────
    # Must run AFTER CREATE TABLE so the table is guaranteed to exist,
    # both on fresh installs and on databases that already had it.
    if not context.is_offline_mode():
        conn = op.get_bind()
        dupes = conn.execute(
            sa.text(
                "SELECT name, COUNT(*) AS cnt FROM users "
                "GROUP BY name HAVING COUNT(*) > 1"
            )
        ).fetchall()
        if dupes:
            names = ", ".join(row[0] for row in dupes)
            raise RuntimeError(
                f"Cannot apply unique constraint on users.name: "
                f"duplicate names found ({names}). "
                "Resolve duplicates manually before upgrading."
            )

    # ── Apply uniqueness (index form — matches ORM UniqueConstraint) ──
    op.execute(sa.text(
        "CREATE UNIQUE INDEX IF NOT EXISTS uq_users_name ON users (name)"
    ))
    op.execute(sa.text(
        "CREATE INDEX IF NOT EXISTS ix_users_name ON users (name)"
    ))

    # ── Migrate existing users table: drop old composite constraint ──
    op.execute(sa.text(
        "ALTER TABLE users DROP CONSTRAINT IF EXISTS uq_users_name_pin_digest"
    ))

    # ── Make pin_digest nullable ──────────────────────────────────────
    op.execute(sa.text(
        "ALTER TABLE users ALTER COLUMN pin_digest DROP NOT NULL"
    ))
    op.execute(sa.text(
        "ALTER TABLE users ALTER COLUMN pin_digest SET DEFAULT ''"
    ))

    # ── Create students table if absent ───────────────────────────────
    op.execute(sa.text(
        "CREATE TABLE IF NOT EXISTS students ("
        "  id UUID PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,"
        "  created_at TIMESTAMPTZ NOT NULL DEFAULT now(),"
        "  updated_at TIMESTAMPTZ NOT NULL DEFAULT now()"
        ")"
    ))


def downgrade() -> None:
    """Revert constraint and column changes only.

    Does NOT drop tables — the tables may pre-date this migration.
    Downgrading a constraint adjustment must not destroy data.
    """
    # 1. Restore pin_digest NOT NULL (fills NULLs with '')
    op.execute(sa.text(
        "UPDATE users SET pin_digest = '' WHERE pin_digest IS NULL"
    ))
    op.execute(sa.text(
        "ALTER TABLE users ALTER COLUMN pin_digest SET NOT NULL"
    ))
    op.execute(sa.text(
        "ALTER TABLE users ALTER COLUMN pin_digest DROP DEFAULT"
    ))

    # 2. Remove the new unique index (created as index, dropped as index)
    op.execute(sa.text(
        "DROP INDEX IF EXISTS uq_users_name"
    ))

    # 3. Restore old composite unique constraint
    op.execute(sa.text(
        "ALTER TABLE users ADD CONSTRAINT uq_users_name_pin_digest "
        "UNIQUE (name, pin_digest)"
    ))
