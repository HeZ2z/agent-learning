"""Knowledge source loader — reads knowledge node source YAML files at startup.

Loads, validates, and holds knowledge source definitions keyed by
knowledge_node_id for runtime lookup during resource generation.
"""

from __future__ import annotations

import glob
import logging
import os
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

logger = logging.getLogger(__name__)


# ── Data models ──────────────────────────────────────────────────────

class KnowledgeSegment(BaseModel):
    """知识库来源分段"""

    segment_id: str = Field(alias="segmentId")
    label: str
    text: str

    model_config = ConfigDict(populate_by_name=True)


class KnowledgeSourceDefinition(BaseModel):
    """知识库来源定义"""

    knowledge_node_id: str = Field(alias="knowledgeNodeId")
    title: str
    source_kind: str = Field(alias="sourceKind")
    segments: list[KnowledgeSegment]

    model_config = ConfigDict(populate_by_name=True)


# ── Loader ───────────────────────────────────────────────────────────

class KnowledgeSourceLoader:
    """Loads and validates knowledge source definitions from YAML files.

    Scans ``course_fact_source/knowledge_nodes/**/*.yaml`` recursively,
    validates each file, and holds all sources for runtime lookup.
    """

    def __init__(
        self,
        course_fact_dir: str,
        course_fact_loader: Any | None = None,
    ) -> None:
        self._sources: dict[str, KnowledgeSourceDefinition] = {}
        self._segments: dict[str, KnowledgeSegment] = {}
        self._course_fact_loader: Any = course_fact_loader
        self._load_all(course_fact_dir)

    # ── Public API ──────────────────────────────────────────────────

    def get_source(self, knowledge_node_id: str) -> KnowledgeSourceDefinition | None:
        """Look up a knowledge source by its knowledge_node_id."""
        return self._sources.get(knowledge_node_id)

    def get_segment(self, segment_id: str) -> KnowledgeSegment | None:
        """Look up a segment by its segment_id."""
        return self._segments.get(segment_id)

    def get_segments_for_node(self, knowledge_node_id: str) -> list[KnowledgeSegment]:
        """Return all segments for a given knowledge node, in file order."""
        source = self._sources.get(knowledge_node_id)
        if source is None:
            return []
        return list(source.segments)

    def all_sources(self) -> list[KnowledgeSourceDefinition]:
        """Return all loaded sources in file-system order."""
        return list(self._sources.values())

    @property
    def source_count(self) -> int:
        return len(self._sources)

    # ── Internal loading ────────────────────────────────────────────

    def _load_all(self, course_fact_dir: str) -> None:
        knowledge_nodes_dir = os.path.join(course_fact_dir, "knowledge_nodes")
        if not os.path.isdir(knowledge_nodes_dir):
            logger.info("knowledge_nodes directory not found at %s", knowledge_nodes_dir)
            return

        yaml_paths = sorted(
            glob.glob(os.path.join(knowledge_nodes_dir, "**", "*.yaml"), recursive=True)
        )
        errors: list[str] = []

        for yaml_path in yaml_paths:
            try:
                self._load_one(yaml_path, errors)
            except Exception as exc:
                errors.append(f"{yaml_path}: unexpected error: {exc}")

        if errors:
            raise RuntimeError(
                "Knowledge source validation failed:\n"
                + "\n".join(f"  - {e}" for e in errors)
            )

        # ── Cross-source validation pass ───────────────────────────────
        self._validate_segment_id_uniqueness(errors)

        if errors:
            raise RuntimeError(
                "Knowledge source cross-source validation failed:\n"
                + "\n".join(f"  - {e}" for e in errors)
            )

        # ── Course fact cross-reference pass ───────────────────────────
        if self._course_fact_loader is not None:
            self._validate_knowledge_node_refs(errors)

            if errors:
                raise RuntimeError(
                    "Knowledge source course-fact cross-reference validation failed:\n"
                    + "\n".join(f"  - {e}" for e in errors)
                )

    def _load_one(self, yaml_path: str, errors: list[str]) -> None:
        import yaml

        with open(yaml_path, encoding="utf-8") as f:
            data = yaml.safe_load(f)

        if not isinstance(data, dict):
            errors.append(f"{yaml_path}: empty or invalid YAML")
            return

        source = KnowledgeSourceDefinition(**data)

        # 1. Validate segments list is non-empty
        if not source.segments:
            errors.append(f"{yaml_path}: segments list is empty for '{source.knowledge_node_id}'")
            return

        # 2. Validate each segment has non-empty text and length <= 4000
        for seg in source.segments:
            if not seg.segment_id:
                errors.append(f"{yaml_path}: segment with empty segment_id found")
            if not seg.text:
                errors.append(
                    f"{yaml_path}: segment '{seg.segment_id}' has empty text"
                )
            elif len(seg.text) > 4000:
                errors.append(
                    f"{yaml_path}: segment '{seg.segment_id}' text "
                    f"({len(seg.text)} chars) exceeds 4000 character limit"
                )

        if errors:
            return

        self._sources[source.knowledge_node_id] = source
        for seg in source.segments:
            self._segments[seg.segment_id] = seg

    def _validate_segment_id_uniqueness(self, errors: list[str]) -> None:
        """Second-pass: ensure no duplicate segment_id across all sources."""
        seen: set[str] = set()
        for source in self._sources.values():
            for seg in source.segments:
                if seg.segment_id in seen:
                    errors.append(
                        f"duplicate segment_id '{seg.segment_id}' "
                        f"in source '{source.knowledge_node_id}'"
                    )
                seen.add(seg.segment_id)

    def _validate_knowledge_node_refs(self, errors: list[str]) -> None:
        """Third-pass: ensure each knowledge_node_id appears in a CourseFactNode's refs."""
        known_refs: set[str] = set()
        for node in self._course_fact_loader.all_nodes():
            known_refs.update(node.knowledge_node_refs)

        for kn_id in self._sources:
            if kn_id not in known_refs:
                errors.append(
                    f"knowledge_node_id '{kn_id}' not referenced by any CourseFactNode"
                )


