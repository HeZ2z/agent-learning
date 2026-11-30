"""Owner revision worker for governance revision.

When critics or council decide that owner_revision is required, this
worker reads the parent version's content and findings, produces a
structurally revised version, and creates a new ResourceStudioVersion
with proper lineage. It never writes _revisionNote or internal findings
into the student-facing content.
"""

from __future__ import annotations

import json
import logging
from datetime import datetime, timezone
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
from app.models.resource_studio import (
    GovernanceReview,
    ResourceStudioItemType,
    ResourceStudioVersion,
)
from app.models.runtime import AgentRun, AgentTask, AsyncTask
from app.services.governance import GovernanceCoordinator, compute_content_hash

logger = logging.getLogger(__name__)


class RevisionWorkerUnavailableError(Exception):
    """Raised when revision cannot be performed (e.g. no LLM configured)."""
    pass


class RevisionFailedError(Exception):
    """Raised when the revision process itself fails."""
    pass


@celery_app.task(
    name="revision_agent.revise",
    bind=True,
    autoretry_for=_RETRYABLE_EXCEPTIONS,
    retry_backoff=True,
    retry_jitter=True,
    max_retries=settings.agent_task_max_retries,
)
def owner_revise(self, agent_task_id: str) -> dict[str, Any]:
    """Celery entry point for Owner revision."""
    with session_factory() as db:
        return run_owner_revise(db, UUID(agent_task_id), celery_request=self.request)


