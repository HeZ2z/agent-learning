"""Golden inputs for the concept-explanation Python/pi parity suite.

Each case is a self-contained contract input:

* ``prompt`` / ``source_message_text`` — the same task input both executors see.
* ``citations`` — trusted citations returned by ``vector_retrieval_tool``.
  An empty list models "引用为空"; Python reaches the persistence validator
  and fails with ``validation_failed``.
* ``retrieval_error`` — the retrieval tool itself fails (``semantic``).
* ``llm_output`` — the raw model response (valid JSON, fenced JSON, or invalid
  text) or ``llm_raises`` for a transport/transient failure.
* ``expected_failure_code`` — ``None`` for success, otherwise the canonical
  runtime failure code the pi path must report and the backend must map.
* ``expected_title`` / ``expected_content`` — the persisted artifact for
  successful cases, used to drive the pi tool bridge without re-parsing.

The module intentionally contains data only; the parity tests own the seams.
"""

from __future__ import annotations

from typing import Any

CITATION_A: dict[str, Any] = {
    "citationId": "c1",
    "sourceType": "knowledge_segment",
    "sourceRef": "segment-1",
    "knowledgeNodeId": "KB/tree_binary_tree/tree_traversal",
    "label": "二叉树遍历 · 定义",
    "snippet": "二叉树遍历是按某种规则访问每个节点。",
    "scope": "current_node",
}

CITATION_B: dict[str, Any] = {
    "citationId": "c2",
    "sourceType": "knowledge_segment",
    "sourceRef": "segment-2",
    "knowledgeNodeId": "KB/tree_binary_tree/tree_traversal",
    "label": "二叉树遍历 · 顺序",
    "snippet": "前序、中序、后序是三种常见的深度优先遍历顺序。",
    "scope": "current_node",
}


def _content(title: str, *, summary: str, explanation: str, **extra: Any) -> dict[str, Any]:
    return {
        "title": title,
        "summary": summary,
        "explanation": explanation,
        "key_points": ["访问每个节点", "顺序由规则决定", "可以递归或迭代实现"],
        **extra,
    }


