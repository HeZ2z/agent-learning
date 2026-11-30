"""Resource generation service boundary.

Defines the Protocol that separates resource content generation from
learning pack creation, with static and LLM-based implementations.
"""

from dataclasses import dataclass
from typing import Literal, Protocol

from app.models.runtime import ResourceType
from app.services.llm_profile_analysis import LLMClient

GenerationSource = Literal["static", "llm"]
FallbackReason = Literal["llm_generation_failed", "llm_output_invalid"]


@dataclass(frozen=True)
class GeneratedResourceSpec:
    type: ResourceType
    title: str
    summary: str
    content: dict[str, object]
    source_refs: list[str]


@dataclass(frozen=True)
class ResourceGenerationResult:
    resources: list[GeneratedResourceSpec]
    generation_source: GenerationSource
    fallback_reason: FallbackReason | None


class ResourceGenerationService(Protocol):
    provider_name: str

    def generate_initial_pack(
        self,
        *,
        profile_summary: str,
        weak_modules: list[str],
        stuck_point_types: list[str],
        learning_node_title: str = "",
        module: str = "",
        knowledge_node_refs: list[str] | None = None,
        source_refs: list[str] | None = None,
    ) -> ResourceGenerationResult:
        ...


# ---------------------------------------------------------------------------
# Static resources (current STARTER_RESOURCES)
# ---------------------------------------------------------------------------

def _static_resources_for_node(
    *,
    learning_node_title: str,
    module: str,
    source_refs: list[str],
) -> list[GeneratedResourceSpec]:
    return [
        GeneratedResourceSpec(
            type=ResourceType.PERSONALIZED_NOTE,
            title=f"{learning_node_title}学习提示",
            summary=f"围绕{learning_node_title}整理核心概念和解题入口。",
            content={
                "body": f"本节点聚焦{learning_node_title}。先确认概念边界，再结合典型题目理解操作步骤和常见失误。",
                "focusPoints": ["概念定义", "基本操作", "常见考法"],
            },
            source_refs=source_refs,
        ),
        GeneratedResourceSpec(
            type=ResourceType.KNOWLEDGE_CARD,
            title=f"{learning_node_title}知识结构卡",
            summary=f"梳理{module}模块中该节点的关键知识点。",
            content={
                "concepts": [learning_node_title, "核心操作", "复杂度与边界条件"],
                "commonPitfalls": ["忽略边界条件", "混淆操作顺序"],
            },
            source_refs=source_refs,
        ),
        GeneratedResourceSpec(
            type=ResourceType.PRACTICE_QUIZ,
            title=f"{learning_node_title}自检题",
            summary=f"用一道小题检查对{learning_node_title}的基础理解。",
            content={
                "questions": [
                    {
                        "prompt": f"请用一句话说明{learning_node_title}的核心考点。",
                        "answer": "围绕定义、操作过程、边界条件和复杂度进行说明。",
                        "explanation": "浅模块先用结构化自检确认理解，再进入 code_case 或后续练习。",
                    },
                ],
            },
            source_refs=source_refs,
        ),
    ]


class StaticResourceGenerationService:
    provider_name = "static"

    def generate_initial_pack(
        self,
        *,
        profile_summary: str = "",
        weak_modules: list[str] | None = None,
        stuck_point_types: list[str] | None = None,
        learning_node_title: str = "",
        module: str = "",
        knowledge_node_refs: list[str] | None = None,
        source_refs: list[str] | None = None,
    ) -> ResourceGenerationResult:
        refs = source_refs or knowledge_node_refs or []
        return ResourceGenerationResult(
            resources=_static_resources_for_node(
                learning_node_title=learning_node_title,
                module=module,
                source_refs=list(refs),
            ),
            generation_source="static",
            fallback_reason=None,
        )


# ---------------------------------------------------------------------------
# LLM resource generation
# ---------------------------------------------------------------------------

