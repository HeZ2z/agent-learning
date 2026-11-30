"""Code lab submission, judge mapping, and profile update services."""

from __future__ import annotations

import ast
import json
import textwrap
import urllib.error
import urllib.request
from dataclasses import dataclass
from typing import Any, Protocol
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models.resource_studio import (
    ResourceStudioGenerationSource,
    ResourceStudioItemType,
    ResourceStudioVersion,
)
from app.models.runtime import (
    ERROR_MODE_TAGS,
    STYLE_HINT_TAGS,
    AsyncTask,
    CodeLabSubmissionAttempt,
    CodeLabSubmission,
    CodeSubmissionAttemptStatus,
    CodeSubmissionInputMode,
    CodeSubmissionRejectionCode,
    CodeSubmissionStatus,
    LearningPack,
    LearningSession,
    LearningSessionState,
    ResourceItem,
    ResourceType,
    StudentProfile,
    TaskKind,
    TaskStatus,
    default_error_mode_stats,
    default_style_hint_stats,
)

PREORDER_ALLOWED_ERROR_TAGS = ("BASE_CASE_MISSING", "RECURSION_ORDER_WRONG", "NULL_SAFETY")
PREORDER_ALLOWED_STYLE_HINTS = STYLE_HINT_TAGS
PREORDER_SOURCE_REF = "KB/tree_binary_tree/preorder_recursive"
ERROR_SOURCE_REFS = {
    "BASE_CASE_MISSING": "KB/error_patterns/base_case_missing",
    "RECURSION_ORDER_WRONG": "KB/error_patterns/recursion_order_wrong",
    "NULL_SAFETY": "KB/error_patterns/null_safety",
}
STYLE_SOURCE_REFS = {
    "ITERATIVE_NOT_EXPECTED": "KB/style_hints/iterative_not_expected",
}
PREORDER_NORMALIZER_VERSION = "preorder_normalizer_v1"
VALIDATION_ERROR_CODE = "CODE_LAB_SUBMISSION_VALIDATION_FAILED"


class CodeLabConflictError(Exception):
    """Raised when a code-lab submission violates the learning workflow state."""


class JudgeInfrastructureError(Exception):
    """Raised when the isolated judge service cannot evaluate a submission."""


@dataclass(frozen=True)
class SubmissionViolation:
    """One stable code-submission validation violation."""

    code: str
    message: str
    line: int | None = None
    column: int | None = None

    def to_api(self) -> dict[str, Any]:
        return {
            "code": self.code,
            "message": self.message,
            "line": self.line,
            "column": self.column,
        }


class SubmissionValidationFailure(Exception):
    """Raised before a code-lab submission is accepted for judging."""

    def __init__(
            self,
            input_mode: CodeSubmissionInputMode,
            rejection_code: CodeSubmissionRejectionCode,
            violations: list[SubmissionViolation],
    ) -> None:
        super().__init__(violations[0].message if violations else rejection_code.value)
        self.input_mode = input_mode
        self.rejection_code = rejection_code
        self.violations = violations


class CodeLabSubmissionValidationError(Exception):
    """Public validation rejection with a persisted attempt id."""

    def __init__(self, attempt: CodeLabSubmissionAttempt) -> None:
        super().__init__("code-lab submission validation failed")
        self.attempt = attempt

    def to_response_body(self) -> dict[str, Any]:
        return {
            "status": "validation_failed",
            "attemptId": str(self.attempt.id),
            "code": VALIDATION_ERROR_CODE,
            "message": "提交未进入判题。",
            "details": {
                "inputMode": self.attempt.input_mode.value,
                "rejectionCode": (
                    self.attempt.rejection_code.value if self.attempt.rejection_code else None
                ),
                "violations": self.attempt.violations,
            },
        }


@dataclass(frozen=True)
class CaseExecution:
    """One isolated preorder test-case execution result."""

    case_id: str
    expected: list[int]
    actual: Any = None
    error: str = ""