GOLDEN_CASES: list[dict[str, Any]] = [
    {
        "id": "success_direct_basic",
        "prompt": "帮我讲一下二叉树的前序遍历",
        "source_message_text": None,
        "citations": [CITATION_A, CITATION_B],
        "llm_output": {
            "title": "前序遍历讲解",
            "content": _content(
                "前序遍历讲解",
                summary="前序遍历按根-左-右访问节点。",
                explanation="先访问根节点，再递归遍历左子树，最后遍历右子树。",
            ),
        },
        "expected_failure_code": None,
        "expected_title": "前序遍历讲解",
        "expected_content": _content(
            "前序遍历讲解",
            summary="前序遍历按根-左-右访问节点。",
            explanation="先访问根节点，再递归遍历左子树，最后遍历右子树。",
        ),
    },
    {
        "id": "success_with_source_message",
        "prompt": "把刚才没听懂的地方再讲一遍",
        "source_message_text": "我刚刚没听懂递归边界为什么这样写。",
        "citations": [CITATION_A],
        "llm_output": {
            "title": "递归边界补充讲解",
            "content": _content(
                "递归边界补充讲解",
                summary="递归边界决定遍历何时停止。",
                explanation="空节点直接返回，是最常见的递归出口。",
            ),
        },
        "expected_failure_code": None,
        "expected_title": "递归边界补充讲解",
        "expected_content": _content(
            "递归边界补充讲解",
            summary="递归边界决定遍历何时停止。",
            explanation="空节点直接返回，是最常见的递归出口。",
        ),
    },
    {
        "id": "success_markdown_fenced_json",
        "prompt": "用栈实现前序遍历",
        "source_message_text": None,
        "citations": [CITATION_B],
        "llm_output": (
            "```json\n"
            '{"title": "用栈实现遍历", "content": {'
            '"title": "用栈实现遍历", "summary": "显式栈可以替代递归调用栈。",'
            '"explanation": "访问节点后先把右孩子压栈，再压左孩子。",'
            '"key_points": ["先右后左", "栈后进先出"]}}\n'
            "```"
        ),
        "expected_failure_code": None,
        "expected_title": "用栈实现遍历",
        "expected_content": {
            "title": "用栈实现遍历",
            "summary": "显式栈可以替代递归调用栈。",
            "explanation": "访问节点后先把右孩子压栈，再压左孩子。",
            "key_points": ["先右后左", "栈后进先出"],
        },
    },
    {
        "id": "success_injects_top_level_title_into_content",
        "prompt": "层序遍历是什么",
        "source_message_text": None,
        "citations": [CITATION_A],
        "llm_output": {
            "title": "层序遍历 BFS",
            "content": {
                "summary": "层序遍历按层访问节点。",
                "explanation": "使用队列逐层扩展节点。",
                "key_points": ["队列实现", "逐层访问"],
            },
        },
        "expected_failure_code": None,
        "expected_title": "层序遍历 BFS",
        "expected_content": {
            "title": "层序遍历 BFS",
            "summary": "层序遍历按层访问节点。",
            "explanation": "使用队列逐层扩展节点。",
            "key_points": ["队列实现", "逐层访问"],
        },
    },
    {
        "id": "success_default_title_from_content",
        "prompt": "再总结一下",
        "source_message_text": None,
        "citations": [CITATION_A],
        "llm_output": {
            "content": _content(
                "补充讲解卡",
                summary="总结二叉树遍历的核心。",
                explanation="遍历顺序由访问规则决定。",
            )
        },
        "expected_failure_code": None,
        "expected_title": "补充讲解卡",
        "expected_content": _content(
            "补充讲解卡",
            summary="总结二叉树遍历的核心。",
            explanation="遍历顺序由访问规则决定。",
        ),
    },
    {
        "id": "success_optional_sections",
        "prompt": "举个例子并提醒易错点",
        "source_message_text": None,
        "citations": [CITATION_A, CITATION_B],
        "llm_output": {
            "title": "遍历易错点",
            "content": _content(
                "遍历易错点",
                summary="遍历实现常见错误集中在顺序和边界。",
                explanation="按根-左-右的顺序递归即可得到前序遍历。",
                example="前序：A B D E C",
                common_misconceptions=["把前序写成中序", "忘记空节点边界"],
                next_step="尝试写出中序和后序版本。",
            ),
        },
        "expected_failure_code": None,
        "expected_title": "遍历易错点",
        "expected_content": _content(
            "遍历易错点",
            summary="遍历实现常见错误集中在顺序和边界。",
            explanation="按根-左-右的顺序递归即可得到前序遍历。",
            example="前序：A B D E C",
            common_misconceptions=["把前序写成中序", "忘记空节点边界"],
            next_step="尝试写出中序和后序版本。",
        ),
    },
    {
        "id": "success_long_unicode_content",
        "prompt": "详细讲讲遍历的应用",
        "source_message_text": "输出可以长一点。",
        "citations": [CITATION_A],
        "llm_output": {
            "title": "二叉树遍历的应用",
            "content": _content(
                "二叉树遍历的应用",
                summary="遍历是表达式求值、序列化和搜索的基础。" * 3,
                explanation="前序适合复制结构，中序适合输出有序序列，后序适合释放资源。" * 4,
            ),
        },
        "expected_failure_code": None,
        "expected_title": "二叉树遍历的应用",
        "expected_content": _content(
            "二叉树遍历的应用",
            summary="遍历是表达式求值、序列化和搜索的基础。" * 3,
            explanation="前序适合复制结构，中序适合输出有序序列，后序适合释放资源。" * 4,
        ),
    },
    {
        "id": "success_recursion_and_stack",
        "prompt": "递归和显式栈有什么区别",
        "source_message_text": None,
        "citations": [CITATION_A, CITATION_B],
        "llm_output": {
            "title": "递归与栈",
            "content": _content(
                "递归与栈",
                summary="两者都依赖后进先出的访问顺序。",
                explanation="递归使用调用栈，显式栈把调用栈搬到堆内存。",
            ),
        },
        "expected_failure_code": None,
        "expected_title": "递归与栈",
        "expected_content": _content(
            "递归与栈",
            summary="两者都依赖后进先出的访问顺序。",
            explanation="递归使用调用栈，显式栈把调用栈搬到堆内存。",
        ),
    },
    {
        "id": "success_fenced_without_language",
        "prompt": "中序遍历怎么写",
        "source_message_text": None,
        "citations": [CITATION_B],
        "llm_output": (
            "```\n"
            '{"title": "中序遍历", "content": {'
            '"title": "中序遍历", "summary": "中序遍历按左-根-右访问。",'
            '"explanation": "先遍历左子树，再访问根，最后遍历右子树。",'
            '"key_points": ["左-根-右"]}}\n'
            "```"
        ),
        "expected_failure_code": None,
        "expected_title": "中序遍历",
        "expected_content": {
            "title": "中序遍历",
            "summary": "中序遍历按左-根-右访问。",
            "explanation": "先遍历左子树，再访问根，最后遍历右子树。",
            "key_points": ["左-根-右"],
        },
    },
    {
        "id": "success_compact_json_string",
        "prompt": "后序遍历",
        "source_message_text": None,
        "citations": [CITATION_A],
        "llm_output": (
            '{"title":"后序遍历","content":{"title":"后序遍历",'
            '"summary":"后序遍历最后访问根。","explanation":"先左子树，再右子树，最后根。",'
            '"key_points":["左-右-根"]}}'
        ),
        "expected_failure_code": None,
        "expected_title": "后序遍历",
        "expected_content": {
            "title": "后序遍历",
            "summary": "后序遍历最后访问根。",
            "explanation": "先左子树，再右子树，最后根。",
            "key_points": ["左-右-根"],
        },
    },
    {
        "id": "invalid_json_plain_text",
        "prompt": "讲一下遍历",
        "source_message_text": None,
        "citations": [CITATION_A],
        "llm_output": "这不是 JSON，只是一段普通文本。",
        "expected_failure_code": "validation_failed",
    },
    {
        "id": "invalid_json_array",
        "prompt": "讲一下遍历",
        "source_message_text": None,
        "citations": [CITATION_A],
        "llm_output": '["title", "content"]',
        "expected_failure_code": "validation_failed",
    },
    {
        "id": "invalid_missing_summary",
        "prompt": "讲一下遍历",
        "source_message_text": None,
        "citations": [CITATION_A],
        "llm_output": {
            "title": "缺少摘要",
            "content": {
                "title": "缺少摘要",
                "explanation": "只有解释没有摘要。",
                "key_points": ["要点"],
            },
        },
        "expected_failure_code": "validation_failed",
    },
    {
        "id": "invalid_empty_key_points",
        "prompt": "讲一下遍历",
        "source_message_text": None,
        "citations": [CITATION_A],
        "llm_output": {
            "title": "空要点",
            "content": {
                "title": "空要点",
                "summary": "摘要存在。",
                "explanation": "解释存在。",
                "key_points": [],
            },
        },
        "expected_failure_code": "validation_failed",
    },
    {
        "id": "invalid_forbidden_field",
        "prompt": "讲一下遍历",
        "source_message_text": None,
        "citations": [CITATION_A],
        "llm_output": {
            "title": "越界内容",
            "content": {
                "title": "越界内容",
                "summary": "摘要存在。",
                "explanation": "解释存在。",
                "key_points": ["要点"],
                "quiz": {"question": "不允许的字段"},
            },
        },
        "expected_failure_code": "validation_failed",
    },
    {
        "id": "invalid_content_not_object",
        "prompt": "讲一下遍历",
        "source_message_text": None,
        "citations": [CITATION_A],
        "llm_output": {"title": "错误内容", "content": "不是对象"},
        "expected_failure_code": "validation_failed",
    },
    {
        "id": "empty_citations",
        "prompt": "讲一下遍历",
        "source_message_text": None,
        "citations": [],
        "llm_output": {
            "title": "没有引用",
            "content": _content(
                "没有引用",
                summary="引用为空时不应落库。",
                explanation="逐字稿缺少可信引用。",
            ),
        },
        "expected_failure_code": "validation_failed",
    },
    {
        "id": "retrieval_tool_failure",
        "prompt": "讲一下遍历",
        "source_message_text": None,
        "citations": [],
        "retrieval_error": "no trusted learning source citations found",
        "llm_output": {
            "title": "不应到达 LLM",
            "content": _content(
                "不应到达 LLM",
                summary="检索失败。",
                explanation="检索失败时不会调用 LLM。",
            ),
        },
        "expected_failure_code": "semantic",
    },
    {
        "id": "retrieval_unknown_node",
        "prompt": "讲一下遍历",
        "source_message_text": None,
        "citations": [],
        "retrieval_error": "learning path node not found",
        "llm_output": "irrelevant",
        "expected_failure_code": "semantic",
    },
    {
        "id": "llm_upstream_error",
        "prompt": "讲一下遍历",
        "source_message_text": None,
        "citations": [CITATION_A],
        "llm_raises": "upstream provider returned HTTP 503",
        "llm_output": "",
        "expected_failure_code": "transient",
    },
    {
        "id": "llm_timeout",
        "prompt": "讲一下遍历",
        "source_message_text": None,
        "citations": [CITATION_A],
        "llm_raises": "LLM timed out",
        "llm_error_type": "TimeoutError",
        "llm_output": "",
        "expected_failure_code": "transient",
    },
    {
        "id": "cancelled_before_worker",
        "prompt": "讲一下遍历",
        "source_message_text": None,
        "citations": [CITATION_A],
        "llm_output": {
            "title": "不应生成",
            "content": _content(
                "不应生成",
                summary="取消后不生成。",
                explanation="任务在开始前被取消。",
            ),
        },
        "expected_failure_code": "cancelled",
    },
]


SUCCESS_EVENT_TYPES = [
    "turn_started",
    "agent_step_started",
    "agent_step_started",
    "artifact_created",
    "turn_completed",
]

SEMANTIC_FAILURE_EVENT_TYPES = [
    "turn_started",
    "agent_step_started",
    "turn_failed",
]

GENERATION_FAILURE_EVENT_TYPES = [
    "turn_started",
    "agent_step_started",
    "agent_step_started",
    "turn_failed",
]

CANCELLED_EVENT_TYPES = [
    "turn_started",
    "turn_stopped",
]


def expected_student_event_types(case: dict[str, Any]) -> list[str]:
    """Return the frontend-visible event sequence for *case*."""
    code = case["expected_failure_code"]
    if code is None:
        return list(SUCCESS_EVENT_TYPES)
    if code == "cancelled":
        return list(CANCELLED_EVENT_TYPES)
    if code == "semantic":
        return list(SEMANTIC_FAILURE_EVENT_TYPES)
    return list(GENERATION_FAILURE_EVENT_TYPES)


assert len(GOLDEN_CASES) >= 20
assert len({case["id"] for case in GOLDEN_CASES}) == len(GOLDEN_CASES)
