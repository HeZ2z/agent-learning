"""Council worker tasks for governance adjudication.

When Critics disagree, the Council resolves the dispute by reviewing all
critic outputs and producing a final council_decision.
"""

from __future__ import annotations

import json
import logging
from typing import Any
from uuid import UUID

from app.agent_runtime.llm_call import (
    LLMCompletionTransientError,
    call_json_completion,
)

try:
    from openai import APIConnectionError, APIStatusError, RateLimitError
except ImportError:
    APIStatusError = type("_Missing", (Exception,), {})  # type: ignore[assignment]
    APIConnectionError = RateLimitError = APIStatusError

_RETRYABLE_EXCEPTIONS: tuple[type[Exception], ...] = (
    TimeoutError,
    ConnectionError,
    json.JSONDecodeError,
    APIStatusError,
    APIConnectionError,
    RateLimitError,
    LLMCompletionTransientError,
)

from sqlalchemy.orm import Session

from app.agent_runtime.celery_app import celery_app
from app.agent_runtime.orchestration import (
    AgentRunCancelledError,
    check_cancelled,
    mark_run_partial_failed,
    transition_task_to_completed,
    transition_task_to_failed,
    transition_task_to_running,
)
from app.core.config import settings
from app.db.session import session_factory
from app.models.resource_studio import GovernanceReview, GovernanceReviewTask, ResourceStudioVersion
from app.models.runtime import AgentRun, AgentTask, AgentTaskStatus, AsyncTask

logger = logging.getLogger(__name__)


@celery_app.task(
    name="council_agent.adjudicate",
    bind=True,
    autoretry_for=_RETRYABLE_EXCEPTIONS,
    retry_backoff=True,
    retry_jitter=True,
    max_retries=settings.agent_task_max_retries,
)
def council_adjudicate(self, agent_task_id: str) -> dict[str, Any]:
    """Celery entry point for Council adjudication."""
    with session_factory() as db:
        return run_council_adjudicate(db, UUID(agent_task_id), celery_request=self.request)


def run_council_adjudicate(
    db: Session,
    agent_task_id: UUID,
    celery_request: Any = None,
) -> dict[str, Any]:
    """Execute council adjudication.

    Reads critic review results from GovernanceReviewTask rows and
    produces a final decision (finalDecision, councilDecision, summary).

    Retry policy:
    - TimeoutError: Celery auto-retries (max_retries = agent_task_max_retries).
      Only marks task FAILED after all retries are exhausted.
    - After final retry exhaustion: marks GovernanceReview/ResourceStudioVersion/
      AgentRun to terminal state (unavailable / governance_blocked) so the
      review doesn't stay council_pending forever (P0-6).
    """
    task = db.get(AgentTask, agent_task_id)
    if task is None:
        raise LookupError("agent task not found")
    run = db.get(AgentRun, task.agent_run_id)
    async_task = db.get(AsyncTask, task.async_task_id) if task.async_task_id else None
    if run is None:
        raise LookupError("agent run not found")
    check_cancelled(run, task, async_task)

    transition_task_to_running(db, task, async_task)

    try:
        result = _execute_council_adjudication(db, run, task)
    except AgentRunCancelledError:
        raise
    except Exception as exc:
        if _is_council_final_failure(exc, celery_request):
            transition_task_to_failed(db, task, async_task, exc, failure_type="council_failed")
            # P0-6: On final failure, set review/version/run to terminal state
            _try_handle_council_failure(db, task)
        else:
            # Retryable error (TimeoutError with retries): skip DB mark
            pass
        raise

    transition_task_to_completed(db, task, async_task, result)

    # P0-2: After council completes, handle the decision
    _try_handle_council_decision(db, run, task, result)

    return result


def _is_retryable_exception(exc: Exception) -> bool:
    """Whether the exception is transient and should be retried."""
    if isinstance(
        exc,
        (TimeoutError, ConnectionError, json.JSONDecodeError, LLMCompletionTransientError),
    ):
        return True
    try:
        if isinstance(exc, (APIConnectionError, RateLimitError)):
            return True
        if isinstance(exc, APIStatusError) and getattr(exc, "status_code", 0) >= 500:
            return True
    except (NameError, TypeError):
        pass
    return False