@dataclass(frozen=True)
class PreorderExecution:
    """Raw execution facts returned by the judge adapter."""

    cases: list[CaseExecution]


@dataclass(frozen=True)
class JudgeResult:
    """Canonical judge result persisted on CodeLabSubmission."""

    passed: bool
    failed_cases: list[str]
    error_mode_tags: list[str]
    style_hints: list[str]
    source_refs: list[str]
    judge_output: dict[str, Any]


@dataclass(frozen=True)
class NormalizedSubmission:
    """Server-generated executable code for the fixed preorder lab."""

    source: str
    input_mode: CodeSubmissionInputMode
    normalizer_version: str


class CodeLabJudgeAdapter(Protocol):
    """Boundary for isolated code execution."""

    def execute_preorder(self, raw_code: str) -> PreorderExecution:
        """Execute the fixed preorder code lab through the isolated judge."""


class PistonJudgeAdapter:
    """Piston-backed judge adapter using stdlib HTTP."""

    def __init__(
            self,
            base_url: str,
            timeout_seconds: float,
            language_version: str,
            output_limit: int = 10_000,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.timeout_seconds = timeout_seconds
        self.language_version = language_version
        self.output_limit = output_limit

    def execute_preorder(self, raw_code: str) -> PreorderExecution:
        payload = {
            "language": "python",
            "version": self.language_version,
            "files": [{"name": "main.py", "content": build_preorder_wrapper(raw_code)}],
        }
        request = urllib.request.Request(
            f"{self.base_url}/api/v2/execute",
            data=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        try:
            with urllib.request.urlopen(request, timeout=self.timeout_seconds) as response:
                body = response.read(self.output_limit + 1)
        except (TimeoutError, urllib.error.URLError, urllib.error.HTTPError) as exc:
            raise JudgeInfrastructureError(f"Piston judge request failed: {exc}") from exc

        if len(body) > self.output_limit:
            raise JudgeInfrastructureError("Piston judge output exceeded limit")
        try:
            response_data = json.loads(body.decode("utf-8"))
            run = response_data.get("run") or {}
            stdout = str(run.get("stdout") or "")
            stderr = str(run.get("stderr") or "")
            if stderr and not stdout:
                raise JudgeInfrastructureError(stderr[:500])
            result_payload = json.loads(stdout.strip().splitlines()[-1])
            return PreorderExecution(
                cases=[
                    CaseExecution(
                        case_id=item["caseId"],
                        expected=item["expected"],
                        actual=item.get("actual"),
                        error=item.get("error", ""),
                    )
                    for item in result_payload["cases"]
                ]
            )
        except (KeyError, IndexError, TypeError, ValueError, json.JSONDecodeError) as exc:
            raise JudgeInfrastructureError("Piston judge returned an invalid payload") from exc


def submit_code_lab(
        db: Session,
        session_id: UUID,
        resource_item_id: UUID,
        raw_code: str,
        judge_adapter: CodeLabJudgeAdapter,
) -> tuple[CodeLabSubmission, AsyncTask]:
    """Persist a submission and run the v0.1 synchronous judge bridge."""
    learning_session = db.get(LearningSession, session_id)
    if learning_session is None:
        raise LookupError("learning session not found")
    resource_item = db.get(ResourceItem, resource_item_id)
    _guard_code_lab_submission(learning_session, resource_item, db)

    attempt = CodeLabSubmissionAttempt(
        learning_session_id=learning_session.id,
        resource_item_id=resource_item_id,
        raw_code=raw_code,
        input_mode=CodeSubmissionInputMode.UNKNOWN,
        normalizer_version=PREORDER_NORMALIZER_VERSION,
        status=CodeSubmissionAttemptStatus.REJECTED,
        violations=[],
    )
    db.add(attempt)
    db.flush()
    try:
        normalized = normalize_code_lab_submission(raw_code)
        validate_static_safety(normalized.source, normalized.input_mode)
    except SubmissionValidationFailure as exc:
        attempt.input_mode = exc.input_mode
        attempt.rejection_code = exc.rejection_code
        attempt.violations = [violation.to_api() for violation in exc.violations]
        db.commit()
        raise CodeLabSubmissionValidationError(attempt) from exc

    attempt.input_mode = normalized.input_mode
    attempt.normalizer_version = normalized.normalizer_version
    attempt.status = CodeSubmissionAttemptStatus.ACCEPTED
    attempt.rejection_code = None
    attempt.violations = []

    task = AsyncTask(
        learning_session_id=learning_session.id,
        kind=TaskKind.CODE_LAB_SUBMISSION,
        status=TaskStatus.QUEUED,
        stage="queued",
        message="判题任务已创建",
    )
    db.add(task)
    db.flush()
    submission = CodeLabSubmission(
        learning_session_id=learning_session.id,
        attempt_id=attempt.id,
        resource_item_id=resource_item_id,
        async_task_id=task.id,
        status=CodeSubmissionStatus.QUEUED,
        raw_code=raw_code,
        normalized_code=normalized.source,
        input_mode=normalized.input_mode,
        normalizer_version=normalized.normalizer_version,
    )
    db.add(submission)
    db.commit()

    task.status = TaskStatus.RUNNING
    task.stage = "executing_tests"
    task.message = "正在运行测试用例"
    submission.status = CodeSubmissionStatus.RUNNING
    db.commit()

    try:
        # Intentional v0.1 bridge: the public API is async-shaped, but this request
        # synchronously waits for Piston until a real worker queue is introduced.
        execution = judge_adapter.execute_preorder(normalized.source)
        judge_result = map_preorder_result(normalized.source, execution)
    except JudgeInfrastructureError as exc:
        _mark_submission_failed(db, submission, task, str(exc))
        return submission, task

    submission.status = CodeSubmissionStatus.COMPLETED
    submission.passed = judge_result.passed
    submission.failed_cases = judge_result.failed_cases
    submission.error_mode_tags = judge_result.error_mode_tags
    submission.style_hints = judge_result.style_hints
    submission.source_refs = judge_result.source_refs
    submission.judge_output = judge_result.judge_output
    task.stage = "updating_profile"
    task.message = "正在更新学生画像"
    db.commit()

    try:
        _upsert_mistake_analysis(db, learning_session, judge_result)
        _create_profile_version_from_submission(db, learning_session, submission, judge_result)
        task.status = TaskStatus.COMPLETED
        task.stage = "judged"
        task.message = "判题完成"
        task.result = {"submissionId": str(submission.id)}
        db.commit()
    except Exception as exc:
        db.rollback()
        refreshed_task = db.get(AsyncTask, task.id)
        if refreshed_task is not None:
            refreshed_task.status = TaskStatus.FAILED
            refreshed_task.stage = "profile_update_failed"
            refreshed_task.message = "学生画像更新失败"
            refreshed_task.error = str(exc)
            db.commit()
            task = refreshed_task
    return submission, task


def map_preorder_result(raw_code: str, execution: PreorderExecution) -> JudgeResult:
    """Map isolated execution facts to the preorder judge result contract."""
    case_payloads = [
        {
            "caseId": case.case_id,
            "expected": case.expected,
            "actual": case.actual,
            "error": case.error,
        }
        for case in execution.cases
    ]
    failed_cases = [
        case.case_id
        for case in execution.cases
        if case.error or not _strict_list_equal(case.actual, case.expected)
    ]
    passed = not failed_cases
    error_tags: list[str] = []
    style_hints: list[str] = []

    if passed:
        if _looks_iterative(raw_code):
            style_hints.append("ITERATIVE_NOT_EXPECTED")
    else:
        error_tags = _map_preorder_error_tags(execution)

    _validate_tags(error_tags, PREORDER_ALLOWED_ERROR_TAGS, ERROR_MODE_TAGS)
    _validate_tags(style_hints, PREORDER_ALLOWED_STYLE_HINTS, STYLE_HINT_TAGS)
    source_refs = _source_refs_for(error_tags, style_hints)
    return JudgeResult(
        passed=passed,
        failed_cases=failed_cases,
        error_mode_tags=error_tags,
        style_hints=style_hints,
        source_refs=source_refs,
        judge_output={"cases": case_payloads},
    )


def build_preorder_wrapper(raw_code: str) -> str:
    """Build the Python script sent to Piston for the fixed preorder lab."""
    return f"""
import json
from typing import List, Optional


class TreeNode:
    def __init__(self, val=0, left=None, right=None):
        self.val = val
        self.left = left
        self.right = right


{raw_code}


CASES = [
    ("standard_tree", TreeNode(1, TreeNode(2), TreeNode(3)), [1, 2, 3]),
    ("empty_tree", None, []),
    ("right_skewed_tree", TreeNode(1, None, TreeNode(2, None, TreeNode(3))), [1, 2, 3]),
]

results = []
for case_id, root, expected in CASES:
    try:
        actual = preorder_traversal(root)
        results.append({{"caseId": case_id, "expected": expected, "actual": actual}})
    except Exception as exc:
        results.append({{
            "caseId": case_id,
            "expected": expected,
            "error": type(exc).__name__ + ": " + str(exc),
        }})

print(json.dumps({{"cases": results}}, ensure_ascii=False))
"""


def normalize_code_lab_submission(raw_code: str) -> NormalizedSubmission:
    """Normalize accepted preorder submissions into one executable function."""
    try:
        module = ast.parse(raw_code)
    except SyntaxError:
        return _normalize_function_body(raw_code)

    if len(module.body) == 1 and isinstance(module.body[0], (ast.FunctionDef, ast.AsyncFunctionDef)):
        return _normalize_function_definition(module.body[0])
    if any(isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)) for node in module.body):
        node = next(
            node
            for node in module.body
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))
        )
        _raise_validation(
            CodeSubmissionInputMode.UNKNOWN,
            CodeSubmissionRejectionCode.UNSUPPORTED_TOP_LEVEL_CONSTRUCT,
            "UNSUPPORTED_TOP_LEVEL_CONSTRUCT",
            "函数补全题不允许提交多个顶层定义或类定义。",
            node,
        )
    return _normalize_function_body(raw_code)


