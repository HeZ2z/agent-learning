"""Resource Studio service — node-level auxiliary resource generation and projection."""

from __future__ import annotations

import json
import logging
from datetime import datetime, timezone
from typing import Any
from uuid import UUID, uuid4

from openai import OpenAI
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.api.schemas_resource_studio import (
    KnowledgeStructureContent,
    KnowledgeStructureEdge,
    KnowledgeStructureNode,
    ResourceStudioItemRead,
    ResourceStudioVersionFeedbackRead,
    ResourceStudioVersionList,
    ResourceStudioVersionRead,
    ResourceStudioView,
    StudioCitation,
    StudioCitationLocator,
)
from app.core.config import settings
from app.models.resource_studio import (
    ResourceStudioGenerationSource,
    ResourceStudioItemType,
    ResourceStudioVersion,
    ResourceStudioVersionFeedback,
)
from app.services.governance import compute_content_hash
from app.models.runtime import (
    CodeLabSubmission,
    LearningPack,
    LearningPathNode,
    LearningSession,
    ResourceItem,
    ResourceType,
)
from app.services.course_fact_loader import CourseFactNode, get_course_fact_loader
from app.services.knowledge_source_loader import (
    build_citation_candidates,
    get_knowledge_source_loader,
)

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Custom Exceptions
# ---------------------------------------------------------------------------


class ResourceStudioNodeNotAccessibleError(Exception):
    """Node not accessible or not in current path."""


class ResourceStudioGenerationError(Exception):
    """LLM generation failed."""


class ResourceStudioConflictError(Exception):
    """Generation already in progress."""


class ResourceStudioInvalidTypeError(Exception):
    """Invalid resource type for operation."""


# ---------------------------------------------------------------------------
# Type-to-schema helpers
# ---------------------------------------------------------------------------

_ITEM_TYPES: list[str] = [t.value for t in ResourceStudioItemType]

_LLM_TYPES: frozenset[str] = frozenset({
    ResourceStudioItemType.REVIEW_OUTLINE.value,
    ResourceStudioItemType.FLASH_CARDS.value,
    ResourceStudioItemType.WEAKNESS_LIST.value,
    ResourceStudioItemType.MISTAKE_ANALYSIS.value,
    ResourceStudioItemType.CONCEPT_EXPLANATION.value,
    ResourceStudioItemType.KNOWLEDGE_STRUCTURE.value,
})

_NON_GENERABLE_TYPES: frozenset[str] = frozenset()


def _validate_resource_type(resource_type: str) -> None:
    """Raise ResourceStudioInvalidTypeError if the type is unknown."""
    if resource_type not in _ITEM_TYPES:
        raise ResourceStudioInvalidTypeError(
            f"Unknown resource type: '{resource_type}'. "
            f"Must be one of {_ITEM_TYPES}"
        )


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------


def get_resource_studio_view(
    db: Session,
    session_id: UUID,
    node_id: UUID,
) -> ResourceStudioView:
    """Build the full resource studio projection for a learning node.

    Returns a ``ResourceStudioView`` with 5 items (one per resource type),
    each showing status, recommendation, version count, and current version
    if available.

    Raises ``LookupError`` if the session does not exist.
    Raises ``ResourceStudioNodeNotAccessibleError`` if the node does not
    belong to the session's current learning path.
    """
    _validate_session_and_node(db, session_id, node_id)

    items: list[ResourceStudioItemRead] = []

    for rtype in _ITEM_TYPES:
        # Query latest version from DB
        latest = _get_latest_version(db, session_id, node_id, rtype)
        version_count = _get_version_count(db, session_id, node_id, rtype)
        recommended = False
        reason: str | None = None

        if rtype in _LLM_TYPES:
            recommended = True
            reason = _recommendation_reason(rtype, db, session_id, node_id)

        if latest is not None:
            item = ResourceStudioItemRead(
                type=rtype,
                status="ready",
                recommended=recommended,
                recommendationReason=reason,
                currentVersion=_build_version_read(latest),
                versionCount=version_count,
            )
        elif rtype == ResourceStudioItemType.KNOWLEDGE_STRUCTURE.value:
            # No persisted version yet — expose deterministic baseline view
            ks_content = _build_knowledge_structure_content(db, session_id, node_id)
            item = ResourceStudioItemRead(
                type=rtype,
                status="not_generated",
                recommended=recommended,
                recommendationReason=reason,
                currentVersion=_build_version_read_from_content(
                    resource_type=rtype,
                    title="知识结构图（基线）",
                    content=ks_content.model_dump(by_alias=True),
                    generation_source=ResourceStudioGenerationSource.DETERMINISTIC.value,
                ),
                versionCount=0,
            )
        else:
            item = ResourceStudioItemRead(
                type=rtype,
                status="not_generated",
                recommended=recommended,
                recommendationReason=reason,
                currentVersion=None,
                versionCount=0,
            )

        items.append(item)

    return ResourceStudioView(nodeId=str(node_id), items=items)


def get_resource_studio_item(
    db: Session,
    session_id: UUID,
    node_id: UUID,
    resource_type: str,
) -> ResourceStudioItemRead:
    """Return a single resource studio item projection.

    Same logic as ``get_resource_studio_view`` but only for one type.
    """
    _validate_resource_type(resource_type)
    _validate_session_and_node(db, session_id, node_id)

    latest = _get_latest_version(db, session_id, node_id, resource_type)
    version_count = _get_version_count(db, session_id, node_id, resource_type)
    recommended = resource_type in _LLM_TYPES
    reason = _recommendation_reason(resource_type, db, session_id, node_id) if recommended else None

    if latest is not None:
        return ResourceStudioItemRead(
            type=resource_type,
            status="ready",
            recommended=recommended,
            recommendationReason=reason,
            currentVersion=_build_version_read(latest),
            versionCount=version_count,
        )

    if resource_type == ResourceStudioItemType.KNOWLEDGE_STRUCTURE.value:
        # No persisted version — expose deterministic baseline
        ks_content = _build_knowledge_structure_content(db, session_id, node_id)
        return ResourceStudioItemRead(
            type=resource_type,
            status="not_generated",
            recommended=recommended,
            recommendationReason=reason,
            currentVersion=_build_version_read_from_content(
                resource_type=resource_type,
                title="知识结构图（基线）",
                content=ks_content.model_dump(by_alias=True),
                generation_source=ResourceStudioGenerationSource.DETERMINISTIC.value,
            ),
            versionCount=0,
        )

    return ResourceStudioItemRead(
        type=resource_type,
        status="not_generated",
        recommended=recommended,
        recommendationReason=reason,
        currentVersion=None,
        versionCount=0,
    )


