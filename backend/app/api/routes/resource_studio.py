"""Resource Studio API routes — node-level auxiliary resource generation and querying."""

from __future__ import annotations

import logging
from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session

from app.api.schemas_resource_studio import (
    ResourceStudioAsyncVersionCreateResponse,
    ResourceStudioItemRead,
    ResourceStudioVersionFeedbackCreate,
    ResourceStudioVersionFeedbackRead,
    ResourceStudioVersionCreate,
    ResourceStudioVersionList,
    ResourceStudioVersionRead,
    ResourceStudioVersionUpdate,
    ResourceStudioView,
)
from app.agent_runtime.dispatch import dispatch_agent_task
from app.agent_runtime.orchestration import create_concept_explanation_run
from app.db.session import get_db_session
from app.models.resource_studio import ResourceStudioItemType
from app.services.resource_studio import (
    ResourceStudioConflictError,
    ResourceStudioGenerationError,
    ResourceStudioInvalidTypeError,
    ResourceStudioNodeNotAccessibleError,
    create_resource_studio_version,
    delete_resource_studio_version,
    get_resource_studio_item,
    get_resource_studio_version,
    get_resource_studio_view,
    list_resource_studio_versions,
    rename_resource_studio_version,
    submit_resource_studio_version_feedback,
)

logger = logging.getLogger(__name__)

router = APIRouter(
    prefix="/learning-sessions/{session_id}/path-nodes/{node_id}/resource-studio",
    tags=["resource-studio"],
)


@router.get("", response_model=ResourceStudioView)
def get_studio_view(
    session_id: UUID,
    node_id: UUID,
    db: Session = Depends(get_db_session),
) -> ResourceStudioView:
    """返回当前学习节点的资源生成工作台完整投影。"""
    try:
        return get_resource_studio_view(db, session_id, node_id)
    except LookupError as e:
        raise HTTPException(
            status_code=404,
            detail={
                "error": "NOT_FOUND",
                "message": str(e),
            },
        ) from e
    except ResourceStudioNodeNotAccessibleError as e:
        raise HTTPException(
            status_code=404,
            detail={
                "error": "RESOURCE_STUDIO_NODE_NOT_ACCESSIBLE",
                "message": str(e),
            },
        ) from e


@router.get("/items/{resource_type}", response_model=ResourceStudioItemRead)
def get_studio_item(
    session_id: UUID,
    node_id: UUID,
    resource_type: str,
    db: Session = Depends(get_db_session),
) -> ResourceStudioItemRead:
    """返回单个资源类型的投影详情。"""
    try:
        return get_resource_studio_item(db, session_id, node_id, resource_type)
    except LookupError as e:
        raise HTTPException(
            status_code=404,
            detail={
                "error": "NOT_FOUND",
                "message": str(e),
            },
        ) from e
    except ResourceStudioInvalidTypeError as e:
        raise HTTPException(
            status_code=400,
            detail={
                "error": "RESOURCE_STUDIO_ITEM_TYPE_INVALID",
                "message": str(e),
            },
        ) from e
    except ResourceStudioNodeNotAccessibleError as e:
        raise HTTPException(
            status_code=404,
            detail={
                "error": "RESOURCE_STUDIO_NODE_NOT_ACCESSIBLE",
                "message": str(e),
            },
        ) from e


