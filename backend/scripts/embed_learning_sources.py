"""Generate embeddings for reviewed learning source segments."""

from __future__ import annotations

import argparse
import json
import os
import sys

from pathlib import Path


PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from app.core.config import settings
from app.db.session import session_factory
from app.services.learning_source_embeddings import (
    OpenAIEmbeddingClient,
    backfill_learning_source_embeddings,
)
from app.services.learning_source_ingest import ingest_learning_source_jsonl


DEFAULT_JSONL = (
    PROJECT_ROOT
    / "course_fact_source"
    / "certified_materials"
    / "for_rag_segments.jsonl"
)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Ingest reviewed learning-source JSONL and generate embeddings.",
    )
    parser.add_argument("--jsonl", type=Path, default=DEFAULT_JSONL)
    parser.add_argument("--provider", default="openai")
    parser.add_argument("--model", default=settings.embedding_model)
    parser.add_argument(
        "--dimensions",
        type=int,
        help="Expected embedding dimensions. Omit to accept provider-returned dimensions.",
    )
    parser.add_argument("--batch-size", type=int, default=32)
    parser.add_argument("--limit", type=int)
    parser.add_argument("--source-kind")
    parser.add_argument("--skip-ingest", action="store_true")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args(argv)

    if not args.jsonl.is_file():
        parser.error(f"JSONL file not found: {args.jsonl}")

    client = OpenAIEmbeddingClient(model=args.model)
    with session_factory() as db:
        ingest_report = None
        if not args.skip_ingest:
            ingest_report = ingest_learning_source_jsonl(
                db,
                args.jsonl,
                commit=False,
            )
        embedding_report = backfill_learning_source_embeddings(
            db,
            client,
            provider=args.provider,
            model=args.model,
            dimensions=args.dimensions,
            batch_size=args.batch_size,
            limit=args.limit,
            source_kind=args.source_kind,
            commit=False,
        )
        if args.dry_run:
            db.rollback()
        else:
            db.commit()

    print(
        json.dumps(
            {
                "jsonl": os.fspath(args.jsonl),
                "dryRun": args.dry_run,
                "provider": args.provider,
                "model": args.model,
                "dimensions": args.dimensions,
                "sourceKind": args.source_kind,
                "ingest": None
                if ingest_report is None
                else {
                    "readCount": ingest_report.read_count,
                    "insertedCount": ingest_report.inserted_count,
                    "updatedCount": ingest_report.updated_count,
                    "unchangedCount": ingest_report.unchanged_count,
                },
                "embedding": {
                    "scannedCount": embedding_report.scanned_count,
                    "embeddedCount": embedding_report.embedded_count,
                    "skippedCount": embedding_report.skipped_count,
                },
            },
            ensure_ascii=False,
            sort_keys=True,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
