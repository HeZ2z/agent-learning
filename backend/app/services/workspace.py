"""Workspace projection services for the learning page."""

import logging
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

logger = logging.getLogger(__name__)

from app.models.runtime import (
    CodeLabSubmission,
    LearningPack,
    LearningPathNode,
    LearningSession,
    ResourceItem,
    ResourceType,
)
from app.services.learning_sessions import (
    compute_next_action,
    get_learning_session_view,
    _has_valid_code_lab_verdict,
)
from app.services.resource_studio import get_resource_studio_view

# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------


def get_workspace(db: Session, session_id: UUID) -> dict[str, Any]:
    """Build the full workspace projection for the learning page.

    Returns None-like via LookupError when the session does not exist.
    """
    learning_session = db.get(LearningSession, session_id)
    if learning_session is None:
        raise LookupError("learning session not found")

    session_view = get_learning_session_view(db, session_id)
    if session_view is None:
        raise LookupError("session view could not be built")

    pack = _get_current_pack(db, learning_session)
    knowledge_panel = _build_knowledge_panel(db, pack)
    resource_panel = _build_resource_panel(db, pack)
    action_state = _build_action_state(db, learning_session, pack)
    node_summary = _build_node_summary(db, pack)
    practice_panel = _build_practice_panel(db, pack)
    feedback_state = _build_feedback_state(db, learning_session, pack, action_state, practice_panel)
    resource_studio = _build_resource_studio_projection(db, session_id, pack)

    return {
        "session": session_view,
        "knowledgePanel": knowledge_panel,
        "resourcePanel": resource_panel,
        "actionState": action_state,
        "nodeSummary": node_summary,
        "practicePanel": practice_panel,
        "feedbackState": feedback_state,
        "resourceStudio": resource_studio,
    }


def complete_learning(
    db: Session,
    session_id: UUID,
    learning_path_node_id: UUID,
) -> dict[str, Any]:
    """Mark the current learning node as complete (student-triggered).

    Does NOT introduce a new persisted session state.
    Records the completion event in orchestrator_context so the workspace
    projection can reflect that learning has been completed.

    Raises LookupError for missing session or mismatched node.
    """
    learning_session = db.get(LearningSession, session_id)
    if learning_session is None:
        raise LookupError("learning session not found")

    pack = _get_current_pack(db, learning_session)
    if pack is None:
        raise LookupError("no current learning pack found")

    if pack.learning_path_node_id != learning_path_node_id:
        raise LookupError(
            "learning_path_node_id does not match the current learning pack"
        )

    # Record completion in orchestrator_context
    orchestrator_ctx = dict(learning_session.orchestrator_context)
    completed_nodes = list(orchestrator_ctx.get("completedLearningNodeIds", []))
    node_id_str = str(learning_path_node_id)
    if node_id_str not in completed_nodes:
        completed_nodes.append(node_id_str)
    orchestrator_ctx["completedLearningNodeIds"] = completed_nodes
    learning_session.orchestrator_context = orchestrator_ctx
    db.commit()

    # Return refreshed workspace
    workspace = get_workspace(db, session_id)

    return {
        "status": "completed",
        "workspace": workspace,
    }


# ---------------------------------------------------------------------------
# Private helpers
# ---------------------------------------------------------------------------


def _get_current_pack(
    db: Session,
    learning_session: LearningSession,
) -> LearningPack | None:
    """Return the current LearningPack, or None if none is set."""
    pack_id = learning_session.current_learning_pack_id
    if pack_id is None:
        return None
    return db.get(LearningPack, pack_id)


def _get_pack_for_node(
    db: Session,
    learning_session: LearningSession,
    learning_path_node_id: UUID,
) -> LearningPack | None:
    """Return the session pack for a specific learning path node."""
    return db.scalar(
        select(LearningPack).where(
            LearningPack.learning_session_id == learning_session.id,
            LearningPack.learning_path_node_id == learning_path_node_id,
        )
    )