@router.post(
    "/items/{resource_type}/versions",
    status_code=201,
    response_model=ResourceStudioVersionRead | ResourceStudioAsyncVersionCreateResponse,
)
def create_version(
    session_id: UUID,
    node_id: UUID,
    resource_type: str,
    body: ResourceStudioVersionCreate | None = None,
    db: Session = Depends(get_db_session),
) -> ResourceStudioVersionRead | ResourceStudioAsyncVersionCreateResponse:
    """创建新的辅助资源版本。

    ``concept_explanation`` 走 Agent runtime 异步生成；其他类型保持同步契约。
    """
    if resource_type == ResourceStudioItemType.CONCEPT_EXPLANATION.value:
        try:
            run, task, async_task = create_concept_explanation_run(
                db,
                learning_session_id=session_id,
                learning_path_node_id=node_id,
                prompt=body.prompt if body and body.prompt else "",
                source_message_id=UUID(body.source_message_id) if body and body.source_message_id else None,
            )
            dispatch_agent_task(db, run=run, task=task, async_task=async_task)
            db.refresh(run)
            return ResourceStudioAsyncVersionCreateResponse(
                agentRunId=str(run.id),
                status=run.status.value,
                eventsUrl=f"/api/v1/agent-runs/{run.id}/events",
            )
        except LookupError as e:
            raise HTTPException(
                status_code=404,
                detail={"error": "NOT_FOUND", "message": str(e)},
            ) from e
        except ValueError as e:
            raise HTTPException(
                status_code=422,
                detail={"error": "RESOURCE_STUDIO_SOURCE_MESSAGE_INVALID", "message": str(e)},
            ) from e

    """同步生成新的辅助资源版本。"""
    try:
        return create_resource_studio_version(
            db,
            session_id,
            node_id,
            resource_type,
            user_title=body.title if body else None,
            user_prompt=body.prompt if body else None,
        )
    except LookupError as e:
        raise HTTPException(
            status_code=404,
            detail={
                "error": "NOT_FOUND",
                "message": str(e),
            },
        ) from e
    except ResourceStudioInvalidTypeError as e:
        raise HTTPException(
            status_code=400,
            detail={
                "error": "RESOURCE_STUDIO_ITEM_TYPE_INVALID",
                "message": str(e),
            },
        ) from e
    except ResourceStudioConflictError as e:
        raise HTTPException(
            status_code=409,
            detail={
                "error": "RESOURCE_STUDIO_GENERATION_IN_PROGRESS",
                "message": str(e),
            },
        ) from e
    except ResourceStudioGenerationError as e:
        raise HTTPException(
            status_code=500,
            detail={
                "error": "RESOURCE_STUDIO_GENERATION_FAILED",
                "message": str(e),
            },
        ) from e
    except ResourceStudioNodeNotAccessibleError as e:
        raise HTTPException(
            status_code=404,
            detail={
                "error": "RESOURCE_STUDIO_NODE_NOT_ACCESSIBLE",
                "message": str(e),
            },
        ) from e


@router.get(
    "/items/{resource_type}/versions",
    response_model=ResourceStudioVersionList,
)
def list_versions(
    session_id: UUID,
    node_id: UUID,
    resource_type: str,
    limit: int = Query(20, ge=1, le=100),
    offset: int = Query(0, ge=0),
    db: Session = Depends(get_db_session),
) -> ResourceStudioVersionList:
    """分页返回指定资源类型的所有历史版本。"""
    try:
        return list_resource_studio_versions(
            db, session_id, node_id, resource_type, limit=limit, offset=offset
        )
    except LookupError as e:
        raise HTTPException(
            status_code=404,
            detail={
                "error": "NOT_FOUND",
                "message": str(e),
            },
        ) from e
    except ResourceStudioInvalidTypeError as e:
        raise HTTPException(
            status_code=400,
            detail={
                "error": "RESOURCE_STUDIO_ITEM_TYPE_INVALID",
                "message": str(e),
            },
        ) from e
    except ResourceStudioNodeNotAccessibleError as e:
        raise HTTPException(
            status_code=404,
            detail={
                "error": "RESOURCE_STUDIO_NODE_NOT_ACCESSIBLE",
                "message": str(e),
            },
        ) from e


@router.get(
    "/items/{resource_type}/versions/{version_id}",
    response_model=ResourceStudioVersionRead,
)
def get_version(
    session_id: UUID,
    node_id: UUID,
    resource_type: str,
    version_id: UUID,
    db: Session = Depends(get_db_session),
) -> ResourceStudioVersionRead:
    """返回指定版本详情。"""
    try:
        result = get_resource_studio_version(
            db, session_id, node_id, resource_type, version_id
        )
        if result is None:
            raise HTTPException(
                status_code=404,
                detail={
                    "error": "RESOURCE_STUDIO_VERSION_NOT_FOUND",
                    "message": "Version not found",
                },
            )
        return result
    except LookupError as e:
        raise HTTPException(
            status_code=404,
            detail={
                "error": "NOT_FOUND",
                "message": str(e),
            },
        ) from e
    except ResourceStudioInvalidTypeError as e:
        raise HTTPException(
            status_code=400,
            detail={
                "error": "RESOURCE_STUDIO_ITEM_TYPE_INVALID",
                "message": str(e),
            },
        ) from e
    except ResourceStudioNodeNotAccessibleError as e:
        raise HTTPException(
            status_code=404,
            detail={
                "error": "RESOURCE_STUDIO_NODE_NOT_ACCESSIBLE",
                "message": str(e),
            },
        ) from e


