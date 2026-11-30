"""Learning source JSONL ingest tests."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

import pytest

from app.models.runtime import LearningSourceSegment
from app.services.learning_source_ingest import (
    LearningSourceIngestError,
    ingest_learning_source_jsonl,
)


class FakeSession:
    def __init__(self, existing: LearningSourceSegment | None = None) -> None:
        self.existing = existing
        self.added: list[LearningSourceSegment] = []
        self.committed = False
        self.flushed = False

    def scalar(self, statement: object) -> LearningSourceSegment | None:
        assert statement is not None
        return self.existing

    def add(self, segment: LearningSourceSegment) -> None:
        self.added.append(segment)

    def commit(self) -> None:
        self.committed = True

    def flush(self) -> None:
        self.flushed = True


def _content_hash(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _row(**overrides: Any) -> dict[str, Any]:
    text = overrides.pop("text", "线性表是一种有限序列，支持按位序访问。")
    row: dict[str, Any] = {
        "sourceType": "certified_material",
        "sourceKind": "certified_textbook",
        "sourceId": "CM/for-rag/2026-data-structure",
        "segmentId": "CM/for-rag/2026-data-structure#page:014:segment:0001",
        "title": "2026数据结构考研复习指导",
        "label": "2026数据结构考研复习指导 p.14",
        "module": "linear_list",
        "knowledgeNodeRefs": ["KB/linear_list/sequential_list_ops"],
        "pageStart": 14,
        "pageEnd": 14,
        "text": text,
        "charCount": len(text),
        "contentHash": _content_hash(text),
        "metadata": {
            "quality": "reviewed_ocr",
            "contentRole": "concept",
            "requiresImageContext": False,
        },
    }
    row.update(overrides)
    return row


def _write_jsonl(path: Path, *rows: dict[str, Any]) -> None:
    path.write_text(
        "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows),
        encoding="utf-8",
    )


def test_ingest_learning_source_jsonl_inserts_valid_segment(tmp_path: Path) -> None:
    jsonl_path = tmp_path / "segments.jsonl"
    row = _row()
    _write_jsonl(jsonl_path, row)
    db = FakeSession()

    report = ingest_learning_source_jsonl(db, jsonl_path)

    assert report.read_count == 1
    assert report.inserted_count == 1
    assert report.updated_count == 0
    assert report.unchanged_count == 0
    assert db.committed is True
    assert len(db.added) == 1
    segment = db.added[0]
    assert segment.segment_id == row["segmentId"]
    assert segment.source_kind == "certified_textbook"
    assert segment.knowledge_node_refs == ["KB/linear_list/sequential_list_ops"]
    assert segment.source_metadata["quality"] == "reviewed_ocr"


def test_ingest_learning_source_jsonl_reports_unchanged_existing_segment(
    tmp_path: Path,
) -> None:
    jsonl_path = tmp_path / "segments.jsonl"
    row = _row()
    _write_jsonl(jsonl_path, row)
    existing = LearningSourceSegment(
        segment_id=row["segmentId"],
        content_hash=row["contentHash"],
        source_type=row["sourceType"],
        source_kind=row["sourceKind"],
        source_id=row["sourceId"],
        title=row["title"],
        label=row["label"],
        module=row["module"],
        knowledge_node_refs=row["knowledgeNodeRefs"],
        page_start=row["pageStart"],
        page_end=row["pageEnd"],
        text=row["text"],
        char_count=row["charCount"],
        source_metadata=row["metadata"],
    )
    db = FakeSession(existing=existing)

    report = ingest_learning_source_jsonl(db, jsonl_path, commit=False)

    assert report.read_count == 1
    assert report.inserted_count == 0
    assert report.updated_count == 0
    assert report.unchanged_count == 1
    assert db.flushed is True
    assert db.committed is False
    assert db.added == []


def test_ingest_learning_source_jsonl_updates_existing_changed_segment(
    tmp_path: Path,
) -> None:
    jsonl_path = tmp_path / "segments.jsonl"
    row = _row(text="栈是只允许在一端进行插入和删除的线性表。")
    _write_jsonl(jsonl_path, row)
    existing = LearningSourceSegment(
        segment_id=row["segmentId"],
        content_hash="0" * 64,
        source_type="certified_material",
        source_kind="certified_textbook",
        source_id="old",
        title="old",
        label="old",
        module=None,
        knowledge_node_refs=[],
        page_start=None,
        page_end=None,
        text="old",
        char_count=3,
        source_metadata={},
    )
    db = FakeSession(existing=existing)

    report = ingest_learning_source_jsonl(db, jsonl_path)

    assert report.updated_count == 1
    assert report.inserted_count == 0
    assert existing.text == row["text"]
    assert existing.char_count == row["charCount"]
    assert existing.content_hash == row["contentHash"]
    assert existing.source_metadata["contentRole"] == "concept"


def test_ingest_learning_source_jsonl_updates_metadata_only_change(
    tmp_path: Path,
) -> None:
    jsonl_path = tmp_path / "segments.jsonl"
    row = _row(module="tree_binary_tree", metadata={"quality": "reviewed_ocr"})
    _write_jsonl(jsonl_path, row)
    existing = LearningSourceSegment(
        segment_id=row["segmentId"],
        content_hash=row["contentHash"],
        source_type=row["sourceType"],
        source_kind=row["sourceKind"],
        source_id=row["sourceId"],
        title=row["title"],
        label=row["label"],
        module="linear_list",
        knowledge_node_refs=row["knowledgeNodeRefs"],
        page_start=row["pageStart"],
        page_end=row["pageEnd"],
        text=row["text"],
        char_count=row["charCount"],
        source_metadata={"quality": "old"},
    )
    db = FakeSession(existing=existing)

    report = ingest_learning_source_jsonl(db, jsonl_path)

    assert report.updated_count == 1
    assert report.unchanged_count == 0
    assert existing.text == row["text"]
    assert existing.content_hash == row["contentHash"]
    assert existing.module == "tree_binary_tree"
    assert existing.source_metadata == {"quality": "reviewed_ocr"}


def test_ingest_learning_source_jsonl_rejects_char_count_mismatch(
    tmp_path: Path,
) -> None:
    jsonl_path = tmp_path / "segments.jsonl"
    _write_jsonl(jsonl_path, _row(charCount=1))

    with pytest.raises(LearningSourceIngestError, match="charCount"):
        ingest_learning_source_jsonl(FakeSession(), jsonl_path)


def test_ingest_learning_source_jsonl_rejects_content_hash_mismatch(
    tmp_path: Path,
) -> None:
    jsonl_path = tmp_path / "segments.jsonl"
    _write_jsonl(jsonl_path, _row(contentHash="0" * 64))

    with pytest.raises(LearningSourceIngestError, match="contentHash"):
        ingest_learning_source_jsonl(FakeSession(), jsonl_path)
