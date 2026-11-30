"""LLM-based profile analysis service.

Provides OpenAILLMClient for production use and LLMProfileAnalysisService
that wraps LLM calls with fallback-to-rule-based behaviour.
"""

import json
import logging
from typing import Protocol
from uuid import UUID

from openai import OpenAI

from app.core.config import settings
from app.services.profile_analysis import (
    AnalysisProvider,
    ProfileAnalysisResult,
    ProfileAnalysisService,
    ProfilingEvidence,
    RuleBasedProfileAnalysisService,
    StudentProfileDraft,
)

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# LLM client interface
# ---------------------------------------------------------------------------


class LLMClient(Protocol):
    """Minimal LLM client interface for structured JSON prompts."""

    def complete_json(
        self,
        prompt: str,
        *,
        system_prompt: str | None = None,
    ) -> dict[str, object]:
        ...

    def complete_text(
        self,
        prompt: str,
        *,
        system_prompt: str | None = None,
    ) -> str:
        ...


# ---------------------------------------------------------------------------
# Analysis provider constants
# ---------------------------------------------------------------------------


class _AnalysisProviderValues:
    RULE_BASED: AnalysisProvider = "rule_based"
    LLM: AnalysisProvider = "llm"
    LLM_FALLBACK_RULE_BASED: AnalysisProvider = "llm_fallback_rule_based"


AP = _AnalysisProviderValues()


# ---------------------------------------------------------------------------
# OpenAI-backed LLM client
# ---------------------------------------------------------------------------


_PROFILING_SYSTEM_PROMPT = """\
你是一位 408 数据结构备考学生画像分析专家。根据学生的自评建档证据，生成一份保守的学生画像。

## 输出格式

必须返回严格 JSON，结构如下：

{
  "summary": "一段中文自然语言画像摘要，解释学生的主要薄弱点、学习偏好和当前阶段",
  "goals": { "exam": "408", "targetStage": "从 evidence 复制", "targetDate": null },
  "resource_preferences": { "preferredTypes": ["从 evidence 复制"] },
  "weak_modules": [{"module": "tree_binary_tree", "confidence": 0.55, "source": "self_assessment"}],
  "stuck_point_types": [{"type": "code_implementation", "confidence": 0.5, "source": "self_assessment"}],
  "knowledge_point_mastery": [],
  "error_mode_stats": {"BASE_CASE_MISSING": 0, "RECURSION_ORDER_WRONG": 0, "OFF_BY_ONE": 0, "COMPLEXITY_WRONG": 0, "NULL_SAFETY": 0},
  "style_hint_stats": {"ITERATIVE_NOT_EXPECTED": 0},
  "code_ability": {"status": "not_measured", "evidenceCount": 0},
  "path_planning_hints": {},
  "evidence_refs": []
}

## 关键约束

1. **保守原则**：所有 confidence 值不超过 0.55。学生自评不是实测数据。
2. **不要造假**：
   - error_mode_stats 全为零（没有实测代码判题证据）。
   - style_hint_stats 全为零。
   - code_ability.status 必须是 "not_measured"，evidenceCount 为 0。
3. **weak_modules**：从 evidence.self_assessment.weakModules 派生，每个模块写一条。
4. **stuck_point_types**：从 evidence.self_assessment.stuckPointTypes 派生。
5. **knowledge_point_mastery**：仅当 weakModules 包含 tree_binary_tree 时，为 KB/tree_binary_tree/preorder_recursive 写一条 mastery=0.45, confidence=0.55。
6. **summary**：用中文写 2-3 句摘要，不要编造 students 没有提供的信息。
7. **goals / resource_preferences / path_planning_hints / evidence_refs**：从 evidence 中复制对应字段。
"""


def _build_user_prompt(evidence: ProfilingEvidence) -> str:
    evidence_json = json.dumps(
        {
            "goal": dict(evidence.goal),
            "self_assessment": dict(evidence.self_assessment),
            "preferences": dict(evidence.preferences),
            "constraints": dict(evidence.constraints),
            "notes": evidence.notes,
        },
        ensure_ascii=False,
        indent=2,
    )
    return f"学生的建档证据如下：\n\n{evidence_json}"


