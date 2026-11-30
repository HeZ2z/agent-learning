"""Embedding backfill for repository-managed learning source segments."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol

from openai import OpenAI
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.models.runtime import LearningSourceEmbedding, LearningSourceSegment


class LearningSourceEmbeddingError(RuntimeError):
    """Raised when learning source embedding generation cannot proceed."""


class EmbeddingClient(Protocol):
    def embed_texts(self, texts: list[str]) -> list[list[float]]:
        """Return one embedding per input text."""


class OpenAIEmbeddingClient:
    """OpenAI-compatible embedding client."""

    def __init__(
        self,
        *,
        api_key: str | None = None,
        base_url: str | None = None,
        model: str | None = None,
    ) -> None:
        key = api_key or settings.embedding_api_key
        if not key:
            raise LearningSourceEmbeddingError(
                "EMBEDDING_API_KEY must be set to generate embeddings"
            )
        self.model = model or settings.embedding_model
        self._client = OpenAI(
            api_key=key,
            base_url=_normalize_embedding_base_url(
                base_url or settings.embedding_base_url
            ),
        )

    def embed_texts(self, texts: list[str]) -> list[list[float]]:
        response = self._client.embeddings.create(model=self.model, input=texts)
        ordered = sorted(response.data, key=lambda item: item.index)
        return [list(item.embedding) for item in ordered]


def _normalize_embedding_base_url(base_url: str | None) -> str | None:
    if base_url is None:
        return None
    normalized = base_url.rstrip("/")
    if normalized.endswith("/embeddings"):
        return normalized[: -len("/embeddings")]
    return normalized


@dataclass(frozen=True)
class LearningSourceEmbeddingReport:
    scanned_count: int
    embedded_count: int
    skipped_count: int


def _batched(items: list[LearningSourceSegment], batch_size: int) -> list[list[LearningSourceSegment]]:
    return [items[index : index + batch_size] for index in range(0, len(items), batch_size)]


def _existing_embedding(
    db: Session,
    segment: LearningSourceSegment,
    *,
    provider: str,
    model: str,
) -> LearningSourceEmbedding | None:
    return db.scalar(
        select(LearningSourceEmbedding).where(
            LearningSourceEmbedding.source_segment_id == segment.id,
            LearningSourceEmbedding.provider == provider,
            LearningSourceEmbedding.model == model,
        )
    )


def _stored_dimensions_for_model(
    db: Session,
    *,
    provider: str,
    model: str,
) -> set[int]:
    return set(
        db.scalars(
            select(LearningSourceEmbedding.dimensions)
            .where(
                LearningSourceEmbedding.provider == provider,
                LearningSourceEmbedding.model == model,
            )
            .distinct()
        )
    )


def backfill_learning_source_embeddings(
    db: Session,
    client: EmbeddingClient,
    *,
    provider: str,
    model: str,
    dimensions: int | None = None,
    batch_size: int = 32,
    limit: int | None = None,
    source_kind: str | None = None,
    commit: bool = True,
) -> LearningSourceEmbeddingReport:
    """Generate missing or stale embeddings for learning source segments."""

    if batch_size <= 0:
        raise LearningSourceEmbeddingError("batch_size must be greater than 0")
    if dimensions is not None and dimensions <= 0:
        raise LearningSourceEmbeddingError("dimensions must be greater than 0")
    if limit is not None and limit <= 0:
        raise LearningSourceEmbeddingError("limit must be greater than 0")

    stored_dimensions = _stored_dimensions_for_model(db, provider=provider, model=model)
    if len(stored_dimensions) > 1:
        raise LearningSourceEmbeddingError(
            f"provider/model {provider}/{model} already has mixed dimensions: "
            f"{sorted(stored_dimensions)}"
        )
    expected_dimensions = dimensions
    if expected_dimensions is None and stored_dimensions:
        expected_dimensions = next(iter(stored_dimensions))
    if (
        dimensions is not None
        and stored_dimensions
        and dimensions not in stored_dimensions
    ):
        raise LearningSourceEmbeddingError(
            f"provider/model {provider}/{model} already uses "
            f"{next(iter(stored_dimensions))} dimensions; requested {dimensions}"
        )

    statement = select(LearningSourceSegment).order_by(LearningSourceSegment.segment_id)
    if source_kind:
        statement = statement.where(LearningSourceSegment.source_kind == source_kind)
    if limit is not None:
        statement = statement.limit(limit)

    segments = list(db.scalars(statement))
    candidates: list[tuple[LearningSourceSegment, LearningSourceEmbedding | None]] = []
    skipped_count = 0

    for segment in segments:
        existing = _existing_embedding(db, segment, provider=provider, model=model)
        if (
            existing is not None
            and existing.status == "ready"
            and existing.content_hash == segment.content_hash
            and (
                expected_dimensions is None
                or existing.dimensions == expected_dimensions
            )
        ):
            skipped_count += 1
            continue
        candidates.append((segment, existing))

    for batch in _batched([segment for segment, _existing in candidates], batch_size):
        vectors = client.embed_texts([segment.text for segment in batch])
        if len(vectors) != len(batch):
            raise LearningSourceEmbeddingError(
                f"embedding provider returned {len(vectors)} vectors for {len(batch)} texts"
            )

        existing_by_segment_id = {
            segment.id: existing for segment, existing in candidates if segment in batch
        }
        for segment, vector in zip(batch, vectors, strict=True):
            actual_dimensions = len(vector)
            if expected_dimensions is None:
                expected_dimensions = actual_dimensions
            if actual_dimensions != expected_dimensions:
                raise LearningSourceEmbeddingError(
                    f"embedding for {segment.segment_id} has {actual_dimensions} dimensions; "
                    f"expected {expected_dimensions}"
                )
            embedding = existing_by_segment_id[segment.id]
            if embedding is None:
                embedding = LearningSourceEmbedding(
                    source_segment=segment,
                    provider=provider,
                    model=model,
                    dimensions=actual_dimensions,
                    embedding=vector,
                    content_hash=segment.content_hash,
                    status="ready",
                    error="",
                )
                db.add(embedding)
                continue

            embedding.dimensions = actual_dimensions
            embedding.embedding = vector
            embedding.content_hash = segment.content_hash
            embedding.status = "ready"
            embedding.error = ""

    if commit:
        db.commit()
    else:
        db.flush()

    return LearningSourceEmbeddingReport(
        scanned_count=len(segments),
        embedded_count=len(candidates),
        skipped_count=skipped_count,
    )
