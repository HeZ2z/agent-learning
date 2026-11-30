"""Practice submission service — grading, state management, and next-action projection.

Handles:
- Item-level validation against course fact source practice configs
- Synchronous grading for quiz and code_case items
- Placeholder code_lab grading (v1.0: code presence check)
- Best-score tracking and node status transitions
- nextAction / nextActionTargetNodeId computation
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models.runtime import (
    LearningPathNode,
    LearningPathNodeCompletionMode,
    LearningPathNodeStatus,
    LearningSession,
    PracticeSubmission,
    PracticeSubmissionStatus,
)
from app.services.learning_sessions import get_learning_session_view
from app.services.practice_config import PracticeConfigLoader, PracticeItem
from app.services.resource_generation import ResourceGenerationService

# ── Domain types ────────────────────────────────────────────────────


@dataclass(frozen=True)
class PracticeItemAnswer:
    """One submitted practice item from the student."""

    item_id: str
    type: str
    answers: list[dict[str, str]] | None = None  # for practice_quiz
    code: str | None = None  # for code_case, code_lab


@dataclass(frozen=True)
class PracticeSubmissionInput:
    """Full practice submission payload from the student."""

    items: list[PracticeItemAnswer]


@dataclass(frozen=True)
class PracticeSubmissionResult:
    """Result returned to the route layer after processing a submission."""

    submission_id: UUID
    status: str
    total_score: int | None
    breakdown: list[dict[str, Any]] | None
    next_action: str
    next_action_target_node_id: str | None
    session: dict[str, Any] | None = None  # optional session projection


# ── Exception ───────────────────────────────────────────────────────


class PracticeValidationError(Exception):
    """Raised when a practice submission fails validation.

    Carries machine-readable error code, human message, and details dict
    for the route layer to map to an HTTP error response.
    """

    def __init__(
        self,
        error: str,
        message: str,
        details: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(message)
        self.error = error
        self.message = message
        self.details = details or {}


# ── Main entry point ───────────────────────────────────────────────


def submit_practice(
    db: Session,
    session_id: UUID,
    node_id: UUID,
    input_data: PracticeSubmissionInput,
    practice_config_loader: PracticeConfigLoader,
    resource_generation: ResourceGenerationService,
    judge_adapter: Any = None,  # noqa: ANN401 — reserved for future code_lab judge
) -> PracticeSubmissionResult:
    """Submit a practice attempt for a learning path node.

    Steps:
    1. Validate session & node existence.
    2. Validate node is not locked and belongs to the session's path.
    3. Load practice config from course fact source.
    4. Validate submitted items (no extra/missing, types match).
    5. Grade each item synchronously.
    6. Persist ``PracticeSubmission``.
    7. Update node ``best_score`` and, if passing, node ``status``.
    8. Compute next action.
    """
    # ── 1. Session ──────────────────────────────────────────────
    session = db.get(LearningSession, session_id)
    if session is None:
        raise PracticeValidationError(
            error="LEARNING_SESSION_NOT_FOUND",
            message="学习会话不存在。",
            details={"sessionId": str(session_id)},
        )

    # ── 2. Node ─────────────────────────────────────────────────
    node = db.get(LearningPathNode, node_id)
    if node is None:
        raise PracticeValidationError(
            error="PATH_NODE_NOT_FOUND",
            message="学习节点不存在。",
            details={"nodeId": str(node_id)},
        )
    if (
        session.current_learning_path_id is not None
        and node.learning_path_id != session.current_learning_path_id
    ):
        raise PracticeValidationError(
            error="PATH_NODE_NOT_FOUND",
            message="节点不属于当前学习路径。",
            details={"nodeId": str(node_id)},
        )

    if node.status == LearningPathNodeStatus.LOCKED.value:
        raise PracticeValidationError(
            error="PATH_NODE_LOCKED",
            message="该节点当前不可访问。",
            details={"nodeId": str(node_id)},
        )

    # ── 3. Practice config ──────────────────────────────────────
    config = practice_config_loader.find_config_by_refs(node.knowledge_node_refs)
    if config is None:
        raise PracticeValidationError(
            error="PRACTICE_SUBMISSION_VALIDATION_FAILED",
            message="未找到匹配的练习配置。",
            details={"knowledgeNodeRefs": list(node.knowledge_node_refs)},
        )

    config_items_by_id: dict[str, PracticeItem] = {item.id: item for item in config.practice_items}
    submitted_items_by_id: dict[str, PracticeItemAnswer] = {
        item.item_id: item for item in input_data.items
    }

    # ── 4. Validate items ───────────────────────────────────────
    _validate_items(config_items_by_id, submitted_items_by_id)

    # ── 5. Grade ────────────────────────────────────────────────
    breakdown: list[dict[str, Any]] = []
    total_score = 0
    has_code_lab = False

    for config_item in config.practice_items:
        submitted_item = submitted_items_by_id[config_item.id]

        if config_item.type == "practice_quiz":
            score = _grade_quiz(submitted_item, config_item)
        elif config_item.type == "code_case":
            score = _grade_code_presence(submitted_item, config_item)
        elif config_item.type == "code_lab":
            has_code_lab = True
            score = _grade_code_presence(submitted_item, config_item)
        else:
            score = 0

        breakdown.append({
            "itemId": config_item.id,
            "type": config_item.type,
            "score": score,
            "maxScore": config_item.max_score,
        })
        total_score += score

    # ── 6. Persist PracticeSubmission ───────────────────────────
    completion_mode = (
        node.completion_mode
        if node.completion_mode
        else LearningPathNodeCompletionMode.MAINLINE.value
    )

    is_passing = total_score >= 60  # hardcoded threshold for v1.0

    submission = PracticeSubmission(
        learning_session_id=session_id,
        learning_path_node_id=node_id,
        status=PracticeSubmissionStatus.COMPLETED.value,
        total_score=total_score,
        breakdown=breakdown,
        submitted_payload={
            "items": [
                {
                    "itemId": item.item_id,
                    "type": item.type,
                    "hasAnswers": item.answers is not None,
                    "hasCode": item.code is not None,
                }
                for item in input_data.items
            ]
        },
        completion_mode_at_submission=completion_mode,
    )
    db.add(submission)
    db.flush()

    # ── 7. Update node best_score & status ──────────────────────
    old_status = node.status
    if node.best_score is None or total_score > node.best_score:
        node.best_score = total_score

    if is_passing and old_status != LearningPathNodeStatus.COMPLETED.value:
        node.status = LearningPathNodeStatus.COMPLETED.value

        # Unlock the next mainline node so open_next_node target is usable.
        next_node = _unlock_next_mainline_node(db, node)

    # ── 8. Compute next action ──────────────────────────────────
    next_action, next_target = _compute_next_action(
        db, session, node, is_passing, completion_mode,
    )

    db.commit()

    session_view = get_learning_session_view(db, session_id)

    return PracticeSubmissionResult(
        submission_id=submission.id,
        status=submission.status,
        total_score=total_score,
        breakdown=breakdown,
        next_action=next_action,
        next_action_target_node_id=next_target,
        session=session_view,
    )


# ── Queries ────────────────────────────────────────────────────────


def get_submission(db: Session, submission_id: UUID) -> PracticeSubmission | None:
    """Return a single practice submission by ID."""
    return db.get(PracticeSubmission, submission_id)


def list_submissions(
    db: Session,
    session_id: UUID,
    node_id: UUID,
    page: int = 1,
    page_size: int = 10,
) -> tuple[list[PracticeSubmission], int]:
    """Return a paginated list of practice submissions for a node.

    Returns ``(items, total_count)`` sorted by ``created_at`` descending.
    """
    base = select(PracticeSubmission).where(
        PracticeSubmission.learning_session_id == session_id,
        PracticeSubmission.learning_path_node_id == node_id,
    )

    total = db.scalar(select(func.count()).select_from(base.subquery())) or 0

    offset = (page - 1) * page_size
    items = list(
        db.scalars(
            base.order_by(PracticeSubmission.created_at.desc())
            .offset(offset)
            .limit(page_size)
        ).all()
    )
    return items, total


# ── Internal helpers ───────────────────────────────────────────────


def _validate_items(
    config_items: dict[str, PracticeItem],
    submitted_items: dict[str, PracticeItemAnswer],
) -> None:
    """Validate submitted items against the practice config.

    Raises ``PracticeValidationError`` for:
    - Extra item IDs not in the config.
    - Missing item IDs required by the config.
    - Type mismatches between submitted and config items.
    """
    submitted_ids = set(submitted_items.keys())
    config_ids = set(config_items.keys())

    extra = submitted_ids - config_ids
    missing = config_ids - submitted_ids

    if extra:
        raise PracticeValidationError(
            error="PRACTICE_SUBMISSION_VALIDATION_FAILED",
            message="提交包含多余的练习项。",
            details={"extraItemIds": sorted(extra)},
        )
    if missing:
        raise PracticeValidationError(
            error="PRACTICE_SUBMISSION_VALIDATION_FAILED",
            message="提交缺少必交的练习项。",
            details={"missingItemIds": sorted(missing)},
        )

    for item_id, submitted in submitted_items.items():
        expected_type = config_items[item_id].type
        if submitted.type != expected_type:
            raise PracticeValidationError(
                error="PRACTICE_ITEM_TYPE_MISMATCH",
                message=f"练习项 {item_id} 的类型不匹配。",
                details={
                    "itemId": item_id,
                    "expectedType": expected_type,
                    "receivedType": submitted.type,
                },
            )


def _grade_quiz(submitted: PracticeItemAnswer, config_item: PracticeItem) -> int:
    """Grade a quiz item by matching submitted answers against correct answers.

    Score = (correct_count / total_questions) * max_score, rounded to int.
    """
    if not config_item.questions or not submitted.answers:
        return 0

    config_answers: dict[str, str] = {}
    for q in config_item.questions:
        if q.correct_answer is not None:
            config_answers[q.question_id] = q.correct_answer

    if not config_answers:
        return 0

    submitted_map: dict[str, str] = {}
    for answer in submitted.answers:
        qid = answer.get("questionId", "")
        ans = answer.get("answer", "")
        if qid:
            submitted_map[qid] = ans

    correct = sum(
        1 for qid, ans in config_answers.items() if submitted_map.get(qid) == ans
    )
    total = len(config_answers)

    if total == 0:
        return 0

    return round((correct / total) * config_item.max_score)


def _grade_code_presence(submitted: PracticeItemAnswer, config_item: PracticeItem) -> int:
    """Grade a code_case/code_lab item by code presence.

    v1.0: returns max_score if code is non-empty, 0 otherwise.
    """
    if submitted.code and submitted.code.strip():
        return config_item.max_score
    return 0


def _compute_next_action(
    db: Session,
    session: LearningSession,
    node: LearningPathNode,
    is_passing: bool,
    completion_mode: str,  # noqa: ARG001 — reserved for completion_mode branching
) -> tuple[str, str | None]:
    """Derive nextAction and nextActionTargetNodeId.

    Priority:
    1. Any passing attempt advances to the next mainline node or path_completed.
    2. Otherwise → continue_node_practice.
    """
    if is_passing:
        # Look for the next mainline node further down the path
        next_node = db.scalar(
            select(LearningPathNode).where(
                LearningPathNode.learning_path_id == node.learning_path_id,
                LearningPathNode.position > node.position,
                LearningPathNode.status.in_([
                    LearningPathNodeStatus.LOCKED.value,
                    LearningPathNodeStatus.AVAILABLE.value,
                ]),
            ).order_by(LearningPathNode.position).limit(1)
        )
        if next_node is not None:
            return "open_next_node", str(next_node.id)
        return "path_completed", None

    return "continue_node_practice", str(node.id)


def get_node_practice_view(
    db: Session,
    session_id: UUID,
    node_id: UUID,
    practice_config_loader: PracticeConfigLoader,
    course_fact_loader: Any,  # CourseFactLoader — avoid direct import to prevent circular deps
) -> dict[str, Any]:
    """Return the practice view for a path node (read model for the frontend practice page).

    Looks up the LearningPathNode → CourseFactNode → PracticeConfig,
    and transforms into a frontend-friendly projection without internal fields.
    """
    session = db.get(LearningSession, session_id)
    if session is None:
        raise LookupError("learning session not found")

    if session.current_learning_path_id is None:
        raise LookupError("learning session has no learning path")

    node = db.get(LearningPathNode, node_id)
    if node is None:
        raise LookupError("path node not found")

    if node.learning_path_id != session.current_learning_path_id:
        raise LookupError("path node does not belong to the current session's learning path")

    if node.course_fact_node_id is None:
        raise LookupError("path node has no course_fact_node_id")

    fact_node = course_fact_loader.get_node(node.course_fact_node_id)
    if fact_node is None or not fact_node.knowledge_node_refs:
        raise LookupError("course fact node or knowledge refs not found")

    config = practice_config_loader.get_config(fact_node.knowledge_node_refs[0])
    if config is None:
        raise LookupError("practice config not found")

    # Determine which code item type to include based on template_anchor
    anchor_code_type: str | None = None
    if fact_node.template_anchor is not None:
        anchor_code_type = fact_node.template_anchor.resource_type.value  # "code_lab" or "code_case"

    items: list[dict[str, Any]] = []
    for item in config.practice_items:
        # Filter out code_case if anchor is code_lab, and vice versa
        if anchor_code_type == "code_lab" and item.type == "code_case":
            continue
        if anchor_code_type == "code_case" and item.type == "code_lab":
            continue

        questions = None
        if item.questions is not None:
            questions = [
                {
                    "questionId": q.question_id,
                    "prompt": q.prompt,
                    "options": q.options,
                }
                for q in item.questions
            ]

        # Project examples (code_lab) into dict list
        examples = None
        if item.examples is not None:
            examples = [
                {
                    "name": e.name,
                    "input": e.input,
                    "expected": e.expected,
                    "explanation": e.explanation,
                }
                for e in item.examples
            ]

        items.append({
            "id": item.id,
            "type": item.type,
            "maxScore": item.max_score,
            "questions": questions,
            "stub": item.stub,
            "spec": item.spec,
            # New code_lab projections (always present, None for non-code_lab)
            "prompt": item.prompt,
            "description": item.description,
            "languageOptions": item.language_options,
            "starterCode": item.starter_code,
            "examples": examples,
            "constraints": item.constraints,
        })

    return {
        "nodeId": str(node.id),
        "title": node.title,
        "items": items,
        "passingScore": 60,
    }


def _unlock_next_mainline_node(
    db: Session,
    completed_node: LearningPathNode,
) -> LearningPathNode | None:
    """Unlock the next mainline node after the current node passed practice.

    Only acts on nodes that are currently ``locked``; skips
    ``review_backfill`` nodes.  This keeps the session projection's
    ``accessible`` flag and the ``open`` endpoint in sync.
    """
    next_node = db.scalar(
        select(LearningPathNode).where(
            LearningPathNode.learning_path_id == completed_node.learning_path_id,
            LearningPathNode.position > completed_node.position,
            LearningPathNode.status == LearningPathNodeStatus.LOCKED.value,
            LearningPathNode.completion_mode == LearningPathNodeCompletionMode.MAINLINE.value,
        ).order_by(LearningPathNode.position).limit(1)
    )
    if next_node is not None:
        next_node.status = LearningPathNodeStatus.AVAILABLE.value
    return next_node