def create_resource_studio_version(
    db: Session,
    session_id: UUID,
    node_id: UUID,
    resource_type: str,
    user_title: str | None = None,
    user_prompt: str | None = None,
) -> ResourceStudioVersionRead:
    """Synchronously generate a new auxiliary resource version.

    1. Validates session and node accessibility.
    2. Validates the resource type is LLM-generable.
    3. Checks for concurrent generation.
    4. Calculates next version number.
    5. Builds generation context and calls the LLM.
    6. Post-processes content (knowledge_structure schema validation,
       weakness_list enrichment, etc.).
    7. Persists the new ``ResourceStudioVersion``.
    8. Returns the created version.

    Raises ``ResourceStudioInvalidTypeError`` for unknown or non-LLM type.
    Raises ``ResourceStudioConflictError`` when generation is in progress.
    Raises ``ResourceStudioGenerationError`` on LLM failure or validation failure.
    """
    _validate_resource_type(resource_type)
    _validate_session_and_node(db, session_id, node_id)

    if resource_type not in _LLM_TYPES:
        raise ResourceStudioInvalidTypeError(
            f"'{resource_type}' is not a valid LLM-generable resource type."
        )

    # For mistake_analysis: reject manual generation unless there's code_lab evidence
    if resource_type == ResourceStudioItemType.MISTAKE_ANALYSIS.value:
        _validate_mistake_analysis_eligible(db, session_id)

    # Check for concurrent generation
    if _has_generating_version(db, session_id, node_id, resource_type):
        raise ResourceStudioConflictError(
            f"A version of type '{resource_type}' is already being generated "
            f"for this node."
        )

    # Calculate next version number
    next_version = _get_next_version_number(db, session_id, node_id, resource_type)

    # Build generation input context
    cleaned_user_title = user_title.strip() if user_title else None
    cleaned_user_prompt = user_prompt.strip() if user_prompt else None
    generation_context = _build_generation_context(db, session_id, node_id, resource_type)
    generation_context["userTitle"] = cleaned_user_title
    generation_context["userPrompt"] = cleaned_user_prompt

    # Mark a transient generating record to lock concurrent requests
    temp_version = ResourceStudioVersion(
        learning_session_id=session_id,
        learning_path_node_id=node_id,
        resource_type=resource_type,
        version=next_version,
        generation_status="generating",
        title=f"正在生成{_type_label(resource_type)}…",
        content=None,
        citations=None,
        generation_source=ResourceStudioGenerationSource.LLM.value,
        generation_input={
            "nodeTitle": generation_context.get("nodeTitle"),
            "nodeModule": generation_context.get("nodeModule"),
            "knowledgeNodeRefs": generation_context.get("knowledgeNodeRefs"),
            "userTitle": cleaned_user_title,
            "userPromptPreview": (cleaned_user_prompt[:100] + "…") if cleaned_user_prompt and len(cleaned_user_prompt) > 100 else cleaned_user_prompt,
        },
    )
    db.add(temp_version)
    db.commit()

    try:
        title, content, citations = _generate_with_llm(generation_context, resource_type)
    except ResourceStudioGenerationError:
        # Remove the placeholder version on failure
        db.delete(temp_version)
        db.commit()
        raise
    except Exception as exc:
        db.delete(temp_version)
        db.commit()
        raise ResourceStudioGenerationError(
            f"Unexpected generation error: {exc}"
        ) from exc

    # Post-processing: validate and enrich type-specific content
    try:
        if resource_type == ResourceStudioItemType.KNOWLEDGE_STRUCTURE.value:
            content = _validate_knowledge_structure_content(content)
        elif resource_type == ResourceStudioItemType.WEAKNESS_LIST.value:
            valid_refs: list[str] = _get_all_course_knowledge_refs()
            content = _validate_and_enrich_weakness_content(content, valid_refs)
    except ResourceStudioGenerationError:
        db.delete(temp_version)
        db.commit()
        raise

    # Compute and persist content_hash for governance traceability
    content_hash = compute_content_hash(resource_type, content, citations)
    temp_version.generation_status = "ready"
    # Sync API (review_outline, flash_cards, weakness_list, mistake_analysis,
    # knowledge_structure): immediately active — these do not go through
    # Critic governance in the first version. Only Agent Runtime
    # concept_explanation (via create_concept_explanation_version) starts as draft.
    temp_version.governance_status = "active"
    temp_version.title = cleaned_user_title or title or _type_label(resource_type)
    temp_version.content = content
    temp_version.citations = citations
    temp_version.content_hash = content_hash
    db.commit()
    db.refresh(temp_version)

    return _build_version_read(temp_version)