def _normalize_function_definition(node: ast.FunctionDef | ast.AsyncFunctionDef) -> NormalizedSubmission:
    input_mode = CodeSubmissionInputMode.FUNCTION_DEFINITION
    if isinstance(node, ast.AsyncFunctionDef):
        _raise_validation(
            input_mode,
            CodeSubmissionRejectionCode.UNSUPPORTED_TOP_LEVEL_CONSTRUCT,
            "ASYNC_FUNCTION_NOT_ALLOWED",
            "当前题目不允许提交 async def。",
            node,
        )
    if node.decorator_list:
        _raise_validation(
            input_mode,
            CodeSubmissionRejectionCode.UNSUPPORTED_TOP_LEVEL_CONSTRUCT,
            "DISALLOWED_DECORATOR",
            "当前题目不允许函数装饰器。",
            node.decorator_list[0],
        )
    if node.name != "preorder_traversal":
        _raise_validation(
            input_mode,
            CodeSubmissionRejectionCode.WRONG_FUNCTION_NAME,
            "WRONG_FUNCTION_NAME",
            "函数名必须是 preorder_traversal。",
            node,
        )
    if not _has_single_root_parameter(node.args):
        _raise_validation(
            input_mode,
            CodeSubmissionRejectionCode.WRONG_PARAMETER_LIST,
            "WRONG_PARAMETER_LIST",
            "函数参数必须正好是 root。",
            node,
        )

    normalized = ast.FunctionDef(
        name="preorder_traversal",
        args=ast.arguments(
            posonlyargs=[],
            args=[ast.arg(arg="root")],
            vararg=None,
            kwonlyargs=[],
            kw_defaults=[],
            kwarg=None,
            defaults=[],
        ),
        body=node.body,
        decorator_list=[],
        returns=None,
        type_comment=None,
    )
    ast.fix_missing_locations(normalized)
    source = ast.unparse(normalized)
    return NormalizedSubmission(
        source=source,
        input_mode=input_mode,
        normalizer_version=PREORDER_NORMALIZER_VERSION,
    )