def _build_knowledge_panel(
    db: Session,
    pack: LearningPack | None,
) -> dict[str, Any]:
    """Build the knowledge panel from KNOWLEDGE_CARD resources in the pack."""
    if pack is None:
        return {"currentNodeId": None, "cards": []}

    node_id = str(pack.learning_path_node_id)

    cards = list(
        db.scalars(
            select(ResourceItem).where(
                ResourceItem.learning_pack_id == pack.id,
                ResourceItem.type == ResourceType.KNOWLEDGE_CARD,
            ).order_by(ResourceItem.position)
        ).all()
    )

    card_views = []
    for card in cards:
        content = card.content or {}
        view: dict[str, Any] = {
            "resourceItemId": str(card.id),
            "title": card.title,
            "type": card.type.value,
        }
        if "concepts" in content:
            view["concepts"] = content["concepts"]
        if "commonPitfalls" in content:
            view["commonPitfalls"] = content["commonPitfalls"]
        card_views.append(view)

    return {
        "currentNodeId": node_id,
        "cards": card_views,
    }


def _build_resource_panel(
    db: Session,
    pack: LearningPack | None,
) -> dict[str, Any]:
    """Build the resource panel from the current pack."""
    if pack is None:
        return {
            "generationSource": None,
            "fallbackReason": None,
            "resources": [],
        }

    resources = list(
        db.scalars(
            select(ResourceItem)
            .where(ResourceItem.learning_pack_id == pack.id)
            .order_by(ResourceItem.position)
        ).all()
    )

    resource_views = []
    for resource in resources:
        content = resource.content or {}
        view: dict[str, Any] = {
            "resourceItemId": str(resource.id),
            "type": resource.type.value,
            "title": resource.title,
            "sourceRefs": resource.source_refs,
            "completionStatus": resource.completion_status,
        }
        if "summary" in content:
            view["summary"] = content["summary"]
        if "prompt" in content:
            view["prompt"] = content["prompt"]
        if "functionSignature" in content:
            view["functionSignature"] = content["functionSignature"]
        if resource.type == ResourceType.PERSONALIZED_NOTE:
            if "body" in content:
                view["body"] = content["body"]
            if "focusPoints" in content:
                view["focusPoints"] = content["focusPoints"]
        elif resource.type == ResourceType.KNOWLEDGE_CARD:
            if "concepts" in content:
                view["concepts"] = content["concepts"]
            if "commonPitfalls" in content:
                view["commonPitfalls"] = content["commonPitfalls"]
        elif resource.type == ResourceType.PRACTICE_QUIZ:
            if "questions" in content:
                view["questions"] = content["questions"]
        elif resource.type == ResourceType.MISTAKE_ANALYSIS:
            if "errorModes" in content:
                view["errorModes"] = content["errorModes"]
            if "suggestions" in content:
                view["suggestions"] = content["suggestions"]
        resource_views.append(view)

    return {
        "generationSource": pack.generation_source,
        "fallbackReason": pack.fallback_reason,
        "resources": resource_views,
    }


def _build_action_state(
    db: Session,
    learning_session: LearningSession,
    pack: LearningPack | None,
) -> dict[str, Any]:
    """Build the derived action state flags for the workspace."""
    available_practices: list[str] = []
    can_submit_node_feedback = False
    can_complete_learning = True

    if pack is not None:
        # Determine available practices from pack resources
        resource_types = list(
            db.scalars(
                select(ResourceItem.type).where(
                    ResourceItem.learning_pack_id == pack.id,
                ).distinct()
            ).all()
        )
        if ResourceType.PRACTICE_QUIZ in resource_types:
            available_practices.append("quiz")
        if ResourceType.CODE_LAB in resource_types:
            available_practices.append("code_lab")

        # canSubmitNodeFeedback: true when valid code_lab verdict exists
        can_submit_node_feedback = _has_valid_code_lab_verdict(db, pack.id)

        # canCompleteLearning: true when learning is not yet completed
        orchestrator_ctx = learning_session.orchestrator_context or {}
        completed_nodes = orchestrator_ctx.get("completedLearningNodeIds", [])
        node_id_str = str(pack.learning_path_node_id)
        can_complete_learning = node_id_str not in completed_nodes

    next_action = compute_next_action(db, learning_session)

    return {
        "availablePractices": available_practices,
        "canCompleteLearning": can_complete_learning,
        "canSubmitNodeFeedback": can_submit_node_feedback,
        "nextAction": next_action,
    }


