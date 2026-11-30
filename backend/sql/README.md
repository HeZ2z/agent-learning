# SQL Snapshots

This directory contains reviewable SQL snapshots rendered from Alembic migrations.

The source of truth remains the Alembic revision files under `alembic/versions/`.
Use these SQL files when you need to inspect or manually apply the schema for a
specific migration head in a PostgreSQL environment.

Regenerate the current head snapshot with:

```bash
uv run alembic upgrade head --sql
```

Current snapshot:

- `alembic_head_20260528_0006.sql`: rendered from `20260517_0001` through `20260528_0006`.

Historical snapshots:

- `alembic_head_20260526_0004.sql`: rendered from `20260517_0001` through `20260526_0004`.
- `alembic_head_20260525_0003.sql`: rendered from `20260517_0001` through `20260525_0003`.
- `alembic_head_20260522_0002.sql`: rendered from `20260517_0001` through `20260522_0002`.
