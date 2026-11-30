"""Settings 配置单元测试。"""

import pytest
from pydantic import ValidationError

from app.core.config import Settings


def test_settings_has_safe_defaults_without_env_file() -> None:
    """验证干净环境可构造配置，LLM key 留到使用点校验。"""
    settings = Settings(_env_file=None)

    assert settings.database_url == (
        "postgresql+psycopg://agent_learning:agent_learning@localhost:5432/agent_learning"
    )
    assert settings.profile_analysis_provider == "llm"
    assert settings.llm_backend == "pi"
    assert settings.agent_runtime_backend == "pi"
    assert settings.llm_api_key == ""
    assert settings.llm_model == "gpt-5.5"
    assert settings.embedding_api_key == ""
    assert settings.embedding_model == "text-embedding-3-small"
    assert settings.embedding_base_url == "https://api.openai.com/v1"


def test_settings_rejects_rule_based_runtime_provider(monkeypatch) -> None:
    """运行配置只支持 llm / llm_strict，rule_based 仅是数据 provider 值。"""
    monkeypatch.setenv("PROFILE_ANALYSIS_PROVIDER", "rule_based")

    with pytest.raises(ValidationError):
        Settings(_env_file=None)


def test_settings_rejects_unknown_llm_backend(monkeypatch) -> None:
    """节点对话后端只支持 openai / pi。"""
    monkeypatch.setenv("LLM_BACKEND", "anthropic")

    with pytest.raises(ValidationError):
        Settings(_env_file=None)


def test_settings_reads_values_from_environment(monkeypatch) -> None:
    """验证 Settings 从环境变量读取完整配置。"""
    monkeypatch.setenv("APP_NAME", "Test App")
    monkeypatch.setenv("APP_VERSION", "9.9.9")
    monkeypatch.setenv("API_V1_PREFIX", "/api/test")
    monkeypatch.setenv(
        "DATABASE_URL",
        "postgresql+psycopg://user:pass@127.0.0.1:5432/test",
    )
    monkeypatch.setenv("PISTON_BASE_URL", "http://127.0.0.1:2000")
    monkeypatch.setenv("PISTON_TIMEOUT_SECONDS", "12.5")
    monkeypatch.setenv("PISTON_PYTHON_VERSION", "3.11.0")
    monkeypatch.setenv("PROFILE_ANALYSIS_PROVIDER", "llm_strict")
    monkeypatch.setenv("LLM_API_KEY", "test-key")
    monkeypatch.setenv("LLM_MODEL", "test-model")
    monkeypatch.setenv("LLM_BASE_URL", "https://example.com/v1")
    monkeypatch.setenv("LLM_BACKEND", "pi")
    monkeypatch.setenv("EMBEDDING_API_KEY", "embedding-key")
    monkeypatch.setenv("EMBEDDING_MODEL", "embedding-model")
    monkeypatch.setenv("EMBEDDING_BASE_URL", "https://embedding.example.com/v1")

    settings = Settings()

    assert settings.app_name == "Test App"
    assert settings.app_version == "9.9.9"
    assert settings.api_v1_prefix == "/api/test"
    assert settings.database_url == "postgresql+psycopg://user:pass@127.0.0.1:5432/test"
    assert settings.piston_base_url == "http://127.0.0.1:2000"
    assert settings.piston_timeout_seconds == 12.5
    assert settings.piston_python_version == "3.11.0"
    assert settings.profile_analysis_provider == "llm_strict"
    assert settings.llm_api_key == "test-key"
    assert settings.llm_model == "test-model"
    assert settings.llm_base_url == "https://example.com/v1"
    assert settings.llm_backend == "pi"
    assert settings.embedding_api_key == "embedding-key"
    assert settings.embedding_model == "embedding-model"
    assert settings.embedding_base_url == "https://embedding.example.com/v1"