def _normalize_function_body(raw_code: str) -> NormalizedSubmission:
    input_mode = CodeSubmissionInputMode.FUNCTION_BODY
    indented_body = textwrap.indent(raw_code.strip() or "pass", "    ")
    wrapped = f"def preorder_traversal(root):\n{indented_body}\n"
    try:
        module = ast.parse(wrapped)
    except SyntaxError as exc:
        _raise_validation(
            CodeSubmissionInputMode.UNKNOWN,
            CodeSubmissionRejectionCode.INVALID_SYNTAX,
            "INVALID_SYNTAX",
            f"代码语法无效：{exc.msg}。",
            exc,
        )
    return NormalizedSubmission(
        source=wrapped.rstrip(),
        input_mode=input_mode,
        normalizer_version=PREORDER_NORMALIZER_VERSION,
    )


def validate_static_safety(
        raw_code: str,
        input_mode: CodeSubmissionInputMode = CodeSubmissionInputMode.UNKNOWN,
) -> None:
    """Reject obvious unsafe constructs before sending code to the isolated judge."""
    try:
        tree = ast.parse(raw_code)
    except SyntaxError as exc:
        _raise_validation(
            CodeSubmissionInputMode.UNKNOWN,
            CodeSubmissionRejectionCode.INVALID_SYNTAX,
            "INVALID_SYNTAX",
            f"代码语法无效：{exc.msg}。",
            exc,
        )

    blocked_names = {"open", "eval", "exec", "__import__", "compile", "globals", "locals", "vars"}
    blocked_modules = {"os", "pathlib", "subprocess", "socket", "shutil", "sys"}
    for node in ast.walk(tree):
        if isinstance(node, ast.ClassDef):
            _raise_validation(
                input_mode,
                CodeSubmissionRejectionCode.UNSUPPORTED_TOP_LEVEL_CONSTRUCT,
                "UNSUPPORTED_TOP_LEVEL_CONSTRUCT",
                "函数补全题不允许提交类定义。",
                node,
            )
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            _raise_validation(
                input_mode,
                CodeSubmissionRejectionCode.DISALLOWED_IMPORT,
                "DISALLOWED_IMPORT",
                "当前题目不允许导入 os、sys、subprocess 等模块。",
                node,
            )
        if isinstance(node, ast.Call):
            call_name = _call_name(node.func)
            if call_name in blocked_names or call_name.split(".", 1)[0] in blocked_modules:
                _raise_validation(
                    input_mode,
                    CodeSubmissionRejectionCode.DISALLOWED_CALL,
                    "DISALLOWED_CALL",
                    f"当前题目不允许调用 {call_name}。",
                    node,
                )
        if isinstance(node, ast.Name) and node.id in blocked_modules:
            _raise_validation(
                input_mode,
                CodeSubmissionRejectionCode.DISALLOWED_NAME,
                "DISALLOWED_NAME",
                f"当前题目不允许使用 {node.id}。",
                node,
            )


