"""Ingest reviewed certified-material JSONL segments into the database."""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path


PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from app.db.session import session_factory
from app.services.learning_source_ingest import ingest_learning_source_jsonl


DEFAULT_JSONL = (
    PROJECT_ROOT
    / "course_fact_source"
    / "certified_materials"
    / "for_rag_segments.jsonl"
)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Ingest reviewed learning-source segment JSONL into PostgreSQL.",
    )
    parser.add_argument("--jsonl", type=Path, default=DEFAULT_JSONL)
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args(argv)

    if not args.jsonl.is_file():
        parser.error(f"JSONL file not found: {args.jsonl}")

    with session_factory() as db:
        report = ingest_learning_source_jsonl(db, args.jsonl, commit=not args.dry_run)
        if args.dry_run:
            db.rollback()

    print(
        json.dumps(
            {
                "jsonl": os.fspath(args.jsonl),
                "dryRun": args.dry_run,
                "readCount": report.read_count,
                "insertedCount": report.inserted_count,
                "updatedCount": report.updated_count,
                "unchangedCount": report.unchanged_count,
            },
            ensure_ascii=False,
            sort_keys=True,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
