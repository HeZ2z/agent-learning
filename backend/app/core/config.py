"""应用配置模块，基于 pydantic-settings 从环境变量加载设置。"""

from typing import Literal

from pydantic import AliasChoices, Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """应用全局设置单例。

    所有值均可通过 .env 文件或环境变量覆盖。
    """
    app_name: str = "Agent Learning Backend"
    app_version: str = "0.1.0"
    api_v1_prefix: str = "/api/v1"
    database_url: str = (
        "postgresql+psycopg://agent_learning:agent_learning@localhost:5432/agent_learning"
    )
    piston_base_url: str = "http://localhost:2000"
    piston_timeout_seconds: float = 10.0
    piston_python_version: str = "3.11.0"
    profile_analysis_provider: Literal["llm", "llm_strict"] = "llm"
    resource_generation_provider: Literal["llm", "static"] = "llm"
    diagnosis_provider: Literal["rule_based"] = "rule_based"
    # "pi" is the default: node conversation, material study, profile
    # analysis, and governance (critic/council/revision) completions go through
    # the pi runtime sidecar. The sidecar owns provider credentials, so the
    # backend may omit LLM_API_KEY in this mode. Governance state machines,
    # snapshots, retries, and idempotency stay in Python. Roll back during the
    # bake window by switching this to "openai" and restarting the backend; no
    # data migration is required. The "openai" path is deprecated and logs one
    # warning per process. Embeddings always stay on the direct path.
    llm_backend: Literal["openai", "pi"] = "pi"
    llm_api_key: str = Field(
        default="",
        validation_alias=AliasChoices("LLM_API_KEY", "OPENAI_API_KEY"),
    )
    llm_model: str = "gpt-5.5"
    llm_base_url: str | None = "https://api.openai.com/v1"
    embedding_api_key: str = ""
    embedding_model: str = "text-embedding-3-small"
    embedding_base_url: str | None = "https://api.openai.com/v1"
    redis_url: str = "redis://localhost:6379/0"
    celery_broker_url: str | None = None
    celery_result_backend: str | None = None
    agent_task_max_retries: int = 3
    agent_task_timeout_seconds: int = 90
    # ---- Agent runtime dispatch ------------------------------------------
    # "pi" is the default: dispatch the run to the pi runtime sidecar over
    # HTTP. "python" keeps the legacy Celery worker path during the bake
    # window; it is deprecated and logs one warning per process. Per-action
    # overrides remain available for an action-by-action canary rollout and
    # rollback.
    agent_runtime_backend: Literal["python", "pi"] = "pi"
    agent_runtime_action_backends: dict[str, Literal["python", "pi"]] = Field(
        default_factory=dict
    )
    agent_runtime_base_url: str = "http://localhost:8080"
    # Service-level Bearer token used by the backend when calling the runtime.
    agent_runtime_token: str = ""
    agent_runtime_timeout_seconds: float = 10.0
    # Fall back to the Python worker when the runtime has not accepted the run
    # (connection failure, timeout, or explicit non-202 response). Set to
    # false to converge the dispatch to failed instead.
    agent_runtime_dispatch_fallback: bool = True
    # Internal base URL the sidecar uses to call the backend tool/event bridge.
    agent_runtime_tool_bridge_base_url: str = "http://localhost:8000"
    # Runs that stay non-terminal longer than this are converged by the
    # watchdog. Only pi-dispatched runs are eligible.
    agent_runtime_watchdog_timeout_seconds: float = 300.0
    # HMAC secret for run-scoped credentials on the internal Agent API.
    # Empty by default so non-sidecar deployments stay bootable; endpoints
    # that need it answer 503 until AGENT_RUN_TOKEN_SECRET is set.
    agent_run_token_secret: str = ""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",  # 忽略未声明的环境变量，避免因多余变量而报错
        populate_by_name=True,
    )


# 模块级单例，应用启动时自动生效
settings = Settings()