def _parse_json(content: str) -> object:
    """Parse JSON from an LLM response, handling common formatting issues.

    Tries plain parse first, then strips markdown code fences.
    Logs a truncated preview on failure so the operator can diagnose
    without leaking full student evidence into logs.
    """
    stripped = content.strip()
    if not stripped:
        _log_bad_content(content)
        raise ValueError("LLM returned empty content")

    # Try plain JSON first (most common case with json_object format)
    try:
        return json.loads(stripped)
    except json.JSONDecodeError:
        pass

    # Try extracting from markdown ```json ... ``` code block
    extracted = _extract_json_from_markdown(stripped)
    if extracted is not None:
        return json.loads(extracted)

    # Try extracting from markdown ``` ... ``` (no language tag)
    extracted = _extract_code_block(stripped)
    if extracted is not None:
        return json.loads(extracted)

    _log_bad_content(content)
    raise ValueError(
        f"LLM response is not valid JSON (first 200 chars): {stripped[:200]}"
    )


def _extract_json_from_markdown(text: str) -> str | None:
    """Extract JSON content from a ```json ... ``` code block."""
    import re

    m = re.search(r"```json\s*\n(.*?)```", text, re.DOTALL)
    return m.group(1).strip() if m else None


def _extract_code_block(text: str) -> str | None:
    """Extract content from a plain ``` ... ``` code block."""
    import re

    m = re.search(r"```\s*\n(.*?)```", text, re.DOTALL)
    return m.group(1).strip() if m else None


def _log_bad_content(content: str) -> None:
    preview = content[:200].replace("\n", "\\n")
    logger.warning("LLM returned non-JSON content preview: %s", preview)


def _extract_content(response: object) -> str | None:
    """Extract message content from an LLM response.

    Handles standard OpenAI ChatCompletion objects as well as plain str/dict
    responses returned by some alternative backends.
    """
    # Standard ChatCompletion object (openai SDK >= 1.x)
    if hasattr(response, "choices") and not isinstance(response, (str, dict)):
        choices = getattr(response, "choices", None)
        if choices and isinstance(choices, (list, tuple)) and len(choices) > 0:
            msg = getattr(choices[0], "message", None)
            if msg is not None:
                return getattr(msg, "content", None) or None

    # Dict response from alternative backends (e.g. local model servers)
    if isinstance(response, dict):
        choices = response.get("choices", [])
        if choices and isinstance(choices, list):
            msg = choices[0].get("message", {}) if isinstance(choices[0], dict) else {}
            if isinstance(msg, dict):
                content = msg.get("content", "")
                return content if isinstance(content, str) else None
        return None

    # Plain string response (some minimal backends)
    if isinstance(response, str):
        return response

    return None


class OpenAILLMClient:
    def __init__(
        self,
        *,
        api_key: str | None = None,
        model: str | None = None,
        base_url: str | None = None,
    ) -> None:
        key = api_key or settings.llm_api_key
        if not key:
            raise ValueError(
                "LLM_API_KEY or OPENAI_API_KEY must be set to use the OpenAI client"
            )
        self._model = model or settings.llm_model
        self._client = OpenAI(
            api_key=key,
            base_url=base_url or settings.llm_base_url or None,
        )

    def complete_json(
        self,
        prompt: str,
        *,
        system_prompt: str | None = None,
    ) -> dict[str, object]:
        response = self._client.chat.completions.create(
            model=self._model,
            messages=[
                {"role": "system", "content": system_prompt or _PROFILING_SYSTEM_PROMPT},
                {"role": "user", "content": prompt},
            ],
            response_format={"type": "json_object"},
            temperature=0.3,
            max_tokens=2048,
        )

        content = _extract_content(response)
        if content is None:
            raise ValueError("LLM returned empty response")
        raw = _parse_json(content)
        if not isinstance(raw, dict):
            raise ValueError(
                f"LLM returned non-object JSON: {type(raw).__name__}"
            )
        return raw

    def complete_text(
        self,
        prompt: str,
        *,
        system_prompt: str | None = None,
    ) -> str:
        """Return plain-text content for natural-language generation tasks.

        This seam is used by material-study summary / QA / local-resource
        generation, where the desired output is human-readable text rather
        than a strictly validated JSON object.
        """
        response = self._client.chat.completions.create(
            model=self._model,
            messages=[
                {"role": "system", "content": system_prompt or "请根据用户请求直接输出结果。"},
                {"role": "user", "content": prompt},
            ],
            temperature=0.3,
            max_tokens=2048,
        )

        content = _extract_content(response)
        if content is None:
            raise ValueError("LLM returned empty response")

        text = content.strip()
        if not text:
            raise ValueError("LLM returned empty content")
        return text


