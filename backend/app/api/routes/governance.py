"""Governance API routes — Critic/Council 治理读取接口。"""
from __future__ import annotations

from datetime import datetime, timezone
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.schemas_governance import (
    GovernanceReviewRead,
    GovernanceReviewTimeline,
    GovernanceReviewTimelineEvent,
    GovernanceResourceVersionRead,
)
from app.db.session import get_db_session
from app.models.resource_studio import (
    GovernanceReview,
    GovernanceReviewTask,
    ResourceStudioVersion,
)
from app.models.runtime import AgentRun, AgentTask, AgentTrace

router = APIRouter(prefix="/agent-team/governance", tags=["agent-team"])


def _build_review_read(review: GovernanceReview) -> GovernanceReviewRead:
    return GovernanceReviewRead(
        review_id=str(review.id),
        resource_version_id=str(review.resource_version_id),
        agent_run_id=str(review.agent_run_id),
        council_task_id=str(review.council_task_id) if review.council_task_id else None,
        attempt=review.attempt,
        status=review.status,
        failure_level=review.failure_level,
        revision_decision=review.revision_decision,
        reviewed_content_hash=review.reviewed_content_hash,
        created_at=review.created_at,
        completed_at=review.completed_at,
        findings=review.findings,
        council_decision=review.council_decision,
    )


def _build_version_read(
    version: ResourceStudioVersion,
    latest_review: GovernanceReview | None = None,
) -> GovernanceResourceVersionRead:
    return GovernanceResourceVersionRead(
        version_id=str(version.id),
        resource_type=version.resource_type,
        version=version.version,
        generation_status=version.generation_status,
        governance_status=version.governance_status,
        revision_number=version.revision_number,
        parent_version_id=str(version.parent_version_id) if version.parent_version_id else None,
        content_hash=version.content_hash,
        title=version.title,
        latest_review=_build_review_read(latest_review) if latest_review else None,
        created_at=version.created_at,
    )


@router.get("/resource-versions/{version_id}", response_model=GovernanceResourceVersionRead)
def get_resource_version_governance(
    version_id: UUID,
    db: Session = Depends(get_db_session),
) -> GovernanceResourceVersionRead:
    """获取资源版本治理状态和最新审阅摘要。"""
    version = db.get(ResourceStudioVersion, version_id)
    if version is None:
        raise HTTPException(
            status_code=404,
            detail={"error": "RESOURCE_VERSION_NOT_FOUND", "message": f"Resource version {version_id} not found"},
        )

    # Find latest review
    latest_review = db.scalar(
        select(GovernanceReview)
        .where(GovernanceReview.resource_version_id == version_id)
        .order_by(GovernanceReview.attempt.desc())
        .limit(1)
    )

    return _build_version_read(version, latest_review)


@router.get("/reviews/{review_id}", response_model=GovernanceReviewRead)
def get_governance_review(
    review_id: UUID,
    db: Session = Depends(get_db_session),
) -> GovernanceReviewRead:
    """获取结构化审阅记录。"""
    review = db.get(GovernanceReview, review_id)
    if review is None:
        raise HTTPException(
            status_code=404,
            detail={"error": "GOVERNANCE_REVIEW_NOT_FOUND", "message": f"Governance review {review_id} not found"},
        )
    return _build_review_read(review)


@router.get("/reviews/{review_id}/timeline", response_model=GovernanceReviewTimeline)
def get_governance_review_timeline(
    review_id: UUID,
    db: Session = Depends(get_db_session),
) -> GovernanceReviewTimeline:
    """获取治理审阅时间线（去除内部推理的协作时间线）。"""
    review = db.get(GovernanceReview, review_id)
    if review is None:
        raise HTTPException(
            status_code=404,
            detail={"error": "GOVERNANCE_REVIEW_NOT_FOUND", "message": f"Governance review {review_id} not found"},
        )

    events: list[GovernanceReviewTimelineEvent] = []

    # Review created
    events.append(GovernanceReviewTimelineEvent(
        eventType="review_created",
        agent="governance_coordinator",
        action="创建审阅",
        summary=f"第 {review.attempt} 轮治理审阅开始",
        createdAt=review.created_at,
    ))

    # Find critic tasks
    gvt_rows = db.scalars(
        select(GovernanceReviewTask).where(GovernanceReviewTask.review_id == review.id)
    ).all()
    for gvt in gvt_rows:
        task = db.get(AgentTask, gvt.task_id)
        if task is None:
            continue
        perspective_label = "事实一致性" if gvt.perspective == "fact_consistency" else "资源可用性"
        events.append(GovernanceReviewTimelineEvent(
            eventType="critic_task_created",
            agent="critic_agent",
            action=f"审阅 ({perspective_label})",
            summary=f"Critic 审阅视角: {perspective_label}",
            createdAt=task.created_at,
        ))
        if task.completed_at:
            status_label = "通过" if task.status.value == "completed" else "失败"
            events.append(GovernanceReviewTimelineEvent(
                eventType="critic_task_completed",
                agent="critic_agent",
                action=f"审阅完成 ({perspective_label})",
                summary=f"Critic 审阅{status_label}",
                createdAt=task.completed_at,
            ))

    # Council task
    if review.council_task_id:
        council_task = db.get(AgentTask, review.council_task_id)
        if council_task:
            events.append(GovernanceReviewTimelineEvent(
                eventType="council_task_created",
                agent="council_agent",
                action="Council 协商",
                summary="Council 协商任务已创建",
                createdAt=council_task.created_at,
            ))
            if council_task.completed_at:
                events.append(GovernanceReviewTimelineEvent(
                    eventType="council_task_completed",
                    agent="council_agent",
                    action="Council 完成",
                    summary="Council 协商完成",
                    createdAt=council_task.completed_at,
                ))

    # Review completed
    if review.completed_at:
        status_map = {
            "passed": "审阅通过",
            "revision_required": "需要修订",
            "blocked": "审阅阻断",
            "unavailable": "Critic 不可用",
        }
        summary = status_map.get(review.status, f"状态: {review.status}")
        events.append(GovernanceReviewTimelineEvent(
            eventType="review_completed",
            agent="governance_coordinator",
            action="审阅结束",
            summary=summary,
            createdAt=review.completed_at,
        ))

    return GovernanceReviewTimeline(
        reviewId=str(review.id),
        events=events,
    )