def _has_single_root_parameter(args: ast.arguments) -> bool:
    return (
            not args.posonlyargs
            and len(args.args) == 1
            and args.args[0].arg == "root"
            and args.vararg is None
            and not args.kwonlyargs
            and args.kwarg is None
            and not args.defaults
    )


def _raise_validation(
        input_mode: CodeSubmissionInputMode,
        rejection_code: CodeSubmissionRejectionCode,
        violation_code: str,
        message: str,
        node: ast.AST | SyntaxError,
) -> None:
    line = getattr(node, "lineno", None)
    column = getattr(node, "col_offset", None)
    if column is not None:
        column += 1
    raise SubmissionValidationFailure(
        input_mode=input_mode,
        rejection_code=rejection_code,
        violations=[
            SubmissionViolation(
                code=violation_code,
                message=message,
                line=line,
                column=column,
            )
        ],
    )


def _guard_code_lab_submission(
        learning_session: LearningSession,
        resource_item: ResourceItem | None,
        db: Session,
) -> None:
    if learning_session.state != LearningSessionState.AWAITING_FEEDBACK:
        raise CodeLabConflictError("learning session is not awaiting feedback")
    if resource_item is None:
        raise CodeLabConflictError("resource item does not belong to current learning pack")
    if resource_item.learning_pack_id != learning_session.current_learning_pack_id:
        raise CodeLabConflictError("resource item does not belong to current learning pack")
    if resource_item.type != ResourceType.CODE_LAB:
        raise CodeLabConflictError("resource item is not a code_lab")

    # Enforce learning completion gate: the student must have explicitly
    # clicked "完成学习，进入练习" before submitting code_lab.
    pack = db.get(LearningPack, resource_item.learning_pack_id)
    if pack is None:
        raise CodeLabConflictError("no current learning pack")
    orchestrator_ctx = dict(learning_session.orchestrator_context) or {}
    completed_node_ids = orchestrator_ctx.get("completedLearningNodeIds", [])
    if str(pack.learning_path_node_id) not in completed_node_ids:
        raise CodeLabConflictError("learning node has not been completed yet")


