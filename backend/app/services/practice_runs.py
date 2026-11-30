"""Practice run service — side-effect-free code execution for code_lab examples.

This module is intentionally separate from code_lab.py's formal submission flow.
It does NOT:
- Write PracticeSubmission records
- Update node status, best_score, or student profile
- Generate mistake analysis or weak signals
- Trigger nextAction computation
"""

from __future__ import annotations

import json
import time
import urllib.error
import urllib.request
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy.orm import Session

from app.models.runtime import (
    LearningPathNode,
    LearningPathNodeStatus,
    LearningSession,
)
from app.services.code_lab import (
    SubmissionValidationFailure,
    normalize_code_lab_submission,
    validate_static_safety,
)
from app.services.practice_config import PracticeConfigLoader, PracticeExample


class PracticeRunValidationError(ValueError):
    """Practice run request rejected for a known reason."""


class PracticeItemNotFoundError(PracticeRunValidationError):
    """The requested practice item does not exist."""


class PracticeItemTypeMismatchError(PracticeRunValidationError):
    """The practice item is not of the expected type."""


class PracticeRunNotAvailableError(PracticeRunValidationError):
    """The code_lab item is not currently supported for practice runs."""


def run_practice_examples(
    db: Session,
    session_id: UUID,
    node_id: UUID,
    practice_item_id: str,
    raw_code: str,
    practice_config_loader: PracticeConfigLoader,
    course_fact_loader: Any,
    piston_base_url: str,
    piston_timeout_seconds: float = 15.0,
    piston_language_version: str = "3.10.0",
) -> dict[str, Any]:
    """Run practice examples for a code_lab item without side effects.

    Returns a ``PracticeRunResponse`` dict:

        {
            "runId": str,
            "status": "passed" | "failed" | "rejected" | "judge_error",
            "durationMs": int,
            "stdout": str,
            "stderr": str | None,
            "message": str | None,
            "caseResults": [...],
        }

    Raises
    ------
    LookupError
        If session, node, or practice config cannot be found (→ 404).
    ValueError
        If the practice item is not a code_lab, has no examples,
        or has an unsupported function_name (→ 422).
    """
    # ── Step 1: Look up session & node ─────────────────────────────
    session = db.get(LearningSession, session_id)
    if session is None:
        raise LookupError("learning session not found")

    node = db.get(LearningPathNode, node_id)
    if node is None:
        raise LookupError("path node not found")

    if (
        session.current_learning_path_id is not None
        and node.learning_path_id != session.current_learning_path_id
    ):
        raise LookupError(
            "path node does not belong to the current session's learning path"
        )

    if node.status == LearningPathNodeStatus.LOCKED.value:
        raise PracticeRunValidationError(
            "path node is locked and cannot be practiced"
        )

    # ── Step 2: Find CourseFactNode → PracticeConfig ───────────────
    if node.course_fact_node_id is None:
        raise LookupError("path node has no course_fact_node_id")

    fact_node = course_fact_loader.get_node(node.course_fact_node_id)
    if fact_node is None or not fact_node.knowledge_node_refs:
        raise LookupError("course fact node or knowledge refs not found")

    config = practice_config_loader.get_config(fact_node.knowledge_node_refs[0])
    if config is None:
        raise LookupError("practice config not found")

    # ── Step 3: Find and validate practice item ────────────────────
    item = None
    for pi in config.practice_items:
        if pi.id == practice_item_id:
            item = pi
            break
    if item is None:
        raise PracticeItemNotFoundError(
            f"practice item '{practice_item_id}' not found"
        )

    if item.type != "code_lab":
        raise PracticeItemTypeMismatchError(
            f"practice item '{practice_item_id}' is type "
            f"'{item.type}', expected 'code_lab'"
        )

    if not item.examples:
        raise PracticeRunNotAvailableError(
            f"practice item '{practice_item_id}' has no examples to run"
        )

    spec = item.spec or {}
    function_name = spec.get("function_name", "")
    if not function_name:
        raise PracticeRunNotAvailableError(
            f"practice item '{practice_item_id}' has no function_name in spec"
        )
    if function_name != "preorder_traversal":
        raise PracticeRunNotAvailableError(
            f"unsupported function '{function_name}'; "
            f"only 'preorder_traversal' is supported in v1"
        )

    # ── Step 4: Pre-filtering (reuse code_lab validation) ──────────
    try:
        normalized = normalize_code_lab_submission(raw_code)
        validate_static_safety(normalized.source, normalized.input_mode)
    except SubmissionValidationFailure as exc:
        message = (
            exc.violations[0].message
            if exc.violations
            else "代码未通过预筛选"
        )
        return _rejected_response(message)

    # ── Step 5: Build wrapper & execute via Piston ─────────────────
    wrapper = _build_examples_wrapper(
        normalized.source, item.examples, function_name
    )

    start = time.monotonic()
    try:
        piston_result = _execute_on_piston(
            wrapper,
            base_url=piston_base_url,
            timeout=piston_timeout_seconds,
            language_version=piston_language_version,
        )
    except RuntimeError as exc:
        return _judge_error_response(
            duration_ms=0,
            stdout="",
            stderr=str(exc),
            message="判题服务不可用",
        )
    duration_ms = int((time.monotonic() - start) * 1000)

    stdout = piston_result["stdout"]
    stderr = piston_result["stderr"]

    # Parse JSON from the last line of stdout
    try:
        result_payload = json.loads(stdout.strip().splitlines()[-1])
        raw_cases = result_payload["cases"]
    except (IndexError, KeyError, json.JSONDecodeError, TypeError):
        return _judge_error_response(
            duration_ms=duration_ms,
            stdout=stdout,
            stderr=stderr,
            message="判题返回了无效的输出格式",
        )

    # Validate case count and identity
    expected_case_names = {e.name for e in item.examples}
    actual_case_ids = {c.get("caseId") for c in raw_cases if isinstance(c, dict)}

    if len(raw_cases) != len(item.examples):
        return _judge_error_response(
            duration_ms=duration_ms,
            stdout=stdout,
            stderr=stderr,
            message=(
                f"case count mismatch: expected {len(item.examples)}, "
                f"got {len(raw_cases)}"
            ),
        )
    if actual_case_ids != expected_case_names:
        return _judge_error_response(
            duration_ms=duration_ms,
            stdout=stdout,
            stderr=stderr,
            message=(
                f"case identity mismatch: expected "
                f"{expected_case_names}, got {actual_case_ids}"
            ),
        )

    # ── Step 6: Build case results & determine status ──────────────
    case_results: list[dict[str, Any]] = []
    all_passed = True

    example_map = {e.name: e for e in item.examples}

    for raw_case in raw_cases:
        name = raw_case.get("caseId", "")
        error = raw_case.get("error", "")
        actual = str(raw_case.get("actual", ""))
        matching = example_map.get(name)
        expected = matching.expected if matching else ""

        passed = not error and actual == expected
        if not passed:
            all_passed = False

        case_results.append(
            {
                "name": name,
                "passed": passed,
                "actual": actual,
                "expected": expected,
                "explanation": matching.explanation if matching else None,
            }
        )

    if stderr and not stdout:
        return _judge_error_response(
            duration_ms=duration_ms,
            stdout=stdout,
            stderr=stderr,
            message=stderr[:500],
        )

    if all_passed:
        status = "passed"
        message: str | None = None
    else:
        status = "failed"
        message = None

    return {
        "runId": str(uuid4()),
        "status": status,
        "durationMs": duration_ms,
        "stdout": stdout,
        "stderr": stderr or None,
        "message": message,
        "caseResults": case_results,
    }