def create_concept_explanation_version(
    db: Session,
    session_id: UUID,
    node_id: UUID,
    *,
    title: str,
    content: dict[str, Any],
    citations: list[dict[str, Any]],
    generation_input: dict[str, Any] | None = None,
    agent_run_id: UUID | None = None,
    parent_version_id: UUID | None = None,
    revision_number: int = 0,
) -> ResourceStudioVersionRead:
    """Persist a ready concept_explanation Resource Studio version.

    This helper is used by the Agent runtime worker after retrieval and schema
    validation. It never creates failed versions.

    When called from the Agent runtime, ``agent_run_id`` links the version
    back to the async generation run so the frontend can resolve collaboration
    plans after refresh.

    ``parent_version_id`` and ``revision_number`` support governance revision lineage.
    """
    resource_type = ResourceStudioItemType.CONCEPT_EXPLANATION.value
    _validate_session_and_node(db, session_id, node_id)
    _validate_concept_explanation_content(content, citations)

    next_version = _get_next_version_number(db, session_id, node_id, resource_type)
    content_hash = compute_content_hash(resource_type, content, citations)
    row = ResourceStudioVersion(
        agent_run_id=agent_run_id,
        learning_session_id=session_id,
        learning_path_node_id=node_id,
        resource_type=resource_type,
        version=next_version,
        generation_status="ready",
        governance_status="draft",
        title=title.strip()[:255] or "补充讲解卡",
        content=content,
        citations=citations,
        content_hash=content_hash,
        parent_version_id=parent_version_id,
        revision_number=revision_number,
        generation_source=ResourceStudioGenerationSource.AGENT_RUNTIME.value,
        generation_input=generation_input or {},
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    return _build_version_read(row)


def list_resource_studio_versions(
    db: Session,
    session_id: UUID,
    node_id: UUID,
    resource_type: str,
    limit: int = 20,
    offset: int = 0,
) -> ResourceStudioVersionList:
    """Paginated list of versions for a resource type, newest first.

    Raises ``ResourceStudioInvalidTypeError`` for unknown type.
    """
    _validate_resource_type(resource_type)
    _validate_session_and_node(db, session_id, node_id)

    total = _get_version_count(db, session_id, node_id, resource_type)

    rows = (
        db.scalars(
            select(ResourceStudioVersion)
            .where(
                ResourceStudioVersion.learning_session_id == session_id,
                ResourceStudioVersion.learning_path_node_id == node_id,
                ResourceStudioVersion.resource_type == resource_type,
                ResourceStudioVersion.generation_status == "ready",
                ResourceStudioVersion.governance_status == "active",
            )
            .order_by(ResourceStudioVersion.version.desc())
            .offset(offset)
            .limit(limit)
        ).all()
    )

    items = [_build_version_read(r) for r in rows]
    return ResourceStudioVersionList(
        items=items,
        total=total,
        limit=limit,
        offset=offset,
    )


def get_resource_studio_version(
    db: Session,
    session_id: UUID,
    node_id: UUID,
    resource_type: str,
    version_id: UUID,
) -> ResourceStudioVersionRead:
    """Single version detail. Raises LookupError if not found."""
    _validate_resource_type(resource_type)
    _validate_session_and_node(db, session_id, node_id)

    row = db.scalar(
        select(ResourceStudioVersion).where(
            ResourceStudioVersion.id == version_id,
            ResourceStudioVersion.learning_session_id == session_id,
            ResourceStudioVersion.learning_path_node_id == node_id,
            ResourceStudioVersion.resource_type == resource_type,
            ResourceStudioVersion.generation_status == "ready",
            ResourceStudioVersion.governance_status == "active",
        )
    )
    if row is None:
        raise LookupError(
            f"ResourceStudioVersion {version_id} not found for "
            f"session={session_id}, node={node_id}, type={resource_type}"
        )

    return _build_version_read(row)


def rename_resource_studio_version(
    db: Session,
    session_id: UUID,
    node_id: UUID,
    resource_type: str,
    version_id: UUID,
    title: str,
) -> ResourceStudioVersionRead:
    """Rename a ready resource studio version."""
    row = _get_mutable_version(db, session_id, node_id, resource_type, version_id)
    row.title = title.strip()
    if not row.title:
        raise ResourceStudioInvalidTypeError("Resource title cannot be empty.")
    db.commit()
    db.refresh(row)
    return _build_version_read(row)


def delete_resource_studio_version(
    db: Session,
    session_id: UUID,
    node_id: UUID,
    resource_type: str,
    version_id: UUID,
) -> None:
    """Soft-delete a ready resource studio version."""
    row = _get_mutable_version(db, session_id, node_id, resource_type, version_id)
    row.generation_status = "deleted"
    db.commit()


def submit_resource_studio_version_feedback(
    db: Session,
    session_id: UUID,
    node_id: UUID,
    resource_type: str,
    version_id: UUID,
    *,
    helpfulness: str | None,
    perceived_difficulty: str | None,
    quality_issues: list[str],
    comment: str | None,
) -> ResourceStudioVersionFeedbackRead:
    """Create or replace quality feedback for a Resource Studio version.

    Requires ``governance_status == "active"`` — non-governed versions (draft,
    review_pending, governance_blocked, etc.) cannot receive student feedback.
    Use a dedicated management helper if admin feedback is needed.
    """
    _validate_resource_type(resource_type)
    _validate_session_and_node(db, session_id, node_id)
    version = db.scalar(
        select(ResourceStudioVersion).where(
            ResourceStudioVersion.id == version_id,
            ResourceStudioVersion.learning_session_id == session_id,
            ResourceStudioVersion.learning_path_node_id == node_id,
            ResourceStudioVersion.resource_type == resource_type,
            ResourceStudioVersion.generation_status == "ready",
            ResourceStudioVersion.governance_status == "active",
        )
    )
    if version is None:
        raise LookupError("Resource Studio version not found.")

    row = db.scalar(
        select(ResourceStudioVersionFeedback).where(
            ResourceStudioVersionFeedback.learning_session_id == session_id,
            ResourceStudioVersionFeedback.resource_studio_version_id == version_id,
        )
    )
    cleaned_issues = [str(item).strip()[:64] for item in quality_issues if str(item).strip()]
    if row is None:
        row = ResourceStudioVersionFeedback(
            learning_session_id=session_id,
            learning_path_node_id=node_id,
            resource_type=resource_type,
            resource_studio_version_id=version_id,
            helpfulness=helpfulness,
            perceived_difficulty=perceived_difficulty,
            quality_issues=cleaned_issues,
            comment=(comment or "").strip(),
        )
        db.add(row)
    else:
        row.resource_type = resource_type
        row.learning_path_node_id = node_id
        row.helpfulness = helpfulness
        row.perceived_difficulty = perceived_difficulty
        row.quality_issues = cleaned_issues
        row.comment = (comment or "").strip()
    db.commit()
    db.refresh(row)
    return _build_feedback_read(row)


# ---------------------------------------------------------------------------
# Validation helpers
# ---------------------------------------------------------------------------


def _validate_session_and_node(db: Session, session_id: UUID, node_id: UUID) -> None:
    """Ensure the session exists and the node belongs to its current path.

    Raises LookupError or ResourceStudioNodeNotAccessibleError.
    """
    learning_session = db.get(LearningSession, session_id)
    if learning_session is None:
        raise LookupError("Learning session not found.")

    # The node must belong to the session's current learning path
    path_id = learning_session.current_learning_path_id
    if path_id is None:
        raise ResourceStudioNodeNotAccessibleError(
            "Session has no current learning path."
        )

    node = db.get(LearningPathNode, node_id)
    if node is None:
        raise LookupError("Learning path node not found.")

    if node.learning_path_id != path_id:
        raise ResourceStudioNodeNotAccessibleError(
            "Node does not belong to the session's current learning path."
        )


def _validate_mistake_analysis_eligible(db: Session, session_id: UUID) -> None:
    """Reject manual mistake_analysis generation without code_lab evidence."""
    pack = _get_current_pack(db, session_id)
    if pack is None:
        raise ResourceStudioInvalidTypeError(
            "No current learning pack — cannot generate mistake_analysis."
        )

    has_evidence = db.scalar(
        select(func.count(CodeLabSubmission.id)).where(
            CodeLabSubmission.learning_session_id == session_id,
            CodeLabSubmission.passed.isnot(None),
            CodeLabSubmission.error_mode_tags != [],
        )
    )
    if not has_evidence:
        raise ResourceStudioInvalidTypeError(
            "No code lab evidence with error mode labels found. "
            "Complete a code lab submission first."
        )


# ---------------------------------------------------------------------------
# DB query helpers
# ---------------------------------------------------------------------------


def _get_latest_version(
    db: Session,
    session_id: UUID,
    node_id: UUID,
    resource_type: str,
) -> ResourceStudioVersion | None:
    """Return the latest ready+active version for a session+node+type, or None."""
    return db.scalar(
        select(ResourceStudioVersion)
        .where(
            ResourceStudioVersion.learning_session_id == session_id,
            ResourceStudioVersion.learning_path_node_id == node_id,
            ResourceStudioVersion.resource_type == resource_type,
            ResourceStudioVersion.generation_status == "ready",
            ResourceStudioVersion.governance_status == "active",
        )
        .order_by(ResourceStudioVersion.version.desc())
        .limit(1)
    )


def _get_mutable_version(
    db: Session,
    session_id: UUID,
    node_id: UUID,
    resource_type: str,
    version_id: UUID,
) -> ResourceStudioVersion:
    """Return a governance-passed (active) resource version that can be renamed/deleted.

    ``knowledge_structure`` synthetic (deterministic) versions are not persisted
    in the DB and thus cannot be looked up here. Only real persisted versions
    (created via ``create_resource_studio_version``) are mutable.

    Requires ``governance_status == "active"`` — non-governed versions (draft,
    review_pending, governance_blocked, etc.) cannot be mutated by student-facing
    operations. Use a dedicated management helper for admin-only paths.
    """
    _validate_resource_type(resource_type)
    _validate_session_and_node(db, session_id, node_id)

    row = db.scalar(
        select(ResourceStudioVersion).where(
            ResourceStudioVersion.id == version_id,
            ResourceStudioVersion.learning_session_id == session_id,
            ResourceStudioVersion.learning_path_node_id == node_id,
            ResourceStudioVersion.resource_type == resource_type,
            ResourceStudioVersion.generation_status == "ready",
            ResourceStudioVersion.governance_status == "active",
        )
    )
    if row is None:
        raise LookupError("Resource studio version not found.")
    return row


def _get_version_count(
    db: Session,
    session_id: UUID,
    node_id: UUID,
    resource_type: str,
) -> int:
    """Count all active (governance-passed) versions for a session+node+type."""
    result = db.scalar(
        select(func.count(ResourceStudioVersion.id))
        .where(
            ResourceStudioVersion.learning_session_id == session_id,
            ResourceStudioVersion.learning_path_node_id == node_id,
            ResourceStudioVersion.resource_type == resource_type,
            ResourceStudioVersion.generation_status == "ready",
            ResourceStudioVersion.governance_status == "active",
        )
    )
    return result or 0


def _get_next_version_number(
    db: Session,
    session_id: UUID,
    node_id: UUID,
    resource_type: str,
) -> int:
    """Calculate the next version number (max + 1)."""
    max_version = db.scalar(
        select(func.max(ResourceStudioVersion.version))
        .where(
            ResourceStudioVersion.learning_session_id == session_id,
            ResourceStudioVersion.learning_path_node_id == node_id,
            ResourceStudioVersion.resource_type == resource_type,
        )
    )
    return (max_version or 0) + 1


def _has_generating_version(
    db: Session,
    session_id: UUID,
    node_id: UUID,
    resource_type: str,
) -> bool:
    """Check if a version with status='generating' exists."""
    return bool(
        db.scalar(
            select(func.count(ResourceStudioVersion.id))
            .where(
                ResourceStudioVersion.learning_session_id == session_id,
                ResourceStudioVersion.learning_path_node_id == node_id,
                ResourceStudioVersion.resource_type == resource_type,
                ResourceStudioVersion.generation_status == "generating",
            )
        )
    )


def _get_current_pack(db: Session, session_id: UUID) -> LearningPack | None:
    """Return the current LearningPack for a session, or None."""
    learning_session = db.get(LearningSession, session_id)
    if learning_session is None:
        return None
    pack_id = learning_session.current_learning_pack_id
    if pack_id is None:
        return None
    return db.get(LearningPack, pack_id)


# ---------------------------------------------------------------------------
# Building helpers
# ---------------------------------------------------------------------------


def _build_knowledge_structure_content(
    db: Session,
    session_id: UUID,
    node_id: UUID,
) -> KnowledgeStructureContent:
    """Deterministic knowledge structure view built from course facts.

    1. Finds the current LearningPathNode and its ``course_fact_node_id``.
    2. Looks up the ``CourseFactNode`` via the course fact loader.
    3. Builds nodes: current, prerequisites, path-adjacent same-module, related same-module.
    4. Builds edges: ``prerequisite`` (from ``prerequisite_node_ids``),
       ``next_learning_node`` (path-adjacent same-module nodes), and
       ``related`` (other same-module nodes, capped at 5).
    """

    node = db.get(LearningPathNode, node_id)
    if node is None:
        return KnowledgeStructureContent(focusNodeId="", nodes=[], edges=[])

    course_fact_node_id = node.course_fact_node_id
    if not course_fact_node_id:
        return KnowledgeStructureContent(focusNodeId=str(node_id), nodes=[], edges=[])

    loader = get_course_fact_loader()
    current_fact = loader.get_node(course_fact_node_id)
    if current_fact is None:
        return KnowledgeStructureContent(
            focusNodeId=course_fact_node_id, nodes=[], edges=[]
        )

    nodes: list[KnowledgeStructureNode] = []
    edges: list[KnowledgeStructureEdge] = []
    seen_ids: set[str] = set()

    # ── Current node ──
    nodes.append(
        KnowledgeStructureNode(
            id=course_fact_node_id,
            label=current_fact.title,
            kind="current_node",
            module=current_fact.module,
            knowledgeNodeRefs=current_fact.knowledge_node_refs,
            summary=current_fact.title,
        )
    )
    seen_ids.add(course_fact_node_id)

    # ── Prerequisite nodes ──
    for prereq_id in current_fact.prerequisite_node_ids:
        if prereq_id in seen_ids:
            continue
        prereq_fact = loader.get_node(prereq_id)
        if prereq_fact is None:
            continue
        nodes.append(
            KnowledgeStructureNode(
                id=prereq_id,
                label=prereq_fact.title,
                kind="prerequisite",
                module=prereq_fact.module,
                knowledgeNodeRefs=prereq_fact.knowledge_node_refs,
                summary=prereq_fact.title,
            )
        )
        seen_ids.add(prereq_id)
        edges.append(
            KnowledgeStructureEdge(
                id=f"e_{prereq_id}_to_{course_fact_node_id}",
                source=prereq_id,
                target=course_fact_node_id,
                relation="prerequisite",
                label="前置知识",
            )
        )

    # ── Same-module nodes: split into next_learning_node / related ──
    same_module_nodes = loader.get_nodes_by_module(current_fact.module)

    # Determine path-adjacent same-module node IDs and their direction
    path_adjacent_prev_id: str | None = None
    path_adjacent_next_id: str | None = None

    if node.learning_path_id:
        path_nodes_same_module = db.scalars(
            select(LearningPathNode)
            .where(
                LearningPathNode.learning_path_id == node.learning_path_id,
                LearningPathNode.module == current_fact.module,
            )
            .order_by(LearningPathNode.position)
        ).all()

        for idx, pn in enumerate(path_nodes_same_module):
            if pn.id == node.id:
                if idx > 0:
                    path_adjacent_prev_id = (
                        path_nodes_same_module[idx - 1].course_fact_node_id
                    )
                if idx < len(path_nodes_same_module) - 1:
                    path_adjacent_next_id = (
                        path_nodes_same_module[idx + 1].course_fact_node_id
                    )
                break

    next_learning_nodes: list[CourseFactNode] = []
    related_nodes: list[CourseFactNode] = []

    for sibling in same_module_nodes:
        if sibling.node_id in seen_ids:
            continue
        if sibling.node_id in (path_adjacent_prev_id, path_adjacent_next_id):
            next_learning_nodes.append(sibling)
        else:
            related_nodes.append(sibling)

    # Cap related nodes to prevent visual overload
    MAX_RELATED_NODES = 5
    related_nodes.sort(key=lambda n: n.node_id)
    related_nodes = related_nodes[:MAX_RELATED_NODES]

    # Emit next_learning_node nodes and edges
    for sibling in next_learning_nodes:
        nodes.append(
            KnowledgeStructureNode(
                id=sibling.node_id,
                label=sibling.title,
                kind="next_node",
                module=sibling.module,
                knowledgeNodeRefs=sibling.knowledge_node_refs,
                summary=sibling.title,
            )
        )
        seen_ids.add(sibling.node_id)

        if sibling.node_id == path_adjacent_prev_id:
            edges.append(
                KnowledgeStructureEdge(
                    id=f"e_{sibling.node_id}_to_{course_fact_node_id}",
                    source=sibling.node_id,
                    target=course_fact_node_id,
                    relation="next_learning_node",
                    label="已学节点",
                )
            )
        else:
            edges.append(
                KnowledgeStructureEdge(
                    id=f"e_{course_fact_node_id}_to_{sibling.node_id}",
                    source=course_fact_node_id,
                    target=sibling.node_id,
                    relation="next_learning_node",
                    label="后续学习",
                )
            )

    # Emit related nodes and edges
    for sibling in related_nodes:
        nodes.append(
            KnowledgeStructureNode(
                id=sibling.node_id,
                label=sibling.title,
                kind="related_node",
                module=sibling.module,
                knowledgeNodeRefs=sibling.knowledge_node_refs,
                summary=sibling.title,
            )
        )
        seen_ids.add(sibling.node_id)
        edges.append(
            KnowledgeStructureEdge(
                id=f"e_{course_fact_node_id}_to_{sibling.node_id}",
                source=course_fact_node_id,
                target=sibling.node_id,
                relation="related",
                label="同模块相关知识点",
            )
        )

    return KnowledgeStructureContent(
        focusNodeId=course_fact_node_id,
        nodes=nodes,
        edges=edges,
    )


def _build_generation_context(
    db: Session,
    session_id: UUID,
    node_id: UUID,
    resource_type: str,
) -> dict[str, Any]:
    """Build the input context dict for LLM generation.

    Returns a dict with:
      - nodeTitle, nodeModule, knowledgeNodeRefs
      - studentProfileSummary (from session's current profile)
      - practiceResultsSummary (from code lab submissions)
      - knowledgeSourceSegments (from KnowledgeSourceLoader)
      - citationCandidates (from build_citation_candidates)
      - packResourceSummary (from current pack, excluding personalized_note)
    """
    learning_session = db.get(LearningSession, session_id)
    pack = _get_current_pack(db, session_id)
    node = db.get(LearningPathNode, node_id)

    # Node info
    node_title = node.title if node else ""
    node_module = node.module if node else ""
    knowledge_node_refs: list[str] = list(node.knowledge_node_refs) if node else []

    # Student profile summary
    profile_summary = ""
    if learning_session and learning_session.current_profile_id:
        profile = db.get(
            learning_session.__class__,
            learning_session.id,
        )
        from app.models.runtime import StudentProfile

        sp = db.get(StudentProfile, learning_session.current_profile_id)
        if sp:
            profile_summary = sp.summary

    # Practice results summary from code lab submissions
    practice_results: list[dict[str, Any]] = []
    if pack:
        submissions = (
            db.scalars(
                select(CodeLabSubmission)
                .where(
                    CodeLabSubmission.learning_session_id == session_id,
                    CodeLabSubmission.passed.isnot(None),
                )
                .order_by(CodeLabSubmission.created_at.desc())
                .limit(10)
            ).all()
        )
        for sub in submissions:
            practice_results.append({
                "passed": sub.passed,
                "errorModeTags": sub.error_mode_tags or [],
                "styleHints": sub.style_hints or [],
            })

    # Knowledge source segments
    knowledge_source = get_knowledge_source_loader()
    source_segments: list[dict[str, str]] = []
    for ref in knowledge_node_refs:
        segs = knowledge_source.get_segments_for_node(ref)
        for seg in segs:
            source_segments.append({"segmentId": seg.segment_id, "label": seg.label, "text": seg.text})

    # Citation candidates
    citation_candidates = build_citation_candidates(knowledge_source, knowledge_node_refs)

    # Pack resource summary (exclude personalized_note)
    pack_resources: list[dict[str, Any]] = []
    if pack:
        resources = (
            db.scalars(
                select(ResourceItem).where(
                    ResourceItem.learning_pack_id == pack.id,
                    ResourceItem.type != ResourceType.PERSONALIZED_NOTE,
                ).order_by(ResourceItem.position)
            ).all()
        )
        for r in resources:
            pack_resources.append({
                "type": r.type.value,
                "title": r.title,
                "content": r.content or {},
            })

    return {
        "nodeTitle": node_title,
        "nodeModule": node_module,
        "knowledgeNodeRefs": knowledge_node_refs,
        "courseFactNodeId": node.course_fact_node_id if node else "",
        "studentProfileSummary": profile_summary,
        "practiceResultsSummary": practice_results,
        "knowledgeSourceSegments": source_segments,
        "citationCandidates": [
            {
                "citationId": c.citation_id,
                "sourceType": c.source_type,
                "sourceRef": c.source_ref,
                "label": c.label,
                "snippet": c.snippet,
            }
            for c in citation_candidates
        ],
        "packResourceSummary": pack_resources,
    }


def _generate_with_llm(
    generation_context: dict[str, Any],
    resource_type: str,
) -> tuple[str | None, dict[str, Any], list[dict[str, Any]]]:
    """Call the LLM to generate resource content.

    Returns ``(title, content_dict, citations_list)`` where citations only
    reference known candidate citation_ids.

    Raises ``ResourceStudioGenerationError`` on timeout or LLM error.
    """
    if not settings.llm_api_key:
        raise ResourceStudioGenerationError("LLM API key is not configured")

    system_prompt = _build_llm_system_prompt(resource_type)
    user_prompt = _build_llm_user_prompt(generation_context, resource_type)

    client = OpenAI(
        api_key=settings.llm_api_key,
        base_url=settings.llm_base_url or None,
        timeout=30.0,
    )

    try:
        response = client.chat.completions.create(
            model=settings.llm_model,
            messages=[
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
            temperature=0.7,
            max_tokens=4096,
        )
    except Exception as exc:
        logger.warning("Resource studio LLM call failed: %s", exc)
        raise ResourceStudioGenerationError(
            f"LLM generation failed for '{resource_type}': {exc}"
        ) from exc

    raw_content = response.choices[0].message.content or ""
    if not raw_content.strip():
        raise ResourceStudioGenerationError("LLM returned empty content.")

    try:
        parsed = json.loads(raw_content)
    except json.JSONDecodeError:
        # Try extracting from markdown code block
        import re

        m = re.search(r"```(?:json)?\s*\n(.*?)```", raw_content, re.DOTALL)
        if m:
            try:
                parsed = json.loads(m.group(1))
            except json.JSONDecodeError as exc2:
                raise ResourceStudioGenerationError(
                    f"LLM response is not valid JSON: {exc2}"
                ) from exc2
        else:
            raise ResourceStudioGenerationError(
                "LLM response is not valid JSON."
            )

    content: dict[str, Any] = parsed.get("content", parsed)
    title = str(parsed.get("title", "")).strip()[:80] or None
    citations_raw: list[dict[str, Any]] = parsed.get("citations", [])

    # Validate citation_ids against candidates
    valid_ids = {c["citationId"] for c in generation_context.get("citationCandidates", [])}
    citations = [
        {
            "citationId": c.get("citationId", ""),
            "sourceType": c.get("sourceType", "knowledge_node"),
            "sourceRef": c.get("sourceRef", ""),
            "label": c.get("label", ""),
            "snippet": c.get("snippet", ""),
            "locator": {
                "kind": c.get("locator", {}).get("kind", "segment"),
                "sourceId": c.get("locator", {}).get("sourceId", ""),
                "segmentId": c.get("locator", {}).get("segmentId", ""),
            },
        }
        for c in citations_raw
        if c.get("citationId") in valid_ids
    ]

    return title, content, citations


def _build_llm_system_prompt(resource_type: str) -> str:
    """Construct the system prompt for the given resource type."""
    prompts = {
        ResourceStudioItemType.REVIEW_OUTLINE.value: (
            "你是一位 408 数据结构备考复习提纲生成专家。根据提供的知识源片段，"
            "生成一份结构化的复习提纲。\n\n"
            "## 输出格式\n"
            "必须返回严格 JSON，结构如下：\n"
            "{\n"
            '  "title": "不超过 20 字的资源标题",\n'
            '  "content": {\n'
            '    "sections": [\n'
            '      {"heading": "核心概念", "body": "..."}, \n'
            '      {"heading": "...", "body": "..."}\n'
            "    ]\n"
            "  },\n"
            '  "citations": [{"citationId": "cit_1", ...}]\n'
            "}\n\n"
            "## 约束\n"
            "1. 基于提供的知识源片段组织内容，不要编造知识.\n"
            "2. 每个 section 的 body 用中文，300-800 字.\n"
            "3. citations 只引用知识源中提供的 citationId.\n"
            "4. 面向 408 备考，突出考试重点和常见考点.\n"
            "5. title 要总结本次生成要求；如果学生提供了标题，title 可沿用该标题."
        ),
        ResourceStudioItemType.FLASH_CARDS.value: (
            "你是一位 408 数据结构记忆卡片生成专家。根据提供的知识源片段，"
            "生成简短的记忆卡片（正面/反面配对）。\n\n"
            "## 输出格式\n"
            "必须返回严格 JSON，结构如下：\n"
            "{\n"
            '  "title": "不超过 20 字的资源标题",\n'
            '  "content": {\n'
            '    "cards": [\n'
            '      {"front": "什么是...?", "back": "..."}, \n'
            '      {"front": "...", "back": "..."}\n'
            "    ]\n"
            "  },\n"
            '  "citations": [{"citationId": "cit_1", ...}]\n'
            "}\n\n"
            "## 约束\n"
            "1. 基于知识源片段生成，不要编造.\n"
            "2. 每张卡片正面是问题或概念名，背面是简洁定义或答案.\n"
            "3. 生成 8-15 张卡片.\n"
            "4. 正面不超过 80 字，背面不超过 200 字.\n"
            "5. citations 只引用知识源中提供的 citationId.\n"
            "6. title 要总结本次生成要求；如果学生提供了标题，title 可沿用该标题."
        ),
        ResourceStudioItemType.WEAKNESS_LIST.value: (
            "你是一位 408 数据结构备考薄弱点分析专家。根据学生画像和练习结果，"
            "生成针对性的薄弱点清单。\n\n"
            "## 输出格式\n"
            "必须返回严格 JSON，结构如下：\n"
            "{\n"
            '  "title": "不超过 20 字的资源标题",\n'
            '  "content": {\n'
            '    "weaknessPoints": [\n'
            "      {\n"
            '        "point": "...",\n'
            '        "severity": "high|medium|low",\n'
            '        "suggestion": "...",\n'
            '        "knowledgeTags": ["KB/..."],\n'
            '        "patternTags": ["PATTERN/..."]\n'
            "      }\n"
            "    ]\n"
            "  },\n"
            '  "citations": [{"citationId": "cit_1", ...}]\n'
            "}\n\n"
            "## 约束\n"
            "1. 基于学生画像摘要和练习结果进行分析.\n"
            "2. 每个薄弱点包含严重程度和改善建议.\n"
            "3. 生成 3-6 个薄弱点.\n"
            "4. 使用中文.\n"
            "5. citations 只引用知识源中提供的 citationId.\n"
            "6. title 要总结本次生成要求；如果学生提供了标题，title 可沿用该标题.\n"
            "7. 每个薄弱点必须提供 knowledgeTags，值是输入中 knowledgeNodeRefs 列表里的 KB 引用路径，"
            "用于后续专项练习匹配。\n"
            "8. patternTags 是可选的，如果使用必须采用 PATTERN/... 格式，例如 PATTERN/monotonic_stack、PATTERN/sliding_window。\n"
            "9. 不要自行生成 weaknessPointId——系统会在存储时自动注入。"
        ),
        ResourceStudioItemType.MISTAKE_ANALYSIS.value: (
            "你是一位 408 数据结构错题卡点分析专家。根据代码练习的判题结果和知识源，"
            "分析错误模式并提供纠正建议。\n\n"
            "## 输出格式\n"
            "必须返回严格 JSON，结构如下：\n"
            "{\n"
            '  "title": "不超过 20 字的资源标题",\n'
            '  "content": {\n'
            '    "summary": "整体错误分析",\n'
            '    "errorModes": [\n'
            '      {"mode": "...", "description": "...", "suggestion": "..."}\n'
            "    ],\n"
            '    "suggestions": ["...", "..."]\n'
            "  },\n"
            '  "citations": [{"citationId": "cit_1", ...}]\n'
            "}\n\n"
            "## 约束\n"
            "1. 基于练习结果中的 errorModeTags 分析具体错误.\n"
            "2. 每个错误模式给出具体纠正建议.\n"
            "3. 使用中文.\n"
            "4. citations 只引用知识源中提供的 citationId.\n"
            "5. title 要总结本次生成要求；如果学生提供了标题，title 可沿用该标题."
        ),
        ResourceStudioItemType.CONCEPT_EXPLANATION.value: (
            "你是一位 408 数据结构备考概念讲解专家。根据当前学习节点和认证知识源片段，"
            "生成一张可复用的补充讲解卡，帮助学生理解当前问题或卡点。\n\n"
            "## 输出格式\n"
            "必须返回严格 JSON，结构如下：\n"
            "{\n"
            '  "title": "不超过 20 字的资源标题",\n'
            '  "content": {\n'
            '    "title": "同资源标题或更具体标题",\n'
            '    "summary": "1-2 句话说明这张卡解决什么困惑",\n'
            '    "explanation": "主体讲解文本",\n'
            '    "key_points": ["要点 1", "要点 2", "要点 3"],\n'
            '    "example": {"title": "例子标题", "content": "例子内容"},\n'
            '    "common_misconceptions": [{"misconception": "误区", "correction": "纠正"}],\n'
            '    "next_step": "轻量下一步建议，不改变系统 nextAction"\n'
            "  },\n"
            '  "citations": [{"citationId": "cit_1", ...}]\n'
            "}\n\n"
            "## 约束\n"
            "1. 必须基于提供的知识源片段，不要编造未给出的课程事实.\n"
            "2. key_points 必须 3-5 条，每条简短清晰.\n"
            "3. citations 至少 1 条且只引用提供的 citationId.\n"
            "4. 不要输出 quiz、mastery_delta、profile_patch、path_change、completion_gate、difficulty_score.\n"
            "5. next_step 只能是学习建议，不能标记完成或提高掌握度."
        ),
        ResourceStudioItemType.KNOWLEDGE_STRUCTURE.value: (
            "你是一位 408 数据结构备考思维导图生成专家。你的任务是根据当前学习节点、"
            "结构化知识库关系和认证知识源片段，生成适合前端 React Flow 渲染的思维导图。\n\n"
            "## 输出格式\n"
            "必须返回严格 JSON，结构如下：\n"
            "{\n"
            '  "title": "不超过 20 字的资源标题（如"线性表思维导图"）",\n'
            '  "content": {\n'
            '    "focusNodeId": "当前学习节点的 course_fact_node_id",\n'
            '    "nodes": [\n'
            "      {\n"
            '        "id": "唯一节点标识（建议使用 KB/... 路径）",\n'
            '        "label": "节点标题（不超过 30 字）",\n'
            '        "kind": "current_node | prerequisite | next_node | related_node",\n'
            '        "module": "所属模块名（如 tree_binary_tree）",\n'
            '        "knowledgeNodeRefs": ["KB/..."],\n'
            '        "summary": "1-2 句节点说明（可为空）"\n'
            "      }\n"
            "    ],\n"
            '    "edges": [\n'
            "      {\n"
            '        "id": "边标识（如 e_1）",\n'
            '        "source": "源节点 id",\n'
            '        "target": "目标节点 id",\n'
            '        "relation": "prerequisite | next_learning_node | related | contains | contrast | application | transition",\n'
            '        "label": "关系说明（可为空，如"前置知识"、"对比关系"）"\n'
            "      }\n"
            "    ]\n"
            "  },\n"
            '  "citations": [{"citationId": "cit_1", ...}]\n'
            "}\n\n"
            "## 约束\n"
            "1. 必须基于提供的知识源片段中的 course_fact_node_id 和知识节点关系来构建，"
            "不要编造未出现在知识源中的节点.\n"
            "2. focusNodeId 必须等于知识源中的 course_fact_node_id 或 studentRequestedPrompt 指定的聚焦节点.\n"
            "3. nodes 至少包含 1 个当前节点，可以包含前置知识、后续知识点和相关概念的节点和分组.\n"
            "4. 每个节点必须有 id 和 label，label 不超过 30 字.\n"
            "5. kind 只允许 current_node、prerequisite、next_node、related_node.\n"
            "6. edges 的 relation 只允许 prerequisite、next_learning_node、related、contains、contrast、application、transition.\n"
            "7. 边必须引用存在的 source 和 target 节点的 id.\n"
            "8. 可以补充解释性概念分组、对比关系和学习顺序关系，但不能新增课程事实源节点或学习路径节点.\n"
            "9. 所有新增的节点 id 应该使用 KB/ 路径格式，标明它们在知识库中的位置（如果存在）；"
            "如果 LLM 补充的节点没有对应的 KB 路径，请用 descriptive_id 格式如 group_concept_prefix 作为 id.\n"
            "10. citations 只引用知识源中提供的 citationId，缺少可追溯来源时不得伪造 citation.\n"
            "11. title 要总结本次生成内容；如果学生提供了标题，title 可沿用该标题.\n"
            "12. 生成的图谱应当适合图形展示，是围绕当前学习节点的思维导图，而不是纯文本总结或简单课程节点列表.\n"
            "13. 不要新增学习路径节点、修改课程事实源或把生成的节点写回结构化知识库."
        ),
    }
    return prompts.get(
        resource_type,
        "你是一位 408 数据结构备考学习辅助专家。根据提供的上下文生成学习资源。"
    )


def _build_llm_user_prompt(
    generation_context: dict[str, Any],
    resource_type: str,
) -> str:
    """Construct the user prompt JSON for LLM generation."""
    context_for_llm = {
        "nodeTitle": generation_context.get("nodeTitle", ""),
        "nodeModule": generation_context.get("nodeModule", ""),
        "studentProfileSummary": generation_context.get("studentProfileSummary", ""),
        "practiceResultsSummary": generation_context.get("practiceResultsSummary", []),
        "knowledgeSourceSegments": [
            {"segmentId": s["segmentId"], "label": s["label"]}
            for s in generation_context.get("knowledgeSourceSegments", [])
        ],
        "citationCandidates": generation_context.get("citationCandidates", []),
        "packResourceSummary": generation_context.get("packResourceSummary", []),
        "studentProvidedTitle": generation_context.get("userTitle") or "",
        "studentRequestedPrompt": generation_context.get("userPrompt") or "",
    }

    # For weakness_list, include more practice detail and knowledgeNodeRefs for tagging
    if resource_type in (
        ResourceStudioItemType.WEAKNESS_LIST.value,
        ResourceStudioItemType.MISTAKE_ANALYSIS.value,
    ):
        context_for_llm["practiceResultsSummary"] = generation_context.get(
            "practiceResultsSummary", []
        )

    if resource_type == ResourceStudioItemType.WEAKNESS_LIST.value:
        # Pass the full course fact refs so the LLM can tag weaknesses with any
        # valid knowledge node, not just the current node's refs.
        context_for_llm["knowledgeNodeRefs"] = _get_all_course_knowledge_refs()

    if resource_type == ResourceStudioItemType.KNOWLEDGE_STRUCTURE.value:
        # Pass course_fact_node_id for focus node anchoring
        context_for_llm["courseFactNodeId"] = generation_context.get("courseFactNodeId", "")

    prompt_json = json.dumps(context_for_llm, ensure_ascii=False, indent=2)
    if generation_context.get("userPrompt"):
        return (
            "下面 JSON 中的 studentRequestedPrompt 是学生对本次资源生成的额外要求。"
            "studentProvidedTitle 是学生自定义资源名；若为空，请根据 studentRequestedPrompt 和生成内容总结一个简短 title。"
            "请尽量满足这些要求，但不得违反系统提示里的 JSON 输出格式、知识源约束和 citation 规则。\n\n"
            f"{prompt_json}"
        )

    return prompt_json


def _recommendation_reason(
    resource_type: str,
    db: Session,
    session_id: UUID,
    node_id: UUID,
) -> str | None:
    """Return a human-readable recommendation reason for LLM resource types."""
    node = db.get(LearningPathNode, node_id)
    node_title = node.title if node else ""
    reasons = {
        ResourceStudioItemType.REVIEW_OUTLINE.value: (
            f"当前节点「{node_title}」概念较多，建议生成复习提纲巩固理解"
        ),
        ResourceStudioItemType.FLASH_CARDS.value: (
            f"当前节点「{node_title}」包含关键定义，建议生成记忆卡片加强记忆"
        ),
        ResourceStudioItemType.WEAKNESS_LIST.value: "建议根据练习表现生成薄弱点分析，发现知识盲区",
        ResourceStudioItemType.MISTAKE_ANALYSIS.value: (
            "已有代码练习记录，建议生成错题卡点解析帮助查漏补缺"
        ),
        ResourceStudioItemType.CONCEPT_EXPLANATION.value: (
            f"围绕当前节点「{node_title}」生成一张可复用的补充讲解卡"
        ),
        ResourceStudioItemType.KNOWLEDGE_STRUCTURE.value: (
            f"围绕当前节点「{node_title}」生成一张思维导图，帮助理解知识结构和关系"
        ),
    }
    return reasons.get(resource_type)


def _type_label(resource_type: str) -> str:
    """Return a human-readable label for a resource type."""
    labels = {
        ResourceStudioItemType.MISTAKE_ANALYSIS.value: "错题卡点解析",
        ResourceStudioItemType.REVIEW_OUTLINE.value: "复习提纲",
        ResourceStudioItemType.FLASH_CARDS.value: "记忆卡片",
        ResourceStudioItemType.WEAKNESS_LIST.value: "薄弱点清单",
        ResourceStudioItemType.KNOWLEDGE_STRUCTURE.value: "知识结构图",
        ResourceStudioItemType.CONCEPT_EXPLANATION.value: "补充讲解卡",
    }
    return labels.get(resource_type, resource_type)


def _validate_concept_explanation_content(
    content: dict[str, Any],
    citations: list[dict[str, Any]],
) -> None:
    required = ("title", "summary", "explanation", "key_points")
    missing = [key for key in required if not content.get(key)]
    if missing:
        raise ResourceStudioGenerationError(
            f"concept_explanation missing required fields: {', '.join(missing)}"
        )
    key_points = content.get("key_points")
    if not isinstance(key_points, list) or not key_points:
        raise ResourceStudioGenerationError("concept_explanation key_points must be a non-empty list")
    if not citations:
        raise ResourceStudioGenerationError("concept_explanation requires at least one citation")

    forbidden = {
        "quiz",
        "mastery_delta",
        "profile_patch",
        "path_change",
        "completion_gate",
        "difficulty_score",
    }
    present_forbidden = sorted(forbidden.intersection(content))
    if present_forbidden:
        raise ResourceStudioGenerationError(
            f"concept_explanation contains forbidden fields: {', '.join(present_forbidden)}"
        )


_VALID_KS_NODE_KINDS: frozenset[str] = frozenset({
    "current_node", "prerequisite", "next_node", "related_node",
})

_VALID_KS_EDGE_RELATIONS: frozenset[str] = frozenset({
    "prerequisite", "next_learning_node", "related",
    "contains", "contrast", "application", "transition",
})

_MAX_KS_NODES = 50
_MAX_KS_EDGES = 80
_MAX_LABEL_LENGTH = 30


def _validate_knowledge_structure_content(
    content: dict[str, Any],
) -> dict[str, Any]:
    """Validate and sanitize LLM-generated knowledge structure content.

    Returns the sanitized content dict. Raises ``ResourceStudioGenerationError``
    if content is completely unusable.

    * Validates ``focusNodeId`` is a non-empty string.
    * Validates ``nodes`` is a non-empty list.
    * Drops nodes with missing id / label / invalid kind.
    * Drops edges referencing non-existent or dropped nodes.
    * Drops edges with unknown relation.
    * Truncates labels exceeding ``_MAX_LABEL_LENGTH``.
    * Caps total nodes at ``_MAX_KS_NODES`` and edges at ``_MAX_KS_EDGES``.
    """
    focus_node_id = content.get("focusNodeId", "")
    if not isinstance(focus_node_id, str) or not focus_node_id.strip():
        raise ResourceStudioGenerationError(
            "knowledge_structure content missing required 'focusNodeId'"
        )

    raw_nodes = content.get("nodes", [])
    if not isinstance(raw_nodes, list) or not raw_nodes:
        raise ResourceStudioGenerationError(
            "knowledge_structure content must contain a non-empty 'nodes' list"
        )

    # Validate and sanitize nodes
    validated_nodes: list[dict[str, Any]] = []
    for i, n in enumerate(raw_nodes):
        if not isinstance(n, dict):
            logger.warning("knowledge_structure nodes[%s] is not a dict, dropping", i)
            continue
        node_id = n.get("id", "")
        label = n.get("label", "")
        kind = n.get("kind", "")
        if not isinstance(node_id, str) or not node_id.strip():
            logger.warning("knowledge_structure nodes[%s] missing id, dropping", i)
            continue
        if not isinstance(label, str) or not label.strip():
            logger.warning("knowledge_structure nodes[%s] missing label, dropping", i)
            continue
        if kind not in _VALID_KS_NODE_KINDS:
            logger.warning(
                "knowledge_structure nodes[%s] unknown kind '%s', using 'related_node'",
                i, kind,
            )
            kind = "related_node"
        # Truncate long labels
        label = label.strip()[:_MAX_LABEL_LENGTH]
        validated_nodes.append({
            "id": node_id.strip(),
            "label": label,
            "kind": kind,
            "module": (n.get("module") or "").strip()[:64],
            "knowledgeNodeRefs": [
                r for r in (n.get("knowledgeNodeRefs") or [])
                if isinstance(r, str) and r.strip()
            ],
            "summary": (n.get("summary") or "").strip()[:200] or None,
        })

    if not validated_nodes:
        raise ResourceStudioGenerationError(
            "knowledge_structure content has no valid nodes after validation"
        )

    # ── Cap nodes BEFORE building valid_node_ids ──────────────────────────
    # This ensures edges referencing truncated nodes are also dropped.
    validated_nodes = validated_nodes[:_MAX_KS_NODES]

    # Rebuild valid node IDs from the capped set
    valid_node_ids: set[str] = {n["id"] for n in validated_nodes}

    # Validate and sanitize edges against the capped node set
    raw_edges = content.get("edges", [])
    if not isinstance(raw_edges, list):
        raw_edges = []

    validated_edges: list[dict[str, Any]] = []
    for i, e in enumerate(raw_edges):
        if not isinstance(e, dict):
            logger.warning("knowledge_structure edges[%s] is not a dict, dropping", i)
            continue
        source = e.get("source", "")
        target = e.get("target", "")
        relation = e.get("relation", "")
        if source not in valid_node_ids:
            logger.warning(
                "knowledge_structure edges[%s] source '%s' not in capped valid nodes, dropping",
                i, source,
            )
            continue
        if target not in valid_node_ids:
            logger.warning(
                "knowledge_structure edges[%s] target '%s' not in capped valid nodes, dropping",
                i, target,
            )
            continue
        if relation not in _VALID_KS_EDGE_RELATIONS:
            logger.warning(
                "knowledge_structure edges[%s] unknown relation '%s', using 'related'",
                i, relation,
            )
            relation = "related"
        edge_label = (e.get("label") or "").strip()[:_MAX_LABEL_LENGTH] or None
        validated_edges.append({
            "id": (e.get("id") or f"e_{i}").strip()[:64],
            "source": source,
            "target": target,
            "relation": relation,
            "label": edge_label,
        })

    # Cap edges (after node-cap already applied)
    validated_edges = validated_edges[:_MAX_KS_EDGES]

    return {
        "focusNodeId": focus_node_id.strip(),
        "nodes": validated_nodes,
        "edges": validated_edges,
    }


def _get_all_course_knowledge_refs() -> list[str]:
    """Return the set of all unique ``knowledge_node_refs`` across all course fact nodes.

    This is the authoritative pool for ``weakness_list`` ``knowledgeTags`` validation:
    any ref that exists on any course fact node is a valid knowledge tag. The pool
    is wider than the current node's refs alone, allowing the LLM to reference
    prerequisite or related knowledge when analyzing weaknesses.
    """
    from app.services.course_fact_loader import get_course_fact_loader

    loader = get_course_fact_loader()
    seen: set[str] = set()
    for node in loader.all_nodes():
        seen.update(node.knowledge_node_refs)
    return sorted(seen)


def _validate_and_enrich_weakness_content(
    content: dict[str, Any],
    valid_knowledge_node_refs: list[str],
) -> dict[str, Any]:
    """Validate and enrich a weakness_list content dict.

    1. Validate ``weaknessPoints`` is a non-empty list.
    2. For each point:
       - ``point`` must be a non-empty string.
       - ``knowledgeTags`` must be a non-empty list where every element is
         in ``valid_knowledge_node_refs``.
       - ``patternTags`` (if present) must be a list where every element
         matches the ``PATTERN/...`` format.
    3. Inject stable version-internal ``weaknessPointId`` (wp_01, wp_02, …).

    Raises ``ResourceStudioGenerationError`` on any validation failure.
    """
    points = content.get("weaknessPoints")
    if not isinstance(points, list) or not points:
        raise ResourceStudioGenerationError(
            "weakness_list content must contain a non-empty 'weaknessPoints' list"
        )

    for i, wp in enumerate(points):
        if not isinstance(wp, dict):
            raise ResourceStudioGenerationError(
                f"weaknessPoints[{i}] is not a dict"
            )

        # point must be a non-empty string
        point = wp.get("point")
        if not isinstance(point, str) or not point.strip():
            raise ResourceStudioGenerationError(
                f"weaknessPoints[{i}] missing or empty 'point'"
            )

        # knowledgeTags must be non-empty and from valid refs
        ktags = wp.get("knowledgeTags")
        if not isinstance(ktags, list) or not ktags:
            raise ResourceStudioGenerationError(
                f"weaknessPoints[{i}] missing or empty 'knowledgeTags'"
            )
        for tag in ktags:
            if not isinstance(tag, str) or not tag.strip():
                raise ResourceStudioGenerationError(
                    f"weaknessPoints[{i}] contains empty or non-string knowledgeTag"
                )
            if tag not in valid_knowledge_node_refs:
                raise ResourceStudioGenerationError(
                    f"weaknessPoints[{i}] knowledgeTag '{tag}' is not a valid "
                    f"knowledge_node_ref (must be one of: {valid_knowledge_node_refs})"
                )

        # patternTags (optional) must be PATTERN/... format
        ptags = wp.get("patternTags")
        if ptags is not None:
            if not isinstance(ptags, list):
                raise ResourceStudioGenerationError(
                    f"weaknessPoints[{i}] 'patternTags' must be a list if present"
                )
            for tag in ptags:
                if not isinstance(tag, str) or not tag.startswith("PATTERN/"):
                    raise ResourceStudioGenerationError(
                        f"weaknessPoints[{i}] patternTag '{tag}' must start with 'PATTERN/'"
                    )

        # Inject weaknessPointId (wp_01, wp_02, ...)
        wp["weaknessPointId"] = f"wp_{i + 1:02d}"

    # Inject the enriched list back
    content["weaknessPoints"] = points
    return content


# ---------------------------------------------------------------------------
# Version read helper
# ---------------------------------------------------------------------------


def _build_version_read(orm_version: ResourceStudioVersion) -> ResourceStudioVersionRead:
    """Map an ORM ResourceStudioVersion to the read schema."""
    citations = None
    if orm_version.citations:
        citations = [
            StudioCitation(
                citationId=c.get("citationId", ""),
                sourceType=c.get("sourceType", ""),
                sourceRef=c.get("sourceRef", ""),
                label=c.get("label", ""),
                snippet=c.get("snippet", ""),
                locator=StudioCitationLocator(
                    kind=c.get("locator", {}).get("kind", "segment"),
                    sourceId=c.get("locator", {}).get("sourceId", ""),
                    segmentId=c.get("locator", {}).get("segmentId", ""),
                ),
            )
            for c in (orm_version.citations or [])
        ]

    return ResourceStudioVersionRead(
        versionId=str(orm_version.id),
        type=orm_version.resource_type,
        version=orm_version.version,
        status=orm_version.generation_status,
        title=orm_version.title,
        content=orm_version.content or {},
        citations=citations,
        generationSource=orm_version.generation_source,
        agentRunId=str(orm_version.agent_run_id) if orm_version.agent_run_id else None,
        createdAt=orm_version.created_at,
    )


def _build_feedback_read(row: ResourceStudioVersionFeedback) -> ResourceStudioVersionFeedbackRead:
    return ResourceStudioVersionFeedbackRead(
        id=str(row.id),
        learningSessionId=str(row.learning_session_id),
        learningPathNodeId=str(row.learning_path_node_id),
        resourceType=row.resource_type,
        versionId=str(row.resource_studio_version_id),
        helpfulness=row.helpfulness,
        perceivedDifficulty=row.perceived_difficulty,
        qualityIssues=list(row.quality_issues or []),
        comment=row.comment,
        createdAt=row.created_at,
        updatedAt=row.updated_at,
    )


def _build_version_read_from_content(
    resource_type: str,
    title: str,
    content: dict[str, Any],
    generation_source: str,
) -> ResourceStudioVersionRead:
    """Build a synthetic ResourceStudioVersionRead for non-DB types (e.g. knowledge_structure)."""
    return ResourceStudioVersionRead(
        versionId=str(uuid4()),
        type=resource_type,
        version=1,
        status="ready",
        title=title,
        content=content,
        citations=None,
        generationSource=generation_source,
        agentRunId=None,
        createdAt=datetime.now(timezone.utc),
    )