_RESOURCE_GENERATION_SYSTEM_PROMPT = """\
你是一位 408 数据结构备考教学资源生成专家。根据学生的建档画像和当前学习节点，生成
三种学习资源：个性化提示笔记、知识卡片、练习小测。

## 输出格式

必须返回严格 JSON，结构如下：

{
  "personalized_note": {
    "title": "string",
    "summary": "string",
    "content": {
      "body": "string",
      "focusPoints": ["string"]
    }
  },
  "knowledge_card": {
    "title": "string",
    "summary": "string",
    "content": {
      "concepts": ["string"],
      "commonPitfalls": ["string"]
    }
  },
  "practice_quiz": {
    "title": "string",
    "summary": "string",
    "content": {
      "questions": [
        {
          "prompt": "string",
          "answer": "string",
          "explanation": "string"
        }
      ]
    }
  }
}


## 关键约束

1. 三个资源必须全部生成，不能缺键。
2. 不允许生成 code_lab 或其他未知资源类型。
3. personalized_note.body 用中文 2-3 段落，focusPoints 列出 2-4 个核心要点。
4. knowledge_card.concepts 列出 3-5 个核心概念，commonPitfalls 列出 2-3 个常见误区。
5. practice_quiz.questions 包含 2-3 道由易到难的题目，每道题有 prompt、answer、explanation。
6. 内容根据学生画像调整难度和侧重点，例如代码实现困难的应多强调递归实现细节。
7. 所有文本字段不能超过 2000 字，question 的 prompt 不超过 300 字。
"""


def _build_generation_user_prompt(
    profile_summary: str,
    weak_modules: list[str],
    stuck_point_types: list[str],
    learning_node_title: str = "二叉树前序遍历",
    module: str = "tree_binary_tree",
    knowledge_node_refs: list[str] | None = None,
) -> str:
    import json

    return json.dumps(
        {
            "profile_summary": profile_summary,
            "weak_modules": weak_modules,
            "stuck_point_types": stuck_point_types,
            "learning_node": learning_node_title,
            "module": module,
            "knowledge_points": knowledge_node_refs or [],
        },
        ensure_ascii=False,
        indent=2,
    )


def _validate_generation_output(
    raw: dict[str, object],
    source_refs: list[str] | None = None,
) -> list[GeneratedResourceSpec]:
    """Validate and convert LLM JSON output into GeneratedResourceSpec list.

    Returns exactly three resources in fixed order:
    personalized_note, knowledge_card, practice_quiz.

    Raises ValueError if the output is structurally invalid, including
    nested content schema violations.
    """
    allowed_keys = {"personalized_note", "knowledge_card", "practice_quiz"}
    actual_keys = set(raw.keys())

    if actual_keys != allowed_keys:
        missing = allowed_keys - actual_keys
        extra = actual_keys - allowed_keys
        parts: list[str] = []
        if missing:
            parts.append(f"missing keys: {missing}")
        if extra:
            parts.append(f"unexpected keys: {extra}")
        raise ValueError(", ".join(parts))

    specs: list[GeneratedResourceSpec] = []
    for key in ("personalized_note", "knowledge_card", "practice_quiz"):
        data = raw[key]
        if not isinstance(data, dict):
            raise ValueError(f"{key} is not an object")

        title = str(data.get("title", "")).strip()
        summary = str(data.get("summary", "")).strip()
        content = data.get("content", {})
        if not isinstance(content, dict):
            raise ValueError(f"{key}.content is not an object")

        if not title:
            raise ValueError(f"{key}.title is empty")
        if not summary:
            raise ValueError(f"{key}.summary is empty")
        if not content:
            raise ValueError(f"{key}.content is empty")

        # Length caps
        if len(title) > 200:
            title = title[:200]
        if len(summary) > 500:
            summary = summary[:500]

        resource_type = ResourceType(key)
        _validate_content_schema(resource_type, content)

        specs.append(
            GeneratedResourceSpec(
                type=resource_type,
                title=title,
                summary=summary,
                content=content,
                source_refs=list(source_refs or []),
            )
        )

    return specs


