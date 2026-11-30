"""Critic worker tasks for governance review.

Two perspectives: fact_consistency and resource_usability.
Each task reviews a resource version from its perspective and produces
a criticReviewResult in AgentTask.output.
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
    transition_task_to_completed,
    transition_task_to_failed,
    transition_task_to_running,
)
from app.core.config import settings
from app.db.session import session_factory
from app.models.resource_studio import GovernanceReview, ResourceStudioVersion
from app.models.runtime import (
    AgentRun,
    AgentTask,
    AsyncTask,
)

logger = logging.getLogger(__name__)


class CriticAgentUnavailableError(Exception):
    """Raised when the critic agent cannot perform a semantic review."""
    pass


@celery_app.task(
    name="critic_agent.review",
    bind=True,
    autoretry_for=_RETRYABLE_EXCEPTIONS,
    retry_backoff=True,
    retry_jitter=True,
    max_retries=settings.agent_task_max_retries,
)
def critic_review(self, agent_task_id: str) -> dict[str, Any]:
    """Celery entry point for Critic review."""
    with session_factory() as db:
        return run_critic_review(db, UUID(agent_task_id), celery_request=self.request)


def run_critic_review(
    db: Session,
    agent_task_id: UUID,
    celery_request: Any = None,
) -> dict[str, Any]:
    """Execute a critic review from a single perspective.

    Reads the resource version content and produces a structured
    criticReviewResult with hardConstraintResult, confidence,
    revisionDecision, failureLevel, and needsCouncil.

    Retry policy (P0-5):
    - TimeoutError: Celery auto-retries (max_retries = 2 additional attempts).
      Only marks task FAILED after all retries are exhausted.
    - CriticAgentUnavailableError (no LLM): immediately final — no LLM will
      appear in a retry, so mark failed right away.
    - Hard constraint violations are NOT exceptions; they return a valid
      criticReviewResult with revisionDecision=block. Those are governance
      blocks, not technical failures, and do not trigger retry.
    - Any exception after final retry: transition_task_to_failed +
      _try_aggregate_review so the GovernanceReview does not stay evaluating.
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
        result = _execute_critic_review(db, run, task)
    except AgentRunCancelledError:
        raise
    except Exception as exc:
        # Determine if this is a final failure (mark DB) or a retryable one
        if _is_final_failure(exc, celery_request):
            failure_type = _critic_failure_type(exc)
            transition_task_to_failed(db, task, async_task, exc, failure_type=failure_type)
            # P0-5: Trigger aggregate_review on failure so review doesn't stay evaluating
            _try_aggregate_review(db, run, task)
        # For retryable errors (TimeoutError with retries remaining):
        # Do NOT mark as failed — let Celery retry transparently.
        raise

    transition_task_to_completed(db, task, async_task, result)

    # P0-2: After critic completes, trigger aggregate_review
    _try_aggregate_review(db, run, task)

    return result