def _build_node_summary(
    db: Session,
    pack: LearningPack | None,
) -> dict[str, Any] | None:
    """Build a minimal node summary for the feedback modal header."""
    if pack is None:
        return None
    node = db.get(LearningPathNode, pack.learning_path_node_id)
    if node is None:
        return None
    return {
        "learningPathNodeId": str(node.id),
        "title": node.title,
        "module": node.module if hasattr(node, "module") else None,
        "status": "active",
    }


def _build_practice_panel(
    db: Session,
    pack: LearningPack | None,
) -> dict[str, Any] | None:
    """Build the practice panel with code_lab resources and latest results."""
    if pack is None:
        return None

    code_labs = list(
        db.scalars(
            select(ResourceItem).where(
                ResourceItem.learning_pack_id == pack.id,
                ResourceItem.type == ResourceType.CODE_LAB,
            ).order_by(ResourceItem.position)
        ).all()
    )

    if not code_labs:
        return {"codeLabs": []}

    code_lab_views = []
    for cl in code_labs:
        content = cl.content or {}
        view: dict[str, Any] = {
            "resourceItemId": str(cl.id),
            "title": cl.title,
            "prompt": content.get("prompt", ""),
            "functionSignature": content.get("functionSignature", ""),
            "sourceRefs": cl.source_refs,
        }

        # Find the latest formal verdict for this code_lab resource
        latest_submission = db.scalars(
            select(CodeLabSubmission)
            .where(
                CodeLabSubmission.resource_item_id == cl.id,
                CodeLabSubmission.passed.isnot(None),
                CodeLabSubmission.judge_error == "",
            )
            .order_by(CodeLabSubmission.created_at.desc())
            .limit(1)
        ).first()

        if latest_submission is not None:
            view["latestResult"] = {
                "submissionId": str(latest_submission.id),
                "passed": latest_submission.passed,
                "judgeError": latest_submission.judge_error or None,
            }
        else:
            view["latestResult"] = None

        code_lab_views.append(view)

    return {"codeLabs": code_lab_views}


def _build_feedback_state(
    db: Session,
    learning_session: LearningSession,
    pack: LearningPack | None,
    action_state: dict[str, Any],
    practice_panel: dict[str, Any] | None,
) -> dict[str, Any] | None:
    """Build the feedback modal state from action_state and practice panel."""
    if pack is None:
        return None

    can_open = bool(action_state.get("canSubmitNodeFeedback", False))

    # Build summary text for the modal header
    node = db.get(LearningPathNode, pack.learning_path_node_id)
    node_title = node.title if node else ""

    code_lab_title = ""
    passed: bool | None = None
    if practice_panel and practice_panel.get("codeLabs"):
        first_cl = practice_panel["codeLabs"][0]
        code_lab_title = first_cl.get("title", "")
        latest = first_cl.get("latestResult")
        if latest is not None:
            passed = latest.get("passed")

    if passed is True:
        result_text = "代码实操已通过，可以提交节点反馈。"
    elif passed is False:
        result_text = "代码实操未通过，建议先查看错题卡点解析后再提交反馈。"
    else:
        result_text = "请先完成代码实操后再提交节点反馈。"

    return {
        "canOpenFeedback": can_open,
        "summary": {
            "nodeTitle": node_title,
            "codeLabTitle": code_lab_title,
            "resultText": result_text,
        },
    }


# ---------------------------------------------------------------------------
# Resource Studio projection (integrated into workspace)
# ---------------------------------------------------------------------------


def _build_resource_studio_projection(
    db: Session,
    session_id: UUID,
    pack: LearningPack | None,
) -> dict[str, Any] | None:
    """Build the resource studio projection for the workspace response.

    Returns None (gracefully) if the pack is None or the studio is unavailable.
    """
    if pack is None:
        return None
    try:
        studio = get_resource_studio_view(db, session_id, pack.learning_path_node_id)
        return studio.model_dump(by_alias=True)
    except Exception:
        logger.warning(
            "Resource studio unavailable for session=%s node=%s",
            session_id,
            pack.learning_path_node_id,
            exc_info=True,
        )
        return None