# ---------------------------------------------------------------------------
# Service
# ---------------------------------------------------------------------------


class LLMProfileAnalysisError(Exception):
    """Raised when LLM profile creation fails in strict mode."""


class LLMProfileAnalysisService:
    provider_name = "llm"

    def __init__(
        self,
        *,
        fallback_service: ProfileAnalysisService,
        strict: bool,
        llm_client: LLMClient | None = None,
    ) -> None:
        self._fallback = fallback_service
        self._strict = strict
        self._client = llm_client

    def create_initial_profile(
        self,
        *,
        student_id: str,
        learning_session_id: UUID,
        evidence: ProfilingEvidence,
        evidence_ref: str,
    ) -> ProfileAnalysisResult:
        if self._client is not None:
            try:
                draft = self._call_llm(evidence)
                return ProfileAnalysisResult(
                    draft=draft,
                    analysis_provider=AP.LLM,
                )
            except Exception:
                logger.warning(
                    "LLM profile creation failed, provider=%s strict=%s",
                    self.provider_name,
                    self._strict,
                    exc_info=True,
                )
                if self._strict:
                    raise LLMProfileAnalysisError(
                        "LLM profile creation failed in strict mode"
                    )
        else:
            raise LLMProfileAnalysisError(
                "LLM client is not configured for profile analysis"
            )

        fallback_result = self._fallback.create_initial_profile(
            student_id=student_id,
            learning_session_id=learning_session_id,
            evidence=evidence,
            evidence_ref=evidence_ref,
        )
        return ProfileAnalysisResult(
            draft=fallback_result.draft,
            analysis_provider=AP.LLM_FALLBACK_RULE_BASED,
        )

    def _call_llm(self, evidence: ProfilingEvidence) -> StudentProfileDraft:
        assert self._client is not None
        prompt = _build_user_prompt(evidence)
        raw = self._client.complete_json(prompt)
        return self._validate_and_normalize(raw)

    def _validate_and_normalize(self, raw: dict[str, object]) -> StudentProfileDraft:
        from app.services.profile_analysis import (
            StudentProfileDraft as _Draft,
            default_error_mode_stats,
            default_style_hint_stats,
        )

        required = {
            "summary", "goals", "resource_preferences", "weak_modules",
            "stuck_point_types", "knowledge_point_mastery",
            "error_mode_stats", "style_hint_stats", "code_ability",
            "path_planning_hints", "evidence_refs",
        }
        missing = required - set(raw.keys())
        if missing:
            raise ValueError(f"LLM output missing fields: {missing}")

        error_stats = raw.get("error_mode_stats", {})
        if isinstance(error_stats, dict):
            for tag in default_error_mode_stats():
                if error_stats.get(tag, 0) != 0:
                    raise ValueError(
                        f"LLM produced non-zero error_mode_stats for {tag}"
                    )

        style_stats = raw.get("style_hint_stats", {})
        if isinstance(style_stats, dict):
            for tag in default_style_hint_stats():
                if style_stats.get(tag, 0) != 0:
                    raise ValueError(
                        f"LLM produced non-zero style_hint_stats for {tag}"
                    )

        code_ability = raw.get("code_ability", {})
        if isinstance(code_ability, dict):
            if code_ability.get("status") != "not_measured":
                raise ValueError("LLM produced measured code_ability")

        return _Draft(
            summary=str(raw.get("summary", "")),
            goals=dict(raw.get("goals", {})),
            resource_preferences=dict(raw.get("resource_preferences", {})),
            weak_modules=list(raw.get("weak_modules", [])),
            stuck_point_types=list(raw.get("stuck_point_types", [])),
            knowledge_point_mastery=list(raw.get("knowledge_point_mastery", [])),
            error_mode_stats=default_error_mode_stats(),
            style_hint_stats=default_style_hint_stats(),
            code_ability={"status": "not_measured", "evidenceCount": 0},
            path_planning_hints=dict(raw.get("path_planning_hints", {})),
            evidence_refs=list(raw.get("evidence_refs", [])),
        )
