"""Current-node anchored retrieval over approved learning source segments."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any
from uuid import UUID

import math

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.runtime import LearningPathNode, LearningSourceSegment
from app.models.runtime import LearningSourceEmbedding
from app.services.course_fact_loader import get_course_fact_loader
from app.services.learning_source_embeddings import OpenAIEmbeddingClient, LearningSourceEmbeddingError


class VectorRetrievalError(ValueError):
    """Raised when retrieval cannot produce trusted citations."""


@dataclass(frozen=True)
class RetrievalCitation:
    citation_id: str
    source_type: str
    source_ref: str
    knowledge_node_id: str
    display_label: str
    snippet: str
    scope: str
    score: float | None = None

    def to_studio_citation(self) -> dict[str, Any]:
        return {
            "citationId": self.citation_id,
            "sourceType": self.source_type,
            "sourceRef": self.source_ref,
            "label": self.display_label,
            "snippet": self.snippet,
            "locator": {
                "kind": "segment",
                "sourceId": self.knowledge_node_id,
                "segmentId": self.source_ref,
            },
        }


def get_allowed_knowledge_refs(
    db: Session,
    learning_path_node_id: UUID,
    *,
    allow_one_hop: bool = True,
    max_one_hop_nodes: int = 5,
) -> dict[str, str]:
    """Return allowed knowledge refs mapped to retrieval scope."""
    node = db.get(LearningPathNode, learning_path_node_id)
    if node is None:
        raise VectorRetrievalError("learning path node not found")

    allowed: dict[str, str] = {
        str(ref): "current_node" for ref in (node.knowledge_node_refs or [])
    }
    if not allow_one_hop or not node.course_fact_node_id:
        return allowed

    try:
        loader = get_course_fact_loader()
    except Exception:
        return allowed

    current_fact = loader.get_node(node.course_fact_node_id)
    if current_fact is None:
        return allowed

    one_hop_node_ids: list[str] = list(current_fact.prerequisite_node_ids)
    same_module_nodes = loader.get_nodes_by_module(current_fact.module)
    one_hop_node_ids.extend(
        fact.node_id for fact in same_module_nodes if fact.node_id != current_fact.node_id
    )

    added = 0
    for fact_id in one_hop_node_ids:
        if added >= max_one_hop_nodes:
            break
        fact = loader.get_node(fact_id)
        if fact is None:
            continue
        for ref in fact.knowledge_node_refs:
            if ref not in allowed:
                allowed[ref] = "one_hop"
        added += 1
    return allowed


def retrieve_learning_source_citations(
    db: Session,
    learning_path_node_id: UUID,
    *,
    query_text: str = "",
    top_k: int = 5,
    allow_one_hop: bool = True,
) -> list[RetrievalCitation]:
    """Retrieve trusted citations within the current node's allowed refs."""
    allowed_refs = get_allowed_knowledge_refs(
        db,
        learning_path_node_id,
        allow_one_hop=allow_one_hop,
    )
    if not allowed_refs:
        raise VectorRetrievalError("current node has no allowed knowledge refs")

    embedding_ranked = _retrieve_with_embeddings(
        db,
        allowed_refs,
        query_text=query_text,
        top_k=top_k,
    )
    if embedding_ranked:
        return embedding_ranked

    return _retrieve_allowed_segments_fallback(db, allowed_refs, top_k=top_k)


def _retrieve_with_embeddings(
    db: Session,
    allowed_refs: dict[str, str],
    *,
    query_text: str,
    top_k: int,
) -> list[RetrievalCitation]:
    if not query_text.strip():
        return []
    try:
        query_vector = OpenAIEmbeddingClient().embed_texts([query_text.strip()])[0]
    except (LearningSourceEmbeddingError, Exception):
        return []

    rows = db.execute(
        select(LearningSourceSegment, LearningSourceEmbedding)
        .join(LearningSourceEmbedding, LearningSourceEmbedding.source_segment_id == LearningSourceSegment.id)
        .where(LearningSourceEmbedding.status == "ready")
        .order_by(LearningSourceSegment.segment_id)
    ).all()

    scored: list[tuple[float, LearningSourceSegment, str]] = []
    for segment, embedding in rows:
        matching_ref = next((ref for ref in (segment.knowledge_node_refs or []) if ref in allowed_refs), None)
        if matching_ref is None or not embedding.embedding:
            continue
        score = _cosine_similarity(query_vector, list(embedding.embedding))
        scored.append((score, segment, matching_ref))
    scored.sort(key=lambda row: row[0], reverse=True)
    citations = [
        _build_citation(index + 1, segment, matching_ref, allowed_refs.get(matching_ref, "current_node"), score)
        for index, (score, segment, matching_ref) in enumerate(scored[:top_k])
    ]
    return citations


def _retrieve_allowed_segments_fallback(
    db: Session,
    allowed_refs: dict[str, str],
    *,
    top_k: int,
) -> list[RetrievalCitation]:

    candidate_rows = (
        db.scalars(
            select(LearningSourceSegment)
            .order_by(LearningSourceSegment.segment_id)
            .limit(max(top_k * 10, 50))
        ).all()
    )
    citations: list[RetrievalCitation] = []
    for segment in candidate_rows:
        matching_ref = next((ref for ref in (segment.knowledge_node_refs or []) if ref in allowed_refs), None)
        if matching_ref is None:
            continue
        idx = len(citations) + 1
        citations.append(_build_citation(idx, segment, matching_ref, allowed_refs.get(matching_ref, "current_node"), None))
        if len(citations) >= top_k:
            break
    if not citations:
        raise VectorRetrievalError("no trusted learning source citations found")
    return citations


def _build_citation(
    index: int,
    segment: LearningSourceSegment,
    matching_ref: str,
    scope: str,
    score: float | None,
) -> RetrievalCitation:
    return RetrievalCitation(
        citation_id=f"c{index}",
        source_type="knowledge_segment",
        source_ref=segment.segment_id,
        knowledge_node_id=matching_ref,
        display_label=segment.label or segment.segment_id,
        snippet=_snippet(segment.text),
        scope=scope,
        score=score,
    )


def _cosine_similarity(left: list[float], right: list[float]) -> float:
    if not left or not right or len(left) != len(right):
        return 0.0
    dot = sum(a * b for a, b in zip(left, right, strict=True))
    left_norm = math.sqrt(sum(a * a for a in left))
    right_norm = math.sqrt(sum(b * b for b in right))
    if left_norm == 0 or right_norm == 0:
        return 0.0
    return dot / (left_norm * right_norm)


def _snippet(text: str, limit: int = 240) -> str:
    compact = " ".join((text or "").split())
    if len(compact) <= limit:
        return compact
    return compact[: limit - 1] + "…"
