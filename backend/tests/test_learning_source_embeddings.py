"""Learning source embedding backfill tests."""

from __future__ import annotations

from uuid import uuid4

import pytest

from app.models.runtime import LearningSourceEmbedding, LearningSourceSegment
from app.services.learning_source_embeddings import (
    LearningSourceEmbeddingError,
    _normalize_embedding_base_url,
    backfill_learning_source_embeddings,
)


class FakeEmbeddingClient:
    def __init__(self, vectors: list[list[float]]) -> None:
        self.vectors = vectors
        self.calls: list[list[str]] = []

    def embed_texts(self, texts: list[str]) -> list[list[float]]:
        self.calls.append(texts)
        return self.vectors[: len(texts)]


class FakeSession:
    def __init__(
        self,
        segments: list[LearningSourceSegment],
        embeddings: dict[object, LearningSourceEmbedding] | None = None,
    ) -> None:
        self.segments = segments
        self.embeddings = embeddings or {}
        self.added: list[LearningSourceEmbedding] = []
        self.committed = False
        self.flushed = False

    def scalars(self, statement: object) -> list[LearningSourceSegment] | list[int]:
        assert statement is not None
        if "learning_source_embeddings.dimensions" in str(statement):
            return sorted({embedding.dimensions for embedding in self.embeddings.values()})
        return self.segments

    def scalar(self, statement: object) -> LearningSourceEmbedding | None:
        statement_text = str(statement)
        for segment in self.segments:
            if str(segment.id) in statement_text or len(self.segments) == 1:
                return self.embeddings.get(segment.id)
        return None

    def add(self, embedding: LearningSourceEmbedding) -> None:
        self.added.append(embedding)

    def commit(self) -> None:
        self.committed = True

    def flush(self) -> None:
        self.flushed = True


def _segment(
    *,
    text: str = "线性表是一种有限序列。",
    content_hash: str = "a" * 64,
) -> LearningSourceSegment:
    return LearningSourceSegment(
        id=uuid4(),
        source_type="certified_material",
        source_kind="certified_textbook",
        source_id="CM/for-rag/2026-data-structure",
        segment_id=f"CM/for-rag/2026-data-structure#{uuid4()}",
        title="2026数据结构考研复习指导",
        label="2026数据结构考研复习指导 p.14",
        module="linear_list",
        knowledge_node_refs=["KB/linear_list/sequential_list_ops"],
        page_start=14,
        page_end=14,
        text=text,
        char_count=len(text),
        content_hash=content_hash,
        source_metadata={"quality": "reviewed_ocr"},
    )


def test_backfill_learning_source_embeddings_creates_missing_embedding() -> None:
    segment = _segment()
    db = FakeSession([segment])
    client = FakeEmbeddingClient([[0.1, 0.2, 0.3]])

    report = backfill_learning_source_embeddings(
        db,
        client,
        provider="openai",
        model="test-embedding",
    )

    assert report.scanned_count == 1
    assert report.embedded_count == 1
    assert report.skipped_count == 0
    assert client.calls == [[segment.text]]
    assert db.committed is True
    assert len(db.added) == 1
    embedding = db.added[0]
    assert embedding.source_segment is segment
    assert embedding.dimensions == 3
    assert embedding.embedding == [0.1, 0.2, 0.3]
    assert embedding.content_hash == segment.content_hash
    assert embedding.status == "ready"


def test_backfill_learning_source_embeddings_skips_current_ready_embedding() -> None:
    segment = _segment()
    existing = LearningSourceEmbedding(
        source_segment_id=segment.id,
        provider="openai",
        model="test-embedding",
        dimensions=3,
        embedding=[0.1, 0.2, 0.3],
        content_hash=segment.content_hash,
        status="ready",
        error="",
    )
    db = FakeSession([segment], {segment.id: existing})
    client = FakeEmbeddingClient([[0.9, 0.8, 0.7]])

    report = backfill_learning_source_embeddings(
        db,
        client,
        provider="openai",
        model="test-embedding",
        dimensions=3,
        commit=False,
    )

    assert report.scanned_count == 1
    assert report.embedded_count == 0
    assert report.skipped_count == 1
    assert client.calls == []
    assert db.flushed is True
    assert db.added == []


def test_backfill_learning_source_embeddings_updates_stale_embedding() -> None:
    segment = _segment(content_hash="b" * 64)
    existing = LearningSourceEmbedding(
        source_segment_id=segment.id,
        provider="openai",
        model="test-embedding",
        dimensions=3,
        embedding=[0.1, 0.2, 0.3],
        content_hash="a" * 64,
        status="ready",
        error="",
    )
    db = FakeSession([segment], {segment.id: existing})
    client = FakeEmbeddingClient([[0.4, 0.5, 0.6]])

    report = backfill_learning_source_embeddings(
        db,
        client,
        provider="openai",
        model="test-embedding",
        dimensions=3,
    )

    assert report.embedded_count == 1
    assert db.added == []
    assert existing.embedding == [0.4, 0.5, 0.6]
    assert existing.content_hash == segment.content_hash
    assert existing.status == "ready"


def test_backfill_learning_source_embeddings_rejects_wrong_dimensions() -> None:
    segment = _segment()
    db = FakeSession([segment])
    client = FakeEmbeddingClient([[0.1, 0.2]])

    with pytest.raises(LearningSourceEmbeddingError, match="dimensions"):
        backfill_learning_source_embeddings(
            db,
            client,
            provider="openai",
            model="test-embedding",
            dimensions=3,
        )


def test_backfill_learning_source_embeddings_rejects_provider_model_dimension_drift() -> None:
    segment = _segment(content_hash="b" * 64)
    existing = LearningSourceEmbedding(
        source_segment_id=segment.id,
        provider="openai",
        model="test-embedding",
        dimensions=3,
        embedding=[0.1, 0.2, 0.3],
        content_hash="a" * 64,
        status="ready",
        error="",
    )
    db = FakeSession([segment], {segment.id: existing})
    client = FakeEmbeddingClient([[0.4, 0.5]])

    with pytest.raises(LearningSourceEmbeddingError, match="expected 3"):
        backfill_learning_source_embeddings(
            db,
            client,
            provider="openai",
            model="test-embedding",
        )


def test_normalize_embedding_base_url_accepts_endpoint_url() -> None:
    assert (
        _normalize_embedding_base_url("https://example.com/v2/embeddings")
        == "https://example.com/v2"
    )
    assert _normalize_embedding_base_url("https://example.com/v1/") == "https://example.com/v1"