# ── Internal helpers ─────────────────────────────────────────────────


def _build_examples_wrapper(
    normalized_code: str,
    examples: list[PracticeExample],
    function_name: str,
) -> str:
    """Build a Python wrapper script that runs each example through Piston.

    The wrapper is constructed at runtime from the normalized student code
    and the practice item's example list.  It executes the student's function
    against each example's input and prints a JSON summary to stdout.
    """
    examples_json = json.dumps(
        [
            {"name": e.name, "input": e.input, "expected": e.expected}
            for e in examples
        ],
        ensure_ascii=False,
    )

    return f"""
import json
from typing import List, Optional


class TreeNode:
    def __init__(self, val=0, left=None, right=None):
        self.val = val
        self.left = left
        self.right = right


def _build_tree(data):
    \"\"\"Build a binary tree from LeetCode-style level-order list.\"\"\"
    if not data:
        return None
    nodes = [None if v is None else TreeNode(v) for v in data]
    root = nodes[0]
    for i in range(len(nodes)):
        if nodes[i] is not None:
            left_idx = 2 * i + 1
            right_idx = 2 * i + 2
            if left_idx < len(nodes):
                nodes[i].left = nodes[left_idx]
            if right_idx < len(nodes):
                nodes[i].right = nodes[right_idx]
    return root


{normalized_code}


EXAMPLES = {examples_json}

results = []
for ex in EXAMPLES:
    try:
        root = _build_tree(json.loads(ex["input"]))
        raw_actual = {function_name}(root)
        if raw_actual is None:
            actual = "None"
        elif isinstance(raw_actual, (list, tuple)):
            actual = str(list(raw_actual))
        else:
            actual = str(raw_actual)
        results.append({{
            "caseId": ex["name"],
            "expected": ex["expected"],
            "actual": actual,
        }})
    except Exception as exc:
        results.append({{
            "caseId": ex["name"],
            "expected": ex["expected"],
            "actual": type(exc).__name__,
            "error": type(exc).__name__,
        }})

print(json.dumps({{"cases": results}}, ensure_ascii=False))
"""


