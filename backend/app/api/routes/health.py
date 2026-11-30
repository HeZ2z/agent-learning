"""健康检查接口，验证服务自身、数据库和判题能力可达性。"""

from typing import Any

from fastapi import APIRouter
from fastapi import Depends
from fastapi import Response
from sqlalchemy.orm import Session

from app.api.schemas import DatabaseHealthResponse, HealthResponse, JudgeHealthResponse
from app.core.config import settings
from app.db.health import check_database_connection
from app.db.session import get_db_session
from app.services.judge_health import PistonHealthChecker

router = APIRouter()


@router.get("/health", response_model=HealthResponse)
def health_check() -> dict[str, str]:
    """最小健康检查：确认服务进程可访问。"""
    return {"status": "ok"}


@router.get("/health/db", response_model=DatabaseHealthResponse)
def database_health_check(
        session: Session = Depends(get_db_session),
) -> dict[str, str]:
    """数据库健康检查：执行 SELECT 1 验证连接。"""
    is_connected, detail = check_database_connection(session)
    return {
        "status": "ok" if is_connected else "error",
        "database": detail,
    }


def get_judge_health_checker() -> PistonHealthChecker:
    """Build the configured read-only judge health checker."""
    return PistonHealthChecker(
        base_url=settings.piston_base_url,
        timeout_seconds=settings.piston_timeout_seconds,
        language_version=settings.piston_python_version,
    )


@router.get("/health/judge", response_model=JudgeHealthResponse)
def judge_health_check(
        response: Response,
        checker: PistonHealthChecker = Depends(get_judge_health_checker),
) -> dict[str, Any]:
    """判题健康检查：只读验证 Piston 和配置的运行时。"""
    result = checker.check()
    response.status_code = 200 if result.status == "healthy" else 503
    return result.to_response_body()