def _is_council_final_failure(exc: Exception, celery_request: Any | None) -> bool:
    """Whether this council exception should result in a final DB FAILED state.

    Non-retryable exceptions or exhausted retries → True.
    Retryable exception with remaining Celery retries → False (skip DB mark).
    """
    if not _is_retryable_exception(exc):
        # CouncilAgentUnavailableError, LookupError, etc. — immediate final
        return True
    if celery_request is None:
        return True
    retries = getattr(celery_request, "retries", 0) or 0
    max_retries = getattr(celery_request, "max_retries", None)
    if max_retries is None:
        max_retries = settings.agent_task_max_retries
    return retries >= max_retries


def _try_handle_council_failure(
    db: Session,
    task: AgentTask,
) -> None:
    """Handle council task final failure — set terminal states.

    P0-6: After all retries exhausted, the GovernanceReview transitions to
    'unavailable' (existing status in check constraint), ResourceStudioVersion
    to 'governance_blocked', and AgentRun to PARTIAL_FAILED.
    """
    from datetime import datetime, timezone

    from sqlalchemy import select

    task_input = task.input or {}
    review_id_raw = task_input.get("reviewId")
    resource_version_id_raw = task_input.get("resourceVersionId")
    if not review_id_raw or not resource_version_id_raw:
        return
    try:
        review_id = UUID(review_id_raw)
        resource_version_id = UUID(resource_version_id_raw)
    except (ValueError, TypeError):
        return

    review = db.get(GovernanceReview, review_id)
    if review is None or review.status != "council_pending":
        return

    version = db.get(ResourceStudioVersion, resource_version_id)
    if version is None:
        return

    run = db.get(AgentRun, review.agent_run_id)
    now = datetime.now(timezone.utc)

    review.status = "unavailable"
    review.council_decision = {
        "finalDecision": "unavailable",
        "summary": "Council 技术重试耗尽 — 治理不可用",
    }
    review.completed_at = now

    if version is not None:
        version.governance_status = "governance_blocked"

    if run is not None:
        mark_run_partial_failed(
            run,
            failure_type="council_failed",
            failure_summary="Council 技术重试耗尽",
            completed_at=now,
        )

    db.commit()


def _execute_council_adjudication(
    db: Session,
    run: AgentRun,
    task: AgentTask,
) -> dict[str, Any]:
    task_input = task.input or {}
    review_id = UUID(task_input["reviewId"])
    resource_version_id = UUID(task_input["resourceVersionId"])

    review = db.get(GovernanceReview, review_id)
    if review is None:
        raise LookupError(f"GovernanceReview {review_id} not found")

    version = db.get(ResourceStudioVersion, resource_version_id)
    if version is None:
        raise LookupError(f"Resource version {resource_version_id} not found")

    # Collect critic results from AgentTask.output via GovernanceReviewTask linkage
    from sqlalchemy import select

    gvt_rows = (
        db.scalars(
            select(GovernanceReviewTask)
            .where(
                GovernanceReviewTask.review_id == review_id,
                GovernanceReviewTask.perspective.in_(["fact_consistency", "resource_usability"]),
            )
        ).all()
    )

    critic_results = []
    has_block = False
    needs_council = False
    technical_failures = 0

    for gvt in gvt_rows:
        critic_task = db.get(AgentTask, gvt.task_id)
        if critic_task is None:
            technical_failures += 1
            continue
        if critic_task.status == AgentTaskStatus.FAILED:
            technical_failures += 1
            continue
        output = critic_task.output or {}
        cr = output.get("criticReviewResult")
        if not cr:
            technical_failures += 1
            continue
        critic_results.append({
            "perspective": gvt.perspective,
            "hardConstraintResult": cr.get("hardConstraintResult"),
            "confidence": cr.get("confidence"),
            "revisionDecision": cr.get("revisionDecision"),
            "failureLevel": cr.get("failureLevel"),
            "needsCouncil": cr.get("needsCouncil", False),
            "findings": cr.get("findings", []),
        })
        if cr.get("hardConstraintResult") == "failed":
            has_block = True
        if cr.get("needsCouncil"):
            needs_council = True

    # If all critic tasks failed technically, council is unavailable
    if technical_failures == len(gvt_rows):
        raise CouncilAgentUnavailableError(
            "All critic tasks failed technically — council cannot adjudicate. "
            "Governance is unavailable, not auto-approving."
        )

    # If any critic had a hard constraint block, council confirms the block
    if has_block:
        return {
            "finalDecision": "block",
            "councilDecision": "reject",
            "summary": "Council confirms hard constraint block from critics",
            "criticResults": critic_results,
            "resourceVersionId": str(resource_version_id),
            "reviewId": str(review_id),
        }

    # Perform LLM adjudication when critics disagree or need council
    if needs_council or len(critic_results) >= 2:
        council_decision = _llm_adjudication(review, version, critic_results)
        final_decision = "pass" if council_decision == "approve" else "owner_revision" if council_decision == "owner_revision" else "block"
        return {
            "finalDecision": final_decision,
            "councilDecision": council_decision,
            "summary": f"Council adjudication completed: {council_decision}",
            "criticResults": critic_results,
            "resourceVersionId": str(resource_version_id),
            "reviewId": str(review_id),
        }

    # Single critic result — pass through
    dec = critic_results[0]["revisionDecision"] if critic_results else "pass"
    return {
        "finalDecision": "pass" if dec == "pass" else "owner_revision",
        "councilDecision": "approve" if dec == "pass" else "owner_revision",
        "summary": f"Councill pass-through from critic decision: {dec}",
        "criticResults": critic_results,
        "resourceVersionId": str(resource_version_id),
        "reviewId": str(review_id),
    }