# ── Citation candidate constructor ───────────────────────────────────

class CitationCandidate(BaseModel):
    """允许 LLM 引用的 citation 候选"""

    citation_id: str
    source_type: str
    source_ref: str
    label: str
    snippet: str
    locator_kind: str
    locator_source_id: str
    locator_segment_id: str

    model_config = ConfigDict(populate_by_name=True)


def build_citation_candidates(
    loader: KnowledgeSourceLoader,
    knowledge_node_refs: list[str],
    max_candidates: int = 20,
) -> list[CitationCandidate]:
    """Build a flat list of citation candidates from the given knowledge node refs.

    For each ref that resolves to a source, every segment becomes a candidate.
    Candidates are ordered by ref order, then segment order.
    """
    candidates: list[CitationCandidate] = []
    index = 0

    for ref in knowledge_node_refs:
        source = loader.get_source(ref)
        if source is None:
            continue

        for seg in source.segments:
            if len(candidates) >= max_candidates:
                break
            index += 1
            candidates.append(
                CitationCandidate(
                    citation_id=f"cit_{index}",
                    source_type="knowledge_node",
                    source_ref=ref,
                    label=seg.label,
                    snippet=seg.text,
                    locator_kind="segment",
                    locator_source_id=ref,
                    locator_segment_id=seg.segment_id,
                )
            )

        if len(candidates) >= max_candidates:
            break

    return candidates


# ── Module-level singleton ──────────────────────────────────────────

_loader: KnowledgeSourceLoader | None = None


def get_knowledge_source_loader() -> KnowledgeSourceLoader:
    """Return the initialized singleton KnowledgeSourceLoader.

    Raises RuntimeError if ``init_knowledge_source_loader()`` hasn't been called yet.
    """
    if _loader is None:
        raise RuntimeError(
            "KnowledgeSourceLoader not initialized — "
            "call init_knowledge_source_loader() during application startup"
        )
    return _loader


def init_knowledge_source_loader(
    course_fact_dir: str,
    *,
    course_fact_loader: Any | None = None,
) -> KnowledgeSourceLoader:
    """Initialize the knowledge source loader singleton.

    Intended to be called during FastAPI lifespan startup.  Crashes the process
    (via RuntimeError) if any knowledge source YAML fails validation.

    When *course_fact_loader* is provided, cross-reference validation is performed
    (each knowledge_node_id must appear in a CourseFactNode's knowledge_node_refs).
    """
    global _loader
    _loader = KnowledgeSourceLoader(course_fact_dir, course_fact_loader=course_fact_loader)
    return _loader


def reset_knowledge_source_loader() -> None:
    """Reset the singleton (primarily for test teardown)."""
    global _loader
    _loader = None
