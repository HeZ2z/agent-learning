"""Start governance for a generated concept explanation.

The Python Celery worker and the pi convergence path both finish resource
generation by handing the persisted ``ResourceStudioVersion`` to
``GovernanceCoordinator.start_review``.  Keeping that snapshot construction
and failure handling in one place stops the two executors from drifting: the
governance input is an immutable snapshot of the version plus the learning
context that produced it, and a governance boot failure must degrade to
``critic_unavailable`` instead of leaving the version stuck.

Callers own run/task state transitions; this helper only reads the graph,
builds the snapshot, and starts (or reuses) the review.
"""

from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.agent_runtime.orchestration import apply_run_transition
from app.models.resource_studio import GovernanceReview, ResourceStudioVersion
from app.models.runtime import (
    AgentRun,
    AgentRunStatus,
    AgentTask,
    LearningPathNode,
    LearningSession,
)
from app.services.governance import GovernanceCoordinator

logger = logging.getLogger(__name__)


def build_review_input_snapshot(
    db: Session,
    *,
    run: AgentRun,
    task: AgentTask,
    result: dict[str, Any],
    version: ResourceStudioVersion,
) -> dict[str, Any]:
    """Build the immutable review snapshot shared by both executors.

    ``generationTimestamp`` and the run/task ids are intentionally part of the
    snapshot even though they differ per execution; governance hashes the
    whole document for traceability.
    """
    session_obj = db.get(LearningSession, run.learning_session_id)
    node_obj = db.get(LearningPathNode, run.learning_path_node_id)
    return {
        "resourceType": result.get("resourceType"),
        "title": result.get("title"),
        "content": version.content,
        "citations": version.citations,
        "knowledgeNodeTitle": node_obj.title if node_obj else None,
        "knowledgeNodeModule": node_obj.module if node_obj else None,
        "knowledgeNodeRefs": result.get("knowledgeNodeRefs"),
        "studentProfilingContext": session_obj.profiling_context if session_obj else None,
        "generationTimestamp": datetime.now(timezone.utc).isoformat(),
        "agentTaskId": str(task.id),
        "agentRunId": str(run.id),
    }


def start_governance_review(
    db: Session,
    *,
    run: AgentRun,
    task: AgentTask,
    result: dict[str, Any],
    version: ResourceStudioVersion | None = None,
) -> bool:
    """Start (or reuse) the governance review for a generated version.

    Returns ``True`` when a review is available after the call.  A review for
    the same version/attempt is reused, which makes repeated convergence safe.
    A failure to start governance is logged and degrades the version to
    ``critic_unavailable``; it never propagates to the caller.
    """
    version_id = result.get("resourceStudioVersionId")
    if not version_id:
        logger.warning("no resource studio version to review for agent run %s", run.id)
        return False

    if version is None:
        try:
            version = db.get(ResourceStudioVersion, UUID(str(version_id)))
        except (TypeError, ValueError):
            logger.warning(
                "invalid resource studio version id %r for agent run %s",
                version_id,
                run.id,
            )
            return False
    if version is None:
        logger.warning(
            "resource studio version %s not found for agent run %s",
            version_id,
            run.id,
        )
        return False

    # Reuse an existing attempt-1 review instead of creating a second round.
    # A crash can leave the run in waiting_for_governance after the review was
    # committed, so restore the governing state as part of the idempotent path.
    existing = db.scalar(
        select(GovernanceReview).where(
            GovernanceReview.resource_version_id == version.id,
            GovernanceReview.attempt == 1,
        )
    )
    if existing is not None:
        if run.status == AgentRunStatus.WAITING_FOR_GOVERNANCE:
            apply_run_transition(run, AgentRunStatus.GOVERNING)
            db.commit()
        return True

    snapshot = build_review_input_snapshot(
        db,
        run=run,
        task=task,
        result=result,
        version=version,
    )
    try:
        GovernanceCoordinator(db).start_review(
            run,
            version,
            review_input_snapshot=snapshot,
        )
    except Exception:
        logger.exception("Failed to start governance review for version %s", version.id)
        # If governance cannot start, set critic_unavailable so version isn't stuck.
        version.governance_status = "critic_unavailable"
        db.commit()
        return False
    return True