@router.patch(
    "/items/{resource_type}/versions/{version_id}",
    response_model=ResourceStudioVersionRead,
)
def rename_version(
    session_id: UUID,
    node_id: UUID,
    resource_type: str,
    version_id: UUID,
    body: ResourceStudioVersionUpdate,
    db: Session = Depends(get_db_session),
) -> ResourceStudioVersionRead:
    """重命名单个已生成资源。"""
    try:
        return rename_resource_studio_version(
            db, session_id, node_id, resource_type, version_id, body.title
        )
    except LookupError as e:
        raise HTTPException(
            status_code=404,
            detail={
                "error": "RESOURCE_STUDIO_VERSION_NOT_FOUND",
                "message": str(e),
            },
        ) from e
    except ResourceStudioInvalidTypeError as e:
        raise HTTPException(
            status_code=400,
            detail={
                "error": "RESOURCE_STUDIO_ITEM_TYPE_INVALID",
                "message": str(e),
            },
        ) from e
    except ResourceStudioNodeNotAccessibleError as e:
        raise HTTPException(
            status_code=404,
            detail={
                "error": "RESOURCE_STUDIO_NODE_NOT_ACCESSIBLE",
                "message": str(e),
            },
        ) from e


@router.delete(
    "/items/{resource_type}/versions/{version_id}",
    status_code=status.HTTP_204_NO_CONTENT,
)
def delete_version(
    session_id: UUID,
    node_id: UUID,
    resource_type: str,
    version_id: UUID,
    db: Session = Depends(get_db_session),
) -> None:
    """软删除单个已生成资源。"""
    try:
        delete_resource_studio_version(db, session_id, node_id, resource_type, version_id)
    except LookupError as e:
        raise HTTPException(
            status_code=404,
            detail={
                "error": "RESOURCE_STUDIO_VERSION_NOT_FOUND",
                "message": str(e),
            },
        ) from e
    except ResourceStudioInvalidTypeError as e:
        raise HTTPException(
            status_code=400,
            detail={
                "error": "RESOURCE_STUDIO_ITEM_TYPE_INVALID",
                "message": str(e),
            },
        ) from e
    except ResourceStudioNodeNotAccessibleError as e:
        raise HTTPException(
            status_code=404,
            detail={
                "error": "RESOURCE_STUDIO_NODE_NOT_ACCESSIBLE",
                "message": str(e),
            },
        ) from e


@router.post(
    "/items/{resource_type}/versions/{version_id}/feedback",
    response_model=ResourceStudioVersionFeedbackRead,
    status_code=status.HTTP_201_CREATED,
)
def submit_version_feedback(
    session_id: UUID,
    node_id: UUID,
    resource_type: str,
    version_id: UUID,
    body: ResourceStudioVersionFeedbackCreate,
    db: Session = Depends(get_db_session),
) -> ResourceStudioVersionFeedbackRead:
    """记录学生对辅助资源版本质量的反馈，不推进学习路径或画像。"""
    try:
        return submit_resource_studio_version_feedback(
            db,
            session_id,
            node_id,
            resource_type,
            version_id,
            helpfulness=body.helpfulness,
            perceived_difficulty=body.perceived_difficulty,
            quality_issues=body.quality_issues,
            comment=body.comment,
        )
    except LookupError as e:
        raise HTTPException(
            status_code=404,
            detail={"error": "RESOURCE_STUDIO_VERSION_NOT_FOUND", "message": str(e)},
        ) from e
    except ResourceStudioInvalidTypeError as e:
        raise HTTPException(
            status_code=400,
            detail={"error": "RESOURCE_STUDIO_ITEM_TYPE_INVALID", "message": str(e)},
        ) from e
    except ResourceStudioNodeNotAccessibleError as e:
        raise HTTPException(
            status_code=404,
            detail={"error": "RESOURCE_STUDIO_NODE_NOT_ACCESSIBLE", "message": str(e)},
        ) from e