def _execute_critic_review(
    db: Session,
    run: AgentRun,
    task: AgentTask,
) -> dict[str, Any]:
    task_input = task.input or {}
    perspective = task_input.get("perspective", "fact_consistency")
    resource_version_id = UUID(task_input["resourceVersionId"])
    expected_hash = task_input.get("contentHash")

    version = db.get(ResourceStudioVersion, resource_version_id)
    if version is None:
        raise LookupError(f"Resource version {resource_version_id} not found")

    # P1-7: Verify content hash matches — critic reads fixed snapshot
    if expected_hash and version.content_hash and expected_hash != version.content_hash:
        raise ValueError(
            f"Content hash mismatch for version {resource_version_id}: "
            f"expected {expected_hash}, got {version.content_hash}. "
            "Fixed snapshot violation."
        )

    # P1-7/P0-6: Critic must read from review_input_snapshot (frozen at review creation),
    # not from live version.content / version.citations.
    snapshot = version.review_input_snapshot
    if not snapshot:
        raise ValueError(
            f"review_input_snapshot is missing for version {resource_version_id}. "
            "Critic cannot proceed without a frozen snapshot."
        )
    if version.review_input_snapshot_hash:
        from app.services.governance import compute_snapshot_hash
        expected_snap_hash = compute_snapshot_hash(snapshot)
        if version.review_input_snapshot_hash != expected_snap_hash:
            raise ValueError(
                f"review_input_snapshot_hash mismatch for version {resource_version_id}: "
                f"expected {expected_snap_hash}, got {version.review_input_snapshot_hash}. "
                "Snapshot integrity violation."
            )

    # Build review input from frozen snapshot
    content = snapshot.get("content", {}) or {}
    citations = snapshot.get("citations", []) or []

    # Hard constraint checks (always performed regardless of LLM availability)
    hard_constraint_result = "passed"
    hard_constraint_failures: list[str] = []

    if perspective == "fact_consistency":
        hard_constraint_failures = _check_fact_consistency_hard_constraints(content, citations)
    elif perspective == "resource_usability":
        hard_constraint_failures = _check_resource_usability_hard_constraints(content, citations)

    if hard_constraint_failures:
        hard_constraint_result = "failed"
        # Hard constraint failure short-circuits — no LLM call needed
        return {
            "criticReviewResult": {
                "perspective": perspective,
                "hardConstraintResult": "failed",
                "hardConstraintFailures": hard_constraint_failures,
                "confidence": 1.0,
                "revisionDecision": "block",
                "failureLevel": "critical",
                "needsCouncil": False,
            },
            "resourceVersionId": str(resource_version_id),
            "perspective": perspective,
        }

    # If LLM is available, perform semantic review. The pi backend owns
    # provider credentials, so it is usable without LLM_API_KEY.
    if settings.llm_backend == "pi" or settings.llm_api_key:
        semantic_result = _perform_semantic_review(perspective, version, content, citations)
    else:
        # No LLM configured — critic is unavailable, report it explicitly.
        raise CriticAgentUnavailableError(
            "LLM API key not configured — critic cannot perform semantic review. "
            "Critic is unavailable, not approving hard-constraint-only pass."
        )

    # Build criticReviewResult from semantic review
    critic_result = semantic_result

    # Ensure hard constraint failure always blocks, cannot be overridden
    critic_result["hardConstraintResult"] = hard_constraint_result
    if hard_constraint_result == "failed":
        critic_result["revisionDecision"] = "block"
        critic_result["failureLevel"] = "critical"
        critic_result["needsCouncil"] = False

    return {
        "criticReviewResult": critic_result,
        "resourceVersionId": str(resource_version_id),
        "perspective": perspective,
    }


def _check_fact_consistency_hard_constraints(
    content: dict[str, Any],
    citations: list[dict[str, Any]],
) -> list[str]:
    """Check hard constraints for fact_consistency perspective.

    Returns a list of failure descriptions (empty = passed).
    """
    failures: list[str] = []
    # Must have content
    if not content:
        failures.append("content is empty")
    # Title must not be empty
    if not content.get("title"):
        failures.append("content.title is missing or empty")
    # Must have at least one citation
    if not citations:
        failures.append("no citations provided — concept_explanation requires at least one source citation")
    return failures


def _check_resource_usability_hard_constraints(
    content: dict[str, Any],
    citations: list[dict[str, Any]],
) -> list[str]:
    """Check hard constraints for resource_usability perspective.

    Returns a list of failure descriptions (empty = passed).
    """
    failures: list[str] = []
    if not content:
        failures.append("content is empty")
    # Check required fields for concept_explanation
    required_fields = ["title", "summary", "explanation", "key_points"]
    for field in required_fields:
        if field not in content:
            failures.append(f"content.{field} is missing")
        elif isinstance(content.get(field), (str, list)) and len(content.get(field, "")) == 0:
            failures.append(f"content.{field} is empty")
    # Citations must have valid structure
    for i, cit in enumerate(citations or []):
        if not cit.get("citationId"):
            failures.append(f"citations[{i}].citationId is missing")
        if not cit.get("sourceRef"):
            failures.append(f"citations[{i}].sourceRef is missing")
    return failures