def _mark_submission_failed(
        db: Session,
        submission: CodeLabSubmission,
        task: AsyncTask,
        error: str,
) -> None:
    submission.status = CodeSubmissionStatus.FAILED
    submission.judge_error = error
    task.status = TaskStatus.FAILED
    task.stage = "judge_failed"
    task.message = "判题服务失败"
    task.error = error
    db.commit()


def _create_profile_version_from_submission(
        db: Session,
        learning_session: LearningSession,
        submission: CodeLabSubmission,
        judge_result: JudgeResult,
) -> StudentProfile:
    current_profile = (
        db.get(StudentProfile, learning_session.current_profile_id)
        if learning_session.current_profile_id is not None
        else None
    )
    error_stats = dict(
        current_profile.error_mode_stats if current_profile is not None else default_error_mode_stats()
    )
    style_stats = dict(
        current_profile.style_hint_stats
        if current_profile is not None
        else default_style_hint_stats()
    )
    for tag in ERROR_MODE_TAGS:
        error_stats.setdefault(tag, 0)
    for tag in STYLE_HINT_TAGS:
        style_stats.setdefault(tag, 0)
    for tag in judge_result.error_mode_tags:
        error_stats[tag] += 1
    for tag in judge_result.style_hints:
        style_stats[tag] += 1

    previous_code_ability = current_profile.code_ability if current_profile is not None else {}
    evidence_count = int(previous_code_ability.get("evidenceCount", 0)) + 1
    code_ability = {
        "status": "measured",
        "score": 0.8 if judge_result.passed else 0.25,
        "confidence": 0.66,
        "evidenceCount": evidence_count,
        "lastEvidenceRef": str(submission.id),
    }
    version = (current_profile.version if current_profile is not None else 0) + 1
    profile = StudentProfile(
        student_id=learning_session.student_id,
        learning_session_id=learning_session.id,
        version=version,
        summary=current_profile.summary if current_profile is not None else "",
        goals=dict(current_profile.goals) if current_profile is not None else {},
        resource_preferences=(
            dict(current_profile.resource_preferences) if current_profile is not None else {}
        ),
        weak_modules=list(current_profile.weak_modules) if current_profile is not None else [],
        stuck_point_types=(
            list(current_profile.stuck_point_types) if current_profile is not None else []
        ),
        knowledge_point_mastery=(
            list(current_profile.knowledge_point_mastery) if current_profile is not None else []
        ),
        error_mode_stats=error_stats,
        style_hint_stats=style_stats,
        code_ability=code_ability,
        path_planning_hints=(
            dict(current_profile.path_planning_hints) if current_profile is not None else {}
        ),
        evidence_refs=(
            list(current_profile.evidence_refs) if current_profile is not None else []
        ) + [f"code_lab_submission:{submission.id}"],
        analysis_provider=(
            current_profile.analysis_provider
            if current_profile is not None
            else "rule_based"
        ),
    )
    db.add(profile)
    db.flush()
    learning_session.current_profile_id = profile.id
    return profile