def _execute_on_piston(
    wrapper_script: str,
    base_url: str,
    timeout: float,
    language_version: str,
    output_limit: int = 10_000,
) -> dict[str, str]:
    """Execute a Python script through the Piston execution API.

    Returns a dict with ``stdout`` and ``stderr`` keys.

    Raises ``RuntimeError`` on infrastructure failures (connectivity,
    timeouts, HTTP errors, oversized output, or invalid response payload).
    """
    payload = {
        "language": "python",
        "version": language_version,
        "files": [{"name": "main.py", "content": wrapper_script}],
    }
    request = urllib.request.Request(
        f"{base_url.rstrip('/')}/api/v2/execute",
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            body = response.read(output_limit + 1)
    except (TimeoutError, urllib.error.URLError, urllib.error.HTTPError) as exc:
        raise RuntimeError(f"Piston request failed: {exc}") from exc

    if len(body) > output_limit:
        raise RuntimeError("Piston output exceeded limit")

    try:
        response_data = json.loads(body.decode("utf-8"))
        run = response_data.get("run") or {}
        stdout = str(run.get("stdout") or "")
        stderr = str(run.get("stderr") or "")
        # If we got stderr but no stdout, treat as failure
        if stderr and not stdout:
            raise RuntimeError(stderr[:500])
        return {"stdout": stdout, "stderr": stderr}
    except (json.JSONDecodeError, TypeError, ValueError) as exc:
        raise RuntimeError(f"Piston returned invalid response: {exc}") from exc


def _rejected_response(message: str) -> dict[str, Any]:
    """Build a ``status=rejected`` response after pre-filtering failure."""
    return {
        "runId": str(uuid4()),
        "status": "rejected",
        "durationMs": 0,
        "stdout": "",
        "stderr": None,
        "message": message,
        "caseResults": [],
    }


def _judge_error_response(
    duration_ms: int,
    stdout: str,
    stderr: str,
    message: str,
) -> dict[str, Any]:
    """Build a ``status=judge_error`` response for Piston / infra failures."""
    return {
        "runId": str(uuid4()),
        "status": "judge_error",
        "durationMs": duration_ms,
        "stdout": stdout,
        "stderr": stderr or None,
        "message": message,
        "caseResults": [],
    }
