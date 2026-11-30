"""Ingest repository-managed certified-material segments into PostgreSQL."""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.runtime import LearningSourceSegment


class LearningSourceIngestError(ValueError):
    """Raised when a segment JSONL row is invalid."""


@dataclass(frozen=True)
class LearningSourceIngestReport:
    read_count: int
    inserted_count: int
    updated_count: int
    unchanged_count: int


def _content_hash(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _require_str(row: dict[str, Any], field: str) -> str:
    value = row.get(field)
    if not isinstance(value, str) or not value:
        raise LearningSourceIngestError(f"{field} must be a non-empty string")
    return value


def _validate_row(row: dict[str, Any], line_number: int) -> None:
    try:
        text = _require_str(row, "text")
        _require_str(row, "sourceType")
        _require_str(row, "sourceKind")
        _require_str(row, "sourceId")
        _require_str(row, "segmentId")
        _require_str(row, "title")
        _require_str(row, "label")
        _require_str(row, "contentHash")
    except LearningSourceIngestError as exc:
        raise LearningSourceIngestError(f"line {line_number}: {exc}") from exc

    if row.get("charCount") != len(text):
        raise LearningSourceIngestError(
            f"line {line_number}: charCount does not match text length"
        )
    if row.get("contentHash") != _content_hash(text):
        raise LearningSourceIngestError(
            f"line {line_number}: contentHash does not match text"
        )
    if not isinstance(row.get("knowledgeNodeRefs"), list):
        raise LearningSourceIngestError(
            f"line {line_number}: knowledgeNodeRefs must be a list"
        )
    if not isinstance(row.get("metadata"), dict):
        raise LearningSourceIngestError(f"line {line_number}: metadata must be an object")


def _apply_row(segment: LearningSourceSegment, row: dict[str, Any]) -> None:
    segment.source_type = row["sourceType"]
    segment.source_kind = row["sourceKind"]
    segment.source_id = row["sourceId"]
    segment.segment_id = row["segmentId"]
    segment.title = row["title"]
    segment.label = row["label"]
    segment.module = row.get("module")
    segment.knowledge_node_refs = list(row["knowledgeNodeRefs"])
    segment.page_start = row.get("pageStart")
    segment.page_end = row.get("pageEnd")
    segment.text = row["text"]
    segment.char_count = row["charCount"]
    segment.content_hash = row["contentHash"]
    segment.source_metadata = dict(row["metadata"])


def _matches_row(segment: LearningSourceSegment, row: dict[str, Any]) -> bool:
    return (
        segment.source_type == row["sourceType"]
        and segment.source_kind == row["sourceKind"]
        and segment.source_id == row["sourceId"]
        and segment.segment_id == row["segmentId"]
        and segment.title == row["title"]
        and segment.label == row["label"]
        and segment.module == row.get("module")
        and segment.knowledge_node_refs == list(row["knowledgeNodeRefs"])
        and segment.page_start == row.get("pageStart")
        and segment.page_end == row.get("pageEnd")
        and segment.text == row["text"]
        and segment.char_count == row["charCount"]
        and segment.content_hash == row["contentHash"]
        and segment.source_metadata == dict(row["metadata"])
    )


def ingest_learning_source_jsonl(
    db: Session,
    jsonl_path: Path,
    *,
    commit: bool = True,
) -> LearningSourceIngestReport:
    """Upsert learning source segments from a JSONL file by stable segmentId."""

    read_count = 0
    inserted_count = 0
    updated_count = 0
    unchanged_count = 0

    with jsonl_path.open(encoding="utf-8") as f:
        for line_number, line in enumerate(f, start=1):
            stripped = line.strip()
            if not stripped:
                continue
            read_count += 1
            row = json.loads(stripped)
            if not isinstance(row, dict):
                raise LearningSourceIngestError(
                    f"line {line_number}: JSON value must be an object"
                )
            _validate_row(row, line_number)

            segment = db.scalar(
                select(LearningSourceSegment).where(
                    LearningSourceSegment.segment_id == row["segmentId"]
                )
            )
            if segment is None:
                segment = LearningSourceSegment(
                    source_type=row["sourceType"],
                    source_kind=row["sourceKind"],
                    source_id=row["sourceId"],
                    segment_id=row["segmentId"],
                    title=row["title"],
                    label=row["label"],
                    module=row.get("module"),
                    knowledge_node_refs=list(row["knowledgeNodeRefs"]),
                    page_start=row.get("pageStart"),
                    page_end=row.get("pageEnd"),
                    text=row["text"],
                    char_count=row["charCount"],
                    content_hash=row["contentHash"],
                    source_metadata=dict(row["metadata"]),
                )
                db.add(segment)
                inserted_count += 1
                continue

            if _matches_row(segment, row):
                unchanged_count += 1
                continue

            _apply_row(segment, row)
            updated_count += 1

    if commit:
        db.commit()
    else:
        db.flush()

    return LearningSourceIngestReport(
        read_count=read_count,
        inserted_count=inserted_count,
        updated_count=updated_count,
        unchanged_count=unchanged_count,
    )