def run_owner_revise(
    db: Session,
    agent_task_id: UUID,
    celery_request: Any = None,
) -> dict[str, Any]:
    """Execute owner revision.

    Reads parent version content + findings, produces revised content,
    creates a new ResourceStudioVersion, and starts the next review round.

    Retry policy:
    - TimeoutError, ConnectionError, JSONDecodeError, OpenAI API errors:
      Celery auto-retries (max_retries = agent_task_max_retries).
      Only marks task FAILED after all retries are exhausted.
    - RevisionWorkerUnavailableError (no LLM): immediately final — no LLM will
      appear in a retry, so mark failed right away.
    - On final failure exhaustion: converges GovernanceReview/ResourceStudioVersion/
      AgentRun to terminal state so the review does not stay revision_required.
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
        result = _execute_revision(db, run, task)
    except AgentRunCancelledError:
        raise
    except RevisionWorkerUnavailableError:
        # Revision unavailable — immediately final, no retry
        transition_task_to_failed(db, task, async_task, exc=RevisionWorkerUnavailableError("修订不可用"), failure_type="revision_unavailable")
        _try_handle_revision_failure(db, run, task)
        raise
    except Exception as exc:
        if _is_final_failure(exc, celery_request):
            transition_task_to_failed(db, task, async_task, exc, failure_type="revision_failed")
            # P0-6: Final failure convergence — terminal state
            _try_handle_revision_failure(db, run, task)
        # Retryable exception with remaining retries: skip DB mark,
        # let Celery auto-retry transparently.
        raise

    transition_task_to_completed(db, task, async_task, result)

    # Start next governance review for the new version
    _try_start_next_review(db, run, task, result)

    return result


def _execute_revision(
    db: Session,
    run: AgentRun,
    task: AgentTask,
) -> dict[str, Any]:
    """Core revision logic: read parent, revise content, create new version."""
    task_input = task.input or {}
    review_id = UUID(task_input["reviewId"])
    parent_version_id = UUID(task_input.get("parentVersionId", task_input["resourceVersionId"]))
    findings: dict[str, Any] = task_input.get("findings", {}) or {}
    revision_number: int = task_input.get("revisionNumber", 1)
    resource_version_id = UUID(task_input["resourceVersionId"])

    parent_version = db.get(ResourceStudioVersion, parent_version_id)
    if parent_version is None:
        raise LookupError(f"Parent version {parent_version_id} not found")

    review = db.get(GovernanceReview, review_id)
    if review is None:
        raise LookupError(f"GovernanceReview {review_id} not found")

    # Read content from parent's review_input_snapshot (frozen snapshot)
    snapshot = parent_version.review_input_snapshot or {}
    original_content: dict[str, Any] = snapshot.get("content", {}) or {}
    original_citations: list[dict[str, Any]] = snapshot.get("citations", []) or []
    original_title: str = snapshot.get("title", parent_version.title or "")

    # Validate we have content to revise
    if not original_content:
        raise RevisionFailedError("Parent version has no content to revise")

    # Perform revision based on findings and LLM availability. The pi
    # backend owns provider credentials, so it works without LLM_API_KEY.
    if settings.llm_backend == "pi" or settings.llm_api_key:
        revised = _revise_with_llm(
            original_title=original_title,
            original_content=original_content,
            original_citations=original_citations,
            findings=findings,
            resource_type=parent_version.resource_type,
        )
    else:
        # No LLM — revision is unavailable
        raise RevisionWorkerUnavailableError(
            "LLM API key not configured — revision cannot proceed. "
            "Governance must handle revision_failed path."
        )

    title = str(revised.get("title", original_title)).strip() or original_title
    content = revised.get("content", original_content)
    if not isinstance(content, dict):
        content = original_content

    # Create new version using the tool pool path for consistency
    from app.agent_runtime.tool_pool import execute as tool_execute

    generation_input = {
        "agentRunId": str(run.id),
        "agentTaskId": str(task.id),
        "reviewId": str(review_id),
        "parentVersionId": str(parent_version_id),
        "revisionNumber": revision_number,
        "revisionType": "owner_revision",
    }

    new_version_read = tool_execute(
        "learning_page_resource_artifact",
        "create_resource_studio_version",
        db=db,
        learning_session_id=parent_version.learning_session_id,
        learning_path_node_id=parent_version.learning_path_node_id,
        agent_run_id=run.id,
        title=title,
        content=content,
        citations=original_citations,
        generation_input=generation_input,
        parent_version_id=parent_version_id,
        revision_number=revision_number,
    )

    # Build snapshot for the new version
    from app.services.governance import compute_snapshot_hash

    new_snapshot = {
        "resourceType": ResourceStudioItemType.CONCEPT_EXPLANATION.value,
        "title": title,
        "content": content,
        "citations": original_citations,
        "parentVersionId": str(parent_version_id),
        "agentTaskId": str(task.id),
        "agentRunId": str(run.id),
        "reviewId": str(review_id),
        "revisionNumber": revision_number,
        "generationTimestamp": datetime.now(timezone.utc).isoformat(),
    }

    # Set snapshot on the new version
    new_version_id = UUID(new_version_read.versionId)
    new_version = db.get(ResourceStudioVersion, new_version_id)
    if new_version is not None:
        new_version.review_input_snapshot = new_snapshot
        new_version.review_input_snapshot_hash = compute_snapshot_hash(new_snapshot)
        # Update content_hash for the new version
        new_version.content_hash = compute_content_hash(
            ResourceStudioItemType.CONCEPT_EXPLANATION.value,
            content,
            original_citations,
        )
        db.commit()

    return {
        "resourceStudioVersionId": new_version_read.versionId,
        "resourceType": ResourceStudioItemType.CONCEPT_EXPLANATION.value,
        "title": title,
        "parentVersionId": str(parent_version_id),
        "revisionNumber": revision_number,
    }


def _revise_with_llm(
    original_title: str,
    original_content: dict[str, Any],
    original_citations: list[dict[str, Any]],
    findings: dict[str, Any],
    resource_type: str,
) -> dict[str, Any]:
    """Use LLM to produce a structurally revised version based on findings.

    Returns {"title": str, "content": dict}.
    Never injects _revisionNote or internal findings into content.
    """
    # Summarize findings for the LLM prompt without leaking internal structure
    critic_findings = findings.get("critics", {})
    finding_summaries = []
    for perspective, cr in critic_findings.items():
        if isinstance(cr, dict):
            issues = cr.get("findings", [])
            if issues:
                for f in issues:
                    if isinstance(f, dict):
                        finding_summaries.append(f"{perspective}: {f.get('description', str(f))}")
                    else:
                        finding_summaries.append(f"{perspective}: {f}")

    revision_guidance = "\n".join(finding_summaries) if finding_summaries else "根据审阅意见改进内容质量"

    system_prompt = (
        "你是一位 408 数据结构备考课程内容修订专家。\n"
        "你拿到一份现有资源及审阅意见。请根据审阅意见修订内容。\n"
        "规则：\n"
        "1. 保留所有原始结构字段（title, summary, explanation, key_points 等）。\n"
        "2. 只修改审阅意见指出的问题区域。\n"
        "3. 不要添加 _revisionNote、_reviewFindings 或任何内部元数据。\n"
        "4. 不要删除或重写未指出问题的部分。\n"
        "5. 必须返回严格 JSON：{\"title\": \"修订后标题\", \"content\": {修订后内容对象}}"
    )

    user_payload = {
        "originalTitle": original_title,
        "originalContent": original_content,
        "citations": original_citations,
        "revisionGuidance": revision_guidance,
    }

    parsed = call_json_completion(
        system_prompt=system_prompt,
        user_payload=json.dumps(user_payload, ensure_ascii=False),
        temperature=0.2,
        max_tokens=4096,
        timeout_seconds=float(settings.agent_task_timeout_seconds),
    )

    # Validate that no internal fields leaked into output
    content = parsed.get("content", {})
    if isinstance(content, dict):
        for key in list(content.keys()):
            if key.startswith("_") or key in ("reviewFindings", "revisionNote", "_revisionNote"):
                del content[key]

    return {
        "title": str(parsed.get("title", original_title)).strip() or original_title,
        "content": content,
    }


def _try_start_next_review(
    db: Session,
    run: AgentRun,
    task: AgentTask,
    result: dict[str, Any],
) -> None:
    """After revision is persisted, start the next governance review round."""
    from app.services.governance import GovernanceCoordinator
    from sqlalchemy import select

    version_id_raw = result.get("resourceStudioVersionId")
    if not version_id_raw:
        return
    try:
        new_version_id = UUID(version_id_raw)
    except (ValueError, TypeError):
        return

    new_version = db.get(ResourceStudioVersion, new_version_id)
    if new_version is None:
        logger.warning("New version %s not found for next review", new_version_id)
        return

    # Build snapshot for the new version
    new_snapshot = {
        "resourceType": ResourceStudioItemType.CONCEPT_EXPLANATION.value,
        "title": result.get("title", new_version.title or ""),
        "content": new_version.content or {},
        "citations": new_version.citations or [],
        "agentTaskId": str(task.id),
        "agentRunId": str(run.id),
        "generationTimestamp": datetime.now(timezone.utc).isoformat(),
    }

    coordinator = GovernanceCoordinator(db)
    review = db.scalar(
        select(GovernanceReview).where(
            GovernanceReview.resource_version_id == new_version.id
        )
    )
    if review is not None:
        logger.info("Next review already exists for version %s", new_version_id)
        return

    try:
        coordinator.start_next_review(
            run,
            # Pass the parent version for lineage
            db.get(ResourceStudioVersion, new_version.parent_version_id) or new_version,
            new_version,
            review_input_snapshot=new_snapshot,
        )
    except Exception:
        logger.exception("start_next_review failed for version %s", new_version_id)
        # If governance cannot start, set governance_status
        new_version.governance_status = "critic_unavailable"
        db.commit()


def _is_retryable_exception(exc: Exception) -> bool:
    """Whether the exception is transient and should be retried.

    Includes: TimeoutError, ConnectionError, json.JSONDecodeError,
    OpenAI RateLimitError (429), APIStatusError (5xx), APIConnectionError,
    and transient pi runtime completion failures.

    Does NOT include: RevisionWorkerUnavailableError, RevisionFailedError,
    LookupError, or other non-transient failures.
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
        # RevisionWorkerUnavailableError, RevisionFailedError, LookupError,
        # non-5xx APIStatusError, etc. — immediate final failure.
        return True
    # Retryable: only final if no more Celery retries remain
    if celery_request is None:
        return True
    retries = getattr(celery_request, "retries", 0) or 0
    max_retries = getattr(celery_request, "max_retries", None)
    if max_retries is None:
        max_retries = settings.agent_task_max_retries
    return retries >= max_retries


def _try_handle_revision_failure(
    db: Session,
    run: AgentRun,
    task: AgentTask,
) -> None:
    """Handle revision final failure — set terminal states.

    P0-6: On final failure exhaustion, mark the GovernanceReview as blocked,
    the ResourceStudioVersion as governance_blocked, and the AgentRun as
    PARTIAL_FAILED, so the review does not stay revision_required forever.
    """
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
    if review is None or review.status != "revision_required":
        return

    version = db.get(ResourceStudioVersion, resource_version_id)
    if version is None:
        return

    now = datetime.now(timezone.utc)

    # Converge GovernanceReview to terminal blocked state
    review.status = "blocked"
    review.revision_decision = "block"
    review.completed_at = now

    # Converge ResourceStudioVersion
    if version is not None:
        version.governance_status = "governance_blocked"

    # Converge AgentRun
    if run is not None:
        mark_run_partial_failed(
            run,
            failure_type="revision_failed",
            failure_summary="修订重试耗尽 — 治理不可用",
            completed_at=now,
        )

    db.commit()
