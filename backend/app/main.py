"""FastAPI 应用工厂与入口。"""

import logging
import sys
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from starlette.exceptions import HTTPException

from app.api.error_codes import ErrorCode
from app.api.errors import (
    code_lab_submission_validation_handler,
    conversation_unavailable_handler,
    http_exception_handler,
    profiling_submission_validation_handler,
    profile_analysis_unavailable_handler,
    request_validation_exception_handler,
    unhandled_exception_handler,
)
from app.api.router import api_router, internal_router
from app.api.schemas import ErrorResponse as ErrorResponseSchema
from app.core.config import settings
from app.services.code_lab import CodeLabSubmissionValidationError
from app.services.learning_sessions import ProfilingSubmissionValidationError
from app.services.llm_profile_analysis import LLMProfileAnalysisError
from app.services.node_conversations import ConversationUnavailableError

logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Startup/shutdown lifecycle for database and judge readiness checks.

    Startup:
    - Database: SELECT 1 via check_database_connection; if unreachable, log error
      and exit the process.
    - Piston: read-only health check via PistonHealthChecker; if unreachable or
      runtime not installed, log a warning but do not block startup.
    """
    # ── Database: hard gate ──────────────────────────────────────────
    from app.db.health import check_database_connection
    from app.db.session import session_factory

    with session_factory() as session:
        ok, detail = check_database_connection(session)
    if not ok:
        logger.error("Database connection failed: %s. Shutting down.", detail)
        sys.exit(1)
    logger.info("Database connection verified.")

    # ── Practice config loading: hard gate ───────────────────────────
    import os as _os

    _course_fact_dir = _os.path.normpath(
        _os.path.join(_os.path.dirname(__file__), "..", "course_fact_source")
    )
    from app.services.practice_config import init_practice_config_loader
    from app.services.course_fact_loader import init_course_fact_loader

    practice_loader = init_practice_config_loader(_course_fact_dir)
    logger.info("Practice configs loaded from %s", _course_fact_dir)

    course_fact_loader = init_course_fact_loader(
        _course_fact_dir, practice_config_loader=practice_loader
    )
    logger.info("Course facts loaded from %s", _course_fact_dir)

    from app.services.knowledge_source_loader import init_knowledge_source_loader

    init_knowledge_source_loader(
        _course_fact_dir, course_fact_loader=course_fact_loader
    )
    logger.info("Knowledge sources loaded")

    # ── Piston: diagnostic only ──────────────────────────────────────
    from app.services.judge_health import PistonHealthChecker

    checker = PistonHealthChecker(
        base_url=settings.piston_base_url,
        timeout_seconds=settings.piston_timeout_seconds,
        language_version=settings.piston_python_version,
    )
    result = checker.check()
    if not result.piston_reachable:
        logger.warning(
            "Piston is not reachable at %s: %s",
            settings.piston_base_url,
            result.error,
        )
    elif not result.runtime_installed:
        logger.warning(
            "Piston runtime %s is not installed on the server",
            settings.piston_python_version,
        )
    else:
        logger.info(
            "Piston connection verified (version: %s, latency: %dms)",
            result.piston_version,
            result.latency_ms,
        )

    yield


def create_app() -> FastAPI:
    """创建并配置 FastAPI 应用实例。"""
    app = FastAPI(
        title=settings.app_name,
        version=settings.app_version,
        lifespan=lifespan,
    )
    app.include_router(api_router, prefix=settings.api_v1_prefix)
    # Internal sidecar API stays outside /api/v1 and outside the public schema.
    app.include_router(internal_router)

    # --- Exception handlers (specific → general) ---
    app.add_exception_handler(RequestValidationError, request_validation_exception_handler)
    app.add_exception_handler(ProfilingSubmissionValidationError, profiling_submission_validation_handler)
    app.add_exception_handler(CodeLabSubmissionValidationError, code_lab_submission_validation_handler)
    app.add_exception_handler(LLMProfileAnalysisError, profile_analysis_unavailable_handler)
    app.add_exception_handler(ConversationUnavailableError, conversation_unavailable_handler)
    app.add_exception_handler(HTTPException, http_exception_handler)
    app.add_exception_handler(Exception, unhandled_exception_handler)

    # --- Inject ErrorResponse into OpenAPI components ---
    _original_openapi = app.openapi

    def _custom_openapi():
        if app.openapi_schema:
            return app.openapi_schema
        schema = _original_openapi()

        # Inject ErrorResponse into components
        error_schema = ErrorResponseSchema.model_json_schema()
        schemas = schema.setdefault("components", {}).setdefault("schemas", {})
        schemas["ErrorResponse"] = error_schema

        # Replace all dangling refs to HTTPValidationError with ErrorResponse
        old_ref = "#/components/schemas/HTTPValidationError"
        new_ref = "#/components/schemas/ErrorResponse"
        for path_item in schema.get("paths", {}).values():
            for operation in path_item.values():
                if not isinstance(operation, dict):
                    continue
                for status_str, response in operation.get("responses", {}).items():
                    if not isinstance(response, dict):
                        continue
                    ref = response.get("$ref")
                    if ref == old_ref:
                        response.pop("$ref")
                        response["description"] = "Validation failed"
                        response["content"] = {
                            "application/json": {
                                "schema": {"$ref": new_ref}
                            }
                        }
                    # Also handle content-based refs
                    content = response.get("content", {})
                    for media_type, media_value in content.items():
                        if not isinstance(media_value, dict):
                            continue
                        schema_ref = media_value.get("schema", {}).get("$ref")
                        if schema_ref == old_ref:
                            media_value["schema"]["$ref"] = new_ref

        # Now safe to remove the default schemas
        schemas.pop("HTTPValidationError", None)
        schemas.pop("ValidationError", None)

        app.openapi_schema = schema
        return schema

    app.openapi = _custom_openapi

    return app


# 模块级应用实例，供 uvicorn 等 ASGI 服务启动
app = create_app()