def _map_preorder_error_tags(execution: PreorderExecution) -> list[str]:
    tags: list[str] = []
    cases = {case.case_id: case for case in execution.cases}
    empty_case = cases.get("empty_tree")
    if empty_case is not None and (
            empty_case.error or not _strict_list_equal(empty_case.actual, empty_case.expected)
    ):
        tags.append("NULL_SAFETY")
        if empty_case.error and "RecursionError" in empty_case.error:
            tags.append("BASE_CASE_MISSING")

    if any("RecursionError" in case.error for case in execution.cases):
        tags.append("BASE_CASE_MISSING")

    if any(_same_values_wrong_order(case.actual, case.expected) for case in execution.cases):
        tags.append("RECURSION_ORDER_WRONG")

    if not tags:
        tags.append("BASE_CASE_MISSING")
    return list(dict.fromkeys(tags))


def _source_refs_for(error_tags: list[str], style_hints: list[str]) -> list[str]:
    source_refs = [PREORDER_SOURCE_REF]
    source_refs.extend(ERROR_SOURCE_REFS[tag] for tag in error_tags if tag in ERROR_SOURCE_REFS)
    source_refs.extend(STYLE_SOURCE_REFS[tag] for tag in style_hints if tag in STYLE_SOURCE_REFS)
    return source_refs


def _validate_tags(
        tags: list[str],
        allowed_for_lab: tuple[str, ...],
        global_tags: tuple[str, ...],
) -> None:
    for tag in tags:
        if tag not in global_tags or tag not in allowed_for_lab:
            raise JudgeInfrastructureError(f"judge returned unsupported tag: {tag}")


def _strict_list_equal(actual: Any, expected: list[int]) -> bool:
    return isinstance(actual, list) and actual == expected


def _same_values_wrong_order(actual: Any, expected: list[int]) -> bool:
    return isinstance(actual, list) and actual != expected and sorted(actual) == sorted(expected)


def _looks_iterative(raw_code: str) -> bool:
    try:
        tree = ast.parse(raw_code)
    except SyntaxError:
        return False
    has_loop = any(isinstance(node, (ast.For, ast.While)) for node in ast.walk(tree))
    mentions_stack = any(isinstance(node, ast.Name) and "stack" in node.id.lower() for node in ast.walk(tree))
    return has_loop or mentions_stack


def _call_name(node: ast.expr) -> str:
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        prefix = _call_name(node.value)
        return f"{prefix}.{node.attr}" if prefix else node.attr
    return ""


def _build_mistake_analysis_content(error_mode_tags: list[str]) -> dict[str, str | list[str]]:
    """Build the fixed-template mistake_analysis content from error mode tags."""
    return {
        "summary": "你的代码提交存在以下错误模式：",
        "errorModes": list(error_mode_tags),
        "suggestions": "请重新阅读递归基例处理、空树处理和访问顺序相关的知识卡片，再尝试提交。",
    }