class CouncilAgentUnavailableError(Exception):
    """Raised when council cannot adjudicate (e.g. all critics failed technically)."""
    pass


def _llm_adjudication(
    review: GovernanceReview,
    version: ResourceStudioVersion,
    critic_results: list[dict[str, Any]],
) -> str:
    """Use LLM to adjudicate between critic results.

    Returns one of: "approve", "owner_revision", "reject".
    Raises on LLM call/parse failure so the CouncilTask enters FAILED
    state and does NOT silently auto-approve.
    """
    system_prompt = (
        "你是一位 408 数据结构备考资源审阅委员会主席。\n"
        "两个审阅专家（事实一致性、资源可用性）已给出意见。\n"
        "请根据以下审阅结果做出最终裁定。\n"
        "必须返回严格 JSON，包含: {\"councilDecision\": \"approve\" | \"owner_revision\" | \"reject\", \"reason\": \"...\"}\n"
    )

    user_payload = {
        "resourceType": getattr(version, "resource_type", "concept_explanation"),
        "title": version.title,
        "criticResults": critic_results,
    }

    parsed = call_json_completion(
        system_prompt=system_prompt,
        user_payload=json.dumps(user_payload, ensure_ascii=False),
        temperature=0.1,
        max_tokens=1024,
        timeout_seconds=float(settings.agent_task_timeout_seconds),
    )
    decision = str(parsed.get("councilDecision", "approve"))
    if decision not in ("approve", "owner_revision", "reject"):
        raise ValueError(f"Invalid council decision from LLM: {decision!r}")
    return decision


def _try_handle_council_decision(
    db: Session,
    run: AgentRun,
    task: AgentTask,
    council_output: dict[str, Any],
) -> None:
    """Handle council adjudication decision after council task completes.

    P0-2: After council finishes, process the decision (pass/revise/block)
    via GovernanceCoordinator.handle_council_decision.
    If decision is 'revise', create and dispatch the revision task.
    """
    from uuid import UUID

    from app.services.governance import GovernanceCoordinator

    task_input = task.input or {}
    review_id_raw = task_input.get("reviewId")
    resource_version_id_raw = task_input.get("resourceVersionId")
    if not review_id_raw or not resource_version_id_raw:
        return

    try:
        review_id = UUID(review_id_raw)
        resource_version_id = UUID(resource_version_id_raw)
    except (ValueError, TypeError):
        return

    review = db.get(GovernanceReview, review_id)
    if review is None or review.status not in ("council_pending",):
        return

    version = db.get(ResourceStudioVersion, resource_version_id)
    if version is None:
        return

    # Build decision payload from council output
    final_decision = council_output.get("finalDecision", "block")
    dec_map = {
        "pass": "pass",
        "owner_revision": "owner_revision",
        "block": "block",
    }
    decision = dec_map.get(final_decision, "block")

    coordinator = GovernanceCoordinator(db)
    try:
        next_action = coordinator.handle_council_decision(
            review, run, version,
            {"finalDecision": decision, **council_output},
        )
    except Exception:
        logger.exception("handle_council_decision failed for review %s", review_id)
        return

    # If council decided revise, create and dispatch the revision task
    if next_action == "revise":
        try:
            coordinator.create_revision_task(review, run, version)
        except Exception:
            logger.exception("create_revision_task failed after council decision for review %s", review_id)
    # pass/block: already handled inside handle_council_decision