def _perform_semantic_review(
    perspective: str,
    version: ResourceStudioVersion,
    content: dict[str, Any],
    citations: list[dict[str, Any]],
) -> dict[str, Any]:
    """Perform LLM-based semantic review.

    Returns the semantic review result dict.
    Raises on LLM call/parse failure so the CriticTask enters FAILED state
    and aggregate_review can correctly treat it as a technical failure.
    """
    resource_type = getattr(version, "resource_type", "concept_explanation")
    perspective_labels = {
        "fact_consistency": "事实一致性",
        "resource_usability": "资源可用性",
    }
    label = perspective_labels.get(perspective, perspective)

    system_prompt = (
        f"你是一位 408 数据结构备考资源审阅专家。请从「{label}」视角评审以下资源。\n"
        "必须返回严格 JSON，包含以下字段：\n"
        '  "hardConstraintResult": "passed" | "failed",\n'
        '  "confidence": 0.0 ~ 1.0 (审阅置信度),\n'
        '  "revisionDecision": "pass" | "owner_revision" | "needs_council" | "block",\n'
        '  "failureLevel": null | "minor" | "moderate" | "critical",\n'
        '  "needsCouncil": false | true (仅在严重分歧/低置信度时 true),\n'
        '  "findings": [结构化审阅发现列表]\n'
    )

    user_payload = {
        "resourceType": resource_type,
        "title": version.title,
        "content": content,
        "citations": citations,
        "perspective": perspective,
    }

    parsed = call_json_completion(
        system_prompt=system_prompt,
        user_payload=json.dumps(user_payload, ensure_ascii=False),
        temperature=0.1,
        max_tokens=2048,
        timeout_seconds=float(settings.agent_task_timeout_seconds),
    )

    return {
        "perspective": perspective,
        "hardConstraintResult": parsed.get("hardConstraintResult", "passed"),
        "confidence": float(parsed.get("confidence", 0.9)),
        "revisionDecision": parsed.get("revisionDecision", "pass"),
        "failureLevel": parsed.get("failureLevel"),
        "needsCouncil": bool(parsed.get("needsCouncil", False)),
        "findings": parsed.get("findings", []),
    }


def _is_retryable_exception(exc: Exception) -> bool:
    """Whether the exception is transient and should be retried.

    Includes: TimeoutError, ConnectionError, json.JSONDecodeError,
    OpenAI RateLimitError (429), APIStatusError (5xx), APIConnectionError,
    and transient pi runtime completion failures.

    Does NOT include: CriticAgentUnavailableError, LookupError, ValueError
    (hash/snapshot mismatch), hard constraint blocks (not exceptions).
    """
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


def _is_final_failure(exc: Exception, celery_request: Any | None) -> bool:
    """Whether this exception should result in a final DB FAILED state.

    Non-retryable exceptions or exhausted retries → True.
    Retryable exception with remaining Celery retries → False (skip DB mark).
    """
    if not _is_retryable_exception(exc):
        # CriticAgentUnavailableError, LookupError, ValueError (hash/snapshot),
        # non-5xx APIStatusError, etc. — retrying won't fix them.
        return True
    # Retryable: only final if no more Celery retries remain
    if celery_request is None:
        return True
    retries = getattr(celery_request, "retries", 0) or 0
    max_retries = getattr(celery_request, "max_retries", None)
    if max_retries is None:
        max_retries = settings.agent_task_max_retries
    return retries >= max_retries


def _critic_failure_type(exc: Exception) -> str:
    """Map exception to failure type for Critic tasks."""
    if isinstance(exc, CriticAgentUnavailableError):
        return "critic_unavailable"
    return "transient"


def _try_aggregate_review(db: Session, run: AgentRun, task: AgentTask) -> None:
    """Aggregate review results after a critic task completes.

    P0-2: After each critic finishes, attempt to aggregate the review.
    If both critics are complete, the aggregate_review will finalize the
    review and potentially trigger council or revision.
    After aggregation, dispatches the next step:
      - council_pending → create_council_task + dispatch
      - revision_required → create_revision_task + dispatch
      - pass/blocked/critic_unavailable → already synced by aggregate_review
    """
    from uuid import UUID

    from app.models.runtime import AgentRunStatus
    from app.services.governance import GovernanceCoordinator

    task_input = task.input or {}
    review_id_raw = task_input.get("reviewId")
    if not review_id_raw:
        return
    try:
        review_id = UUID(review_id_raw)
    except (ValueError, TypeError):
        return

    coordinator = GovernanceCoordinator(db)
    try:
        review = coordinator.aggregate_review(
            db.get(GovernanceReview, review_id)
        )
    except Exception:
        logger.exception("aggregate_review failed for review %s", review_id)
        return

    # Dispatch next steps based on aggregate outcome
    if review is None:
        return

    # Re-fetch agent_run and resource_version for consistent state
    agent_run = db.get(AgentRun, review.agent_run_id)
    resource_version = db.get(ResourceStudioVersion, review.resource_version_id)

    if review.status == "council_pending":
        if agent_run and resource_version:
            try:
                coordinator.create_council_task(review, agent_run, resource_version)
            except Exception:
                logger.exception("create_council_task failed for review %s", review.id)
    elif review.status == "revision_required":
        if agent_run and resource_version:
            try:
                coordinator.create_revision_task(review, agent_run, resource_version)
            except Exception:
                logger.exception("create_revision_task failed for review %s", review.id)
    # pass/blocked/critic_unavailable: aggregate_review already synced version & run