def _validate_content_schema(resource_type: ResourceType, content: dict[str, object]) -> None:
    """Validate per-resource-type nested content schema.

    Raises ValueError if required nested fields are missing, empty, or
    of the wrong type.
    """
    if resource_type == ResourceType.PERSONALIZED_NOTE:
        body = content.get("body", "")
        if not isinstance(body, str) or not body.strip():
            raise ValueError("personalized_note.content.body is empty or not a string")
        focus_points = content.get("focusPoints", [])
        if not isinstance(focus_points, list) or len(focus_points) == 0:
            raise ValueError(
                "personalized_note.content.focusPoints is empty or not a list"
            )

    elif resource_type == ResourceType.KNOWLEDGE_CARD:
        concepts = content.get("concepts", [])
        if not isinstance(concepts, list) or len(concepts) == 0:
            raise ValueError("knowledge_card.content.concepts is empty or not a list")
        pitfalls = content.get("commonPitfalls", [])
        if not isinstance(pitfalls, list) or len(pitfalls) == 0:
            raise ValueError(
                "knowledge_card.content.commonPitfalls is empty or not a list"
            )

    elif resource_type == ResourceType.PRACTICE_QUIZ:
        questions = content.get("questions", [])
        if not isinstance(questions, list) or len(questions) == 0:
            raise ValueError("practice_quiz.content.questions is empty or not a list")
        for i, q in enumerate(questions):
            if not isinstance(q, dict):
                raise ValueError(
                    f"practice_quiz.content.questions[{i}] is not an object"
                )
            for field in ("prompt", "answer", "explanation"):
                val = q.get(field, "")
                if not isinstance(val, str) or not val.strip():
                    raise ValueError(
                        f"practice_quiz.content.questions[{i}].{field} is empty"
                    )


class LLMResourceGenerationService:
    provider_name = "llm"

    def __init__(
        self,
        *,
        llm_client: LLMClient,
        fallback_service: ResourceGenerationService | None = None,
    ) -> None:
        self._client = llm_client
        self._fallback = fallback_service or StaticResourceGenerationService()

    def generate_initial_pack(
        self,
        *,
        profile_summary: str = "",
        weak_modules: list[str] | None = None,
        stuck_point_types: list[str] | None = None,
        learning_node_title: str = "",
        module: str = "",
        knowledge_node_refs: list[str] | None = None,
        source_refs: list[str] | None = None,
    ) -> ResourceGenerationResult:
        try:
            refs = source_refs or knowledge_node_refs or []
            prompt = _build_generation_user_prompt(
                profile_summary=profile_summary,
                weak_modules=weak_modules or [],
                stuck_point_types=stuck_point_types or [],
                learning_node_title=learning_node_title,
                module=module,
                knowledge_node_refs=knowledge_node_refs or refs,
            )
            raw = self._client.complete_json(
                prompt,
                system_prompt=_RESOURCE_GENERATION_SYSTEM_PROMPT,
            )
            resources = _validate_generation_output(raw, source_refs=refs)
            return ResourceGenerationResult(
                resources=resources,
                generation_source="llm",
                fallback_reason=None,
            )
        except ValueError:
            import logging

            logger = logging.getLogger(__name__)
            logger.warning(
                "LLM output structurally invalid, falling back to static",
                exc_info=True,
            )
            fallback = self._fallback.generate_initial_pack(
                profile_summary=profile_summary,
                weak_modules=weak_modules,
                stuck_point_types=stuck_point_types,
                learning_node_title=learning_node_title,
                module=module,
                knowledge_node_refs=knowledge_node_refs,
                source_refs=source_refs,
            )
            return ResourceGenerationResult(
                resources=fallback.resources,
                generation_source="static",
                fallback_reason="llm_output_invalid",
            )
        except Exception:
            import logging

            logger = logging.getLogger(__name__)
            logger.warning(
                "LLM resource generation failed, falling back to static",
                exc_info=True,
            )
            fallback = self._fallback.generate_initial_pack(
                profile_summary=profile_summary,
                weak_modules=weak_modules,
                stuck_point_types=stuck_point_types,
                learning_node_title=learning_node_title,
                module=module,
                knowledge_node_refs=knowledge_node_refs,
                source_refs=source_refs,
            )
            return ResourceGenerationResult(
                resources=fallback.resources,
                generation_source="static",
                fallback_reason="llm_generation_failed",
            )