def _upsert_mistake_analysis(
        db: Session,
        learning_session: LearningSession,
        judge_result: JudgeResult,
) -> None:
    """Create or update a mistake_analysis ResourceItem when code_lab fails with error tags.

    Also creates a ``ResourceStudioVersion`` with ``code_evidence`` generation source
    so the resource studio projection reflects the latest mistake analysis.
    """
    if judge_result.passed or not judge_result.error_mode_tags:
        return

    pack_id = learning_session.current_learning_pack_id
    if pack_id is None:
        return

    existing = db.scalar(
        select(ResourceItem).where(
            ResourceItem.learning_pack_id == pack_id,
            ResourceItem.type == ResourceType.MISTAKE_ANALYSIS,
        )
    )

    content = _build_mistake_analysis_content(judge_result.error_mode_tags)
    source_refs = _source_refs_for(judge_result.error_mode_tags, [])

    if existing is not None:
        existing.title = "错题卡点解析"
        existing.content = content
        existing.source_refs = source_refs
        existing.completion_status = "not_started"
    else:
        max_pos = db.scalar(
            select(func.max(ResourceItem.position)).where(
                ResourceItem.learning_pack_id == pack_id,
            )
        ) or 0
        new_resource = ResourceItem(
            learning_pack_id=pack_id,
            position=max_pos + 1,
            type=ResourceType.MISTAKE_ANALYSIS,
            title="错题卡点解析",
            content=content,
            source_refs=source_refs,
        )
        db.add(new_resource)

        try:
            db.flush()
        except IntegrityError:
            db.rollback()
            existing_after = db.scalar(
                select(ResourceItem).where(
                    ResourceItem.learning_pack_id == pack_id,
                    ResourceItem.type == ResourceType.MISTAKE_ANALYSIS,
                )
            )
            if existing_after is None:
                raise
            existing_after.title = "错题卡点解析"
            existing_after.content = content
            existing_after.source_refs = source_refs
            existing_after.completion_status = "not_started"

    # ── Also create a ResourceStudioVersion (code_evidence source) ──
    _create_studio_mistake_version(db, learning_session, judge_result, content)


def _create_studio_mistake_version(
    db: Session,
    learning_session: LearningSession,
    judge_result: JudgeResult,
    content: dict[str, str | list[str]],
) -> None:
    """Create a ``ResourceStudioVersion`` for mistake_analysis from code_lab evidence.

    Uses the session's current learning pack node to scope the version.
    """
    pack_id = learning_session.current_learning_pack_id
    if pack_id is None:
        return

    pack = db.get(LearningPack, pack_id)
    if pack is None:
        return

    session_id = learning_session.id
    node_id = pack.learning_path_node_id

    # Calculate next version number
    max_version = db.scalar(
        select(func.max(ResourceStudioVersion.version)).where(
            ResourceStudioVersion.learning_session_id == session_id,
            ResourceStudioVersion.learning_path_node_id == node_id,
            ResourceStudioVersion.resource_type == ResourceStudioItemType.MISTAKE_ANALYSIS.value,
        )
    ) or 0

    # Build citations from error mode source_refs
    source_refs = _source_refs_for(judge_result.error_mode_tags, [])
    citations = [
        {
            "citationId": f"ce_{i}",
            "sourceType": "code_evidence",
            "sourceRef": ref,
            "label": ref,
            "snippet": ref,
            "locator": {"kind": "source_ref", "sourceId": ref, "segmentId": ""},
        }
        for i, ref in enumerate(source_refs)
    ]

    studio_version = ResourceStudioVersion(
        learning_session_id=session_id,
        learning_path_node_id=node_id,
        resource_type=ResourceStudioItemType.MISTAKE_ANALYSIS.value,
        version=max_version + 1,
        generation_status="ready",
        title="错题卡点解析",
        content=content,
        citations=citations,
        generation_source=ResourceStudioGenerationSource.CODE_EVIDENCE.value,
        generation_input={
            "errorModeTags": list(judge_result.error_mode_tags),
            "passed": judge_result.passed,
            "submissionSourceRefs": source_refs,
        },
    )
    db.add(studio_version)
    db.flush()
