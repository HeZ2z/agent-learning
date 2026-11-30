"""Learning session starter graph and projection helpers."""

from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any
from uuid import UUID

from sqlalchemy.exc import IntegrityError
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.runtime import (
    CodeLabSubmission,
    CodeSubmissionStatus,
    DiagnosticReport,
    LearningPack,
    LearningPackStatus,
    LearningPathNode,
    LearningSession,
    LearningSessionState,
    NodeFeedback,
    ProfilingSubmission,
    ResourceFeedback,
    ResourceItem,
    ResourceType,
    StudentProfile,
)
from app.services.path_planning import (
    PathPlanningService,
    create_learning_path_and_pack,
    create_learning_pack_for_node,
)


MODULE_LABELS: dict[str, str] = {
    "tree_binary_tree": "树与二叉树",
    "linear_list": "线性表",
    "stack_queue": "栈与队列",
    "string": "字符串",
    "searching": "查找",
    "sorting": "排序",
    "graph": "图",
}

STUCK_POINT_LABELS: dict[str, str] = {
    "code_implementation": "代码实现困难",
    "recursion_understanding": "递归理解困难",
    "step_derivation": "步骤推导困难",
}

ANCHOR_REASON_TEXT: dict[str, str] = {
    "first_accessible_unfinished_node": "该薄弱模块来自你的学生画像，系统将它锚定到当前路径中第一个未完成且可访问的相关节点。",
    "first_upcoming_unfinished_node": "该薄弱模块来自你的学生画像，已纳入后续路径，完成前置节点后会进入可处理状态。",
    "last_completed_related_node": "该薄弱模块来自你的学生画像，在当前路径中已完成覆盖，可作为复盘入口查看。",
}


class LearningSessionConflictError(Exception):
    """Raised when the requested action conflicts with the current session state."""

    def __init__(self, message_or_code: str, message: str | None = None) -> None:
        if message is not None:
            self.error_code: str | None = message_or_code
            super().__init__(message)
        else:
            self.error_code = None
            super().__init__(message_or_code)


@dataclass(frozen=True)
class ResourceFeedbackInput:
    resource_item_id: UUID
    usefulness: str | None
    perceived_difficulty: str | None
    quality_issues: list[str]
    comment: str


@dataclass(frozen=True)
class NodeFeedbackInput:
    learning_path_node_id: UUID
    self_assessed_mastery: str | None
    help_request: str | None
    time_spent_seconds: int | None
    resource_completion: dict[str, object]
    resource_feedback: list[ResourceFeedbackInput]


@dataclass(frozen=True)
class ProfilingSubmissionInput:
    goal: dict[str, object]
    self_assessment: dict[str, object]
    preferences: dict[str, object]
    constraints: dict[str, object]
    notes: str


@dataclass(frozen=True)
class DiagnosisSubmissionInput:
    selected_question_ids: list[str]
    answers: dict[str, str]


class ProfilingSubmissionValidationError(Exception):
    """Raised when profiling evidence is rejected for semantic reasons."""

    def __init__(self, error: str, message: str, details: dict[str, object]) -> None:
        self._error = error
        self._message = message
        self._details = details

    def to_response_body(self) -> dict[str, object]:
        return {
            "error": self._error,
            "message": self._message,
            "details": self._details,
        }


def _create_session(db: Session, student_id: str) -> LearningSession:
    """Create a new learning session in IDLE state.

    Does NOT create a StudentProfile, LearningPath, LearningPack, or resources.
    The session starts with no current pointers; profiling creates the initial graph.

    Raises LearningSessionConflictError with code ACTIVE_LEARNING_SESSION_ALREADY_EXISTS
    when the student already has a learning session.
    """
    existing = db.scalar(
        select(LearningSession).where(
            LearningSession.student_id == student_id,
        ).limit(1)
    )
    if existing is not None:
        raise LearningSessionConflictError(
            "ACTIVE_LEARNING_SESSION_ALREADY_EXISTS",
            "该用户已有当前学习会话，请继续学习。",
        )

    learning_session = LearningSession(
        student_id=student_id,
        state=LearningSessionState.IDLE,
    )
    db.add(learning_session)
    db.commit()
    db.refresh(learning_session)
    return learning_session


def submit_profiling(
        db: Session,
        session_id: UUID,
        payload: ProfilingSubmissionInput,
        profile_analysis: "ProfileAnalysisService",
) -> dict[str, object]:
    """Submit profiling evidence and create initial profile.

    v0.1 change: profiling no longer creates the learning path and pack directly.
    Instead the session transitions to DIAGNOSING so the student can take a
    diagnostic assessment before path planning.

    Executes in a single transaction: all writes commit or roll back together.
    Raises LookupError for missing entities.
    Raises LearningSessionConflictError when profiling already completed.
    Raises ProfilingSubmissionValidationError when module is not available.
    """
    from app.services.profile_analysis import ProfilingEvidence, _student_profile_from_draft

    learning_session = db.get(LearningSession, session_id)
    if learning_session is None:
        raise LookupError("learning session not found")

    # Guard: must be in initial IDLE state with no existing profile/path/pack
    if (
            learning_session.state != LearningSessionState.IDLE
            or learning_session.current_profile_id is not None
            or learning_session.current_learning_path_id is not None
            or learning_session.current_learning_pack_id is not None
    ):
        raise LearningSessionConflictError("profiling already completed")

    # Validate module availability: current v0.1 only supports tree_binary_tree
    weak_modules = payload.self_assessment.get("weakModules", [])
    stuck_types = payload.self_assessment.get("stuckPointTypes", [])
    viable = (
            "tree_binary_tree" in weak_modules
            or "code_implementation" in stuck_types
            or "recursion_understanding" in stuck_types
    )
    if not viable:
        raise ProfilingSubmissionValidationError(
            error="PROFILING_MODULE_NOT_AVAILABLE",
            message="当前演示闭环只支持树与二叉树建档路径。",
            details={
                "selectedModules": list(weak_modules),
                "currentlyAvailableModules": ["tree_binary_tree"],
                "supportedMainPathModules": [
                    "linear_list",
                    "stack_queue",
                    "string",
                    "tree_binary_tree",
                    "sorting",
                ],
            },
        )

    try:
        # 1. Create ProfilingSubmission
        profiling_submission = ProfilingSubmission(
            learning_session_id=session_id,
            student_id=learning_session.student_id,
            evidence={
                "goal": dict(payload.goal),
                "selfAssessment": dict(payload.self_assessment),
                "preferences": dict(payload.preferences),
                "constraints": dict(payload.constraints),
                "notes": payload.notes,
            },
        )
        db.add(profiling_submission)
        db.flush()

        # 2. Build evidence ref and create profile via analysis service
        evidence_ref = f"profiling_submission:{profiling_submission.id}"
        evidence = ProfilingEvidence(
            goal=payload.goal,
            self_assessment=payload.self_assessment,
            preferences=payload.preferences,
            constraints=payload.constraints,
            notes=payload.notes,
        )
        result = profile_analysis.create_initial_profile(
            student_id=learning_session.student_id,
            learning_session_id=session_id,
            evidence=evidence,
            evidence_ref=evidence_ref,
        )

        # 3. Create StudentProfile(v1) from draft
        profile = _student_profile_from_draft(
            result.draft,
            student_id=learning_session.student_id,
            learning_session_id=session_id,
            analysis_provider=result.analysis_provider,
        )
        db.add(profile)
        db.flush()

        # 4. Link profiling submission to profile
        profiling_submission.derived_profile_id = profile.id

        # 5. Set session to DIAGNOSING — path/pack deferred to diagnosis
        learning_session.current_profile_id = profile.id
        learning_session.state = LearningSessionState.DIAGNOSING

        db.commit()

    except IntegrityError:
        db.rollback()
        raise LearningSessionConflictError("profiling already completed")
    except Exception:
        db.rollback()
        raise

    view = get_learning_session_view(db, session_id)
    if view is None:
        raise LookupError("session view could not be built after profiling")

    return {
        "profilingSubmissionId": str(profiling_submission.id),
        "newProfileId": str(profile.id),
        "session": view,
    }


def _create_profile_from_diagnosis(
        db: Session,
        learning_session: LearningSession,
        diagnosis_submission: DiagnosticReport,
        update: "DiagnosisProfileUpdate",
) -> StudentProfile:
    """Create a new StudentProfile version from diagnosis evidence.

    Merge rules:
    - knowledge_point_mastery: diagnosis results overwrite or append
    - weak_modules: append diagnosis signals to self-assessed modules
    - stuck_point_types: append diagnosis signals
    - error_mode_stats, style_hint_stats, code_ability: inherited from v1
    - analysis_provider: inherited from v1 (same rule as code_lab/node_feedback)
    - evidence_refs: append diagnosis_submission:{id}
    - path_planning_hints: written from diagnosis
    """
    from app.services.diagnosis import DiagnosisProfileUpdate

    profile_id = learning_session.current_profile_id
    if profile_id is None:
        raise LookupError("current profile not found")
    current = db.get(StudentProfile, profile_id)
    if current is None:
        raise LookupError("current profile not found")

    # Merge knowledge_point_mastery: diagnosis results override existing entries
    # by knowledgePointId
    existing_kpm = {str(item.get("knowledgePointId")): dict(item) for item in current.knowledge_point_mastery if isinstance(item, dict)}
    for new_item in update.knowledge_point_mastery:
        kp_id = str(new_item.get("knowledgePointId"))
        existing_kpm[kp_id] = dict(new_item)
    merged_kpm = list(existing_kpm.values())

    # Merge weak_modules: keep self-assessed, append diagnosis signals (dedupe by module)
    existing_weak_mods = {str(item.get("module")): dict(item) for item in current.weak_modules if isinstance(item, dict)}
    for new_item in update.weak_modules:
        mod = str(new_item.get("module"))
        if mod not in existing_weak_mods:
            existing_weak_mods[mod] = dict(new_item)
    merged_weak = list(existing_weak_mods.values())

    # Merge stuck_point_types: same dedup by type
    existing_stuck = {str(item.get("type")): dict(item) for item in current.stuck_point_types if isinstance(item, dict)}
    for new_item in update.stuck_point_types:
        st = str(new_item.get("type"))
        if st not in existing_stuck:
            existing_stuck[st] = dict(new_item)
    merged_stuck = list(existing_stuck.values())

    new_profile = StudentProfile(
        student_id=learning_session.student_id,
        learning_session_id=learning_session.id,
        version=(current.version + 1),
        summary=current.summary,
        goals=dict(current.goals),
        resource_preferences=dict(current.resource_preferences),
        weak_modules=merged_weak,
        stuck_point_types=merged_stuck,
        knowledge_point_mastery=merged_kpm,
        error_mode_stats=dict(current.error_mode_stats),
        style_hint_stats=dict(current.style_hint_stats),
        code_ability=dict(current.code_ability),
        path_planning_hints=dict(update.path_planning_hints),
        evidence_refs=list(current.evidence_refs) + [f"diagnosis_submission:{diagnosis_submission.id}"],
        analysis_provider=current.analysis_provider,
    )
    db.add(new_profile)
    db.flush()
    learning_session.current_profile_id = new_profile.id
    return new_profile


def select_and_persist_diagnosis_questions(
        db: Session,
        session_id: UUID,
        diagnosis_service: "DiagnosisService",
) -> list[dict[str, object]]:
    """Select diagnosis questions and persist selectedQuestionIds to diagnosis_context.

    Only valid in DIAGNOSING state.
    Returns a list of question dicts suitable for JSON serialization (without correct_answer).
    """
    learning_session = db.get(LearningSession, session_id)
    if learning_session is None:
        raise LookupError("learning session not found")

    if learning_session.state != LearningSessionState.DIAGNOSING:
        raise LearningSessionConflictError("session is not in diagnosis stage")

    profile = db.get(StudentProfile, learning_session.current_profile_id) if learning_session.current_profile_id else None
    if profile is None:
        raise LookupError("current profile not found")

    # Determine module from profile weak_modules
    weak_modules = profile.weak_modules or []
    module = str(weak_modules[0].get("module", "tree_binary_tree")) if weak_modules else "tree_binary_tree"

    questions = diagnosis_service.select_questions(module=module, profile=profile, count=5)

    # Persist selected question IDs for stability
    selected_ids = [q.question_id for q in questions]
    diagnosis_context = dict(learning_session.diagnosis_context)
    diagnosis_context["selectedQuestionIds"] = selected_ids
    learning_session.diagnosis_context = diagnosis_context
    db.commit()

    # Return questions without correct_answer and explanation (frontend doesn't need them)
    return [
        {
            "questionId": q.question_id,
            "module": q.module,
            "knowledgePointId": q.knowledge_point_id,
            "questionType": q.question_type,
            "prompt": q.prompt,
            "options": [{"value": opt.value, "label": opt.label} for opt in q.options],
            "tags": list(q.tags),
            "difficulty": q.difficulty,
        }
        for q in questions
    ]


def submit_diagnosis(
        db: Session,
        session_id: UUID,
        payload: DiagnosisSubmissionInput,
        diagnosis_service: "DiagnosisService",
        path_planning: "PathPlanningService",
        resource_generation: "ResourceGenerationService",
) -> dict[str, object]:
    """Submit diagnosis answers and complete the diagnosis→path→pack chain.

    Single transaction: DiagnosticReport, StudentProfile(v2), LearningPath,
    LearningPathNode, and LearningPack are all committed together or rolled back.

    Raises LookupError for missing entities.
    Raises LearningSessionConflictError when session is not in DIAGNOSING state.
    """
    learning_session = db.get(LearningSession, session_id)
    if learning_session is None:
        raise LookupError("learning session not found")

    if learning_session.state != LearningSessionState.DIAGNOSING:
        raise LearningSessionConflictError("diagnosis already completed or session not in diagnosis stage")

    profile = db.get(StudentProfile, learning_session.current_profile_id) if learning_session.current_profile_id else None
    if profile is None:
        raise LookupError("current profile not found")

    # Get persisted question IDs, or fall back to the submitted ones
    diagnosis_context = dict(learning_session.diagnosis_context)
    persisted_ids = diagnosis_context.get("selectedQuestionIds", [])
    selected_ids = persisted_ids if persisted_ids else payload.selected_question_ids

    # Re-select the same questions from the bank for evaluation
    from app.services.diagnosis import _DIAGNOSIS_QUESTION_BANK
    weak_modules = profile.weak_modules or []
    module = str(weak_modules[0].get("module", "tree_binary_tree")) if weak_modules else "tree_binary_tree"
    bank = _DIAGNOSIS_QUESTION_BANK.get(module, [])
    bank_by_id = {q.question_id: q for q in bank}
    questions = [bank_by_id[qid] for qid in selected_ids if qid in bank_by_id]

    if not questions:
        raise LearningSessionConflictError("no matching diagnosis questions found; call GET /diagnosis-questions first")

    # Evaluate answers
    result = diagnosis_service.evaluate(questions=questions, answers=payload.answers, profile=profile)

    try:
        # 1. Create DiagnosticReport (no profile_id yet)
        report = DiagnosticReport(
            learning_session_id=learning_session.id,
            selected_question_ids=list(selected_ids),
            answers=dict(payload.answers),
            weak_module_signals=list(result.weak_module_signals),
            stuck_point_signals=list(result.stuck_point_signals),
            error_mode_tags=list(result.error_mode_tags),
            source_refs=[],
        )
        db.add(report)
        db.flush()

        # 2. Create StudentProfile(v2) from diagnosis update
        new_profile = _create_profile_from_diagnosis(db, learning_session, report, result.profile_update)

        # 3. Assign DiagnosticReport.profile_id → v2 (this report produced this profile version)
        report.profile_id = new_profile.id

        # 4. Plan learning path via PathPlanningService and persist
        plan_result = path_planning.plan(profile=new_profile, learning_session=learning_session)
        path, pack = create_learning_path_and_pack(
            db,
            learning_session=learning_session,
            profile=new_profile,
            plan_result=plan_result,
            resource_generation=resource_generation,
        )

        # 5. Set session pointers
        learning_session.current_learning_path_id = path.id
        learning_session.current_learning_pack_id = pack.id
        learning_session.state = LearningSessionState.AWAITING_FEEDBACK

        db.commit()

    except IntegrityError:
        db.rollback()
        raise LearningSessionConflictError("diagnosis already completed")
    except Exception:
        db.rollback()
        raise

    view = get_learning_session_view(db, session_id)
    if view is None:
        raise LookupError("session view could not be built after diagnosis")

    return {
        "diagnosisSubmissionId": str(report.id),
        "newProfileId": str(new_profile.id),
        "score": result.score,
        "session": view,
    }


def get_learning_session_view(db: Session, session_id: UUID) -> dict[str, Any] | None:
    """Build the public LearningSessionView projection."""
    learning_session = db.get(LearningSession, session_id)
    if learning_session is None:
        return None

    pack = None
    resources: list[ResourceItem] = []
    if learning_session.current_learning_pack_id is not None:
        pack = db.get(LearningPack, learning_session.current_learning_pack_id)
        resources = list(
            db.scalars(
                select(ResourceItem)
                .where(ResourceItem.learning_pack_id == learning_session.current_learning_pack_id)
                .order_by(ResourceItem.position)
            ).all()
        )

    profile = None
    if learning_session.current_profile_id is not None:
        profile = db.get(StudentProfile, learning_session.current_profile_id)

    next_action = compute_next_action(db, learning_session)
    path_nodes = _build_path_nodes_view(db, learning_session)
    capabilities = _build_capabilities(db, learning_session, path_nodes)
    next_action_target = _compute_next_action_target(next_action, path_nodes)
    profile_signals = _build_profile_signals(profile)
    path_weakness_anchors = _build_path_weakness_anchors(profile_signals, path_nodes)

    return {
        "sessionId": str(learning_session.id),
        "studentId": learning_session.student_id,
        "state": learning_session.state.value,
        "currentProfileId": (
            str(learning_session.current_profile_id)
            if learning_session.current_profile_id is not None
            else None
        ),
        "currentLearningPathId": (
            str(learning_session.current_learning_path_id)
            if learning_session.current_learning_path_id is not None
            else None
        ),
        "currentLearningPack": _pack_view(pack, resources) if pack is not None else None,
        "nextAction": next_action,
        "nextActionTargetNodeId": next_action_target,
        "capabilities": capabilities,
        "pathNodes": path_nodes,
        "profileSignals": profile_signals,
        "pathWeaknessAnchors": path_weakness_anchors,
        "profilingProvider": (
            profile.analysis_provider if profile is not None else None
        ),
    }


def _pack_view(pack: LearningPack, resources: list[ResourceItem]) -> dict[str, Any]:
    return {
        "learningPackId": str(pack.id),
        "learningPathNodeId": str(pack.learning_path_node_id),
        "status": pack.status.value,
        "generationSource": pack.generation_source,
        "fallbackReason": pack.fallback_reason,
        "resources": [_resource_view(resource) for resource in resources],
    }


def _resource_view(resource: ResourceItem) -> dict[str, Any]:
    content = resource.content or {}
    view: dict[str, Any] = {
        "resourceItemId": str(resource.id),
        "type": resource.type.value,
        "title": resource.title,
        "sourceRefs": resource.source_refs,
        "completionStatus": resource.completion_status,
    }
    if "summary" in content:
        view["summary"] = content["summary"]
    if "prompt" in content:
        view["prompt"] = content["prompt"]
    if "functionSignature" in content:
        view["functionSignature"] = content["functionSignature"]

    if resource.type == ResourceType.PERSONALIZED_NOTE:
        if "body" in content:
            view["body"] = content["body"]
        if "focusPoints" in content:
            view["focusPoints"] = content["focusPoints"]
    elif resource.type == ResourceType.KNOWLEDGE_CARD:
        if "concepts" in content:
            view["concepts"] = content["concepts"]
        if "commonPitfalls" in content:
            view["commonPitfalls"] = content["commonPitfalls"]
    elif resource.type == ResourceType.PRACTICE_QUIZ:
        if "questions" in content:
            view["questions"] = content["questions"]
    elif resource.type == ResourceType.MISTAKE_ANALYSIS:
        if "errorModes" in content:
            view["errorModes"] = content["errorModes"]
        if "suggestions" in content:
            view["suggestions"] = content["suggestions"]
    return view


def _build_path_nodes_view(
    db: Session,
    learning_session: LearningSession,
) -> list[dict[str, Any]]:
    """Build the pathNodes array for the session projection."""
    path_id = learning_session.current_learning_path_id
    if path_id is None:
        return []

    nodes = (
        db.scalars(
            select(LearningPathNode)
            .where(LearningPathNode.learning_path_id == path_id)
            .order_by(LearningPathNode.position)
        ).all()
    )

    return [
        {
            "id": str(n.id),
            "title": n.title,
            "module": n.module,
            "status": n.status,
            "accessible": n.status != "locked",
            "track": "mainline" if n.completion_mode == "mainline" else "review_backfill",
            "bestScore": n.best_score,
            "position": n.position,
            "rationale": n.rationale,
        }
        for n in nodes
    ]


def _build_profile_signals(profile: StudentProfile | None) -> dict[str, list[dict[str, str]]]:
    """Build current student-profile signals for the public session projection."""
    if profile is None:
        return {"weakModules": [], "stuckPointTypes": []}

    return {
        "weakModules": _profile_signal_options(
            profile.weak_modules,
            key="module",
            labels=MODULE_LABELS,
        ),
        "stuckPointTypes": _profile_signal_options(
            profile.stuck_point_types,
            key="type",
            labels=STUCK_POINT_LABELS,
        ),
    }


def _profile_signal_options(
    raw_items: list[Any],
    *,
    key: str,
    labels: dict[str, str],
) -> list[dict[str, str]]:
    """Normalize profile signal JSON into stable id/label pairs."""
    options: list[dict[str, str]] = []
    seen: set[str] = set()
    for item in raw_items or []:
        signal_id = str(item.get(key, "")) if isinstance(item, dict) else str(item)
        if not signal_id or signal_id in seen:
            continue
        seen.add(signal_id)
        options.append({
            "id": signal_id,
            "label": labels.get(signal_id, signal_id),
        })
    return options


def _build_path_weakness_anchors(
    profile_signals: dict[str, list[dict[str, str]]],
    path_nodes_view: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Project weak modules onto concrete path-node anchors."""
    anchors: list[dict[str, Any]] = []
    for weak_module in profile_signals["weakModules"]:
        module_id = weak_module["id"]
        related_nodes = [
            pn for pn in path_nodes_view
            if pn.get("module") == module_id
        ]
        if not related_nodes:
            continue

        active_node = next(
            (
                pn for pn in related_nodes
                if pn.get("status") != "completed" and bool(pn.get("accessible"))
            ),
            None,
        )
        if active_node is not None:
            anchors.append(_path_weakness_anchor(
                module_id=module_id,
                node=active_node,
                related_nodes=related_nodes,
                status="active",
                reason_code="first_accessible_unfinished_node",
            ))
            continue

        upcoming_node = next(
            (
                pn for pn in related_nodes
                if pn.get("status") != "completed" and not bool(pn.get("accessible"))
            ),
            None,
        )
        if upcoming_node is not None:
            anchors.append(_path_weakness_anchor(
                module_id=module_id,
                node=upcoming_node,
                related_nodes=related_nodes,
                status="upcoming",
                reason_code="first_upcoming_unfinished_node",
            ))
            continue

        completed_nodes = [
            pn for pn in related_nodes
            if pn.get("status") == "completed"
        ]
        if completed_nodes:
            anchors.append(_path_weakness_anchor(
                module_id=module_id,
                node=completed_nodes[-1],
                related_nodes=related_nodes,
                status="reinforced",
                reason_code="last_completed_related_node",
            ))

    return anchors


def _path_weakness_anchor(
    *,
    module_id: str,
    node: dict[str, Any],
    related_nodes: list[dict[str, Any]],
    status: str,
    reason_code: str,
) -> dict[str, Any]:
    return {
        "weakModuleId": module_id,
        "anchorPathNodeId": node["id"],
        "relatedPathNodeIds": [pn["id"] for pn in related_nodes],
        "anchorStatus": status,
        "reasonCode": reason_code,
        "reason": ANCHOR_REASON_TEXT[reason_code],
    }


def _build_capabilities(
    db: Session,
    learning_session: LearningSession,
    path_nodes_view: list[dict[str, Any]],
) -> dict[str, bool]:
    """Build the capabilities object for the session projection.

    node_feedback_available is true when there is an in_progress or
    completed node that has at least one valid practice attempt.
    """
    node_feedback_available = False
    for pn in path_nodes_view:
        if pn["status"] in ("in_progress", "completed"):
            node_id = UUID(pn["id"])
            has_attempt = db.scalar(
                select(CodeLabSubmission).where(
                    CodeLabSubmission.learning_session_id == learning_session.id,
                    CodeLabSubmission.status == CodeSubmissionStatus.COMPLETED,
                    CodeLabSubmission.passed.isnot(None),
                ).limit(1)
            )
            if has_attempt is not None or pn.get("bestScore") is not None:
                node_feedback_available = True
                break

    return {"node_feedback_available": node_feedback_available}


def _compute_next_action_target(
    next_action: str,
    path_nodes_view: list[dict[str, Any]],
) -> str | None:
    """Compute the nextActionTargetNodeId from the session projection.

    - open_learning_node / open_next_node: first available/in_progress/skipped mainline node
    - continue_node_practice: first in_progress mainline node
    - review_practice_feedback: first in_progress mainline node
    - All others: None
    """
    if not path_nodes_view:
        return None

    if next_action in ("open_learning_node", "open_next_node"):
        for pn in path_nodes_view:
            if pn["status"] in ("available", "in_progress", "skipped") and pn["track"] == "mainline":
                return pn["id"]
        return None

    if next_action in ("continue_node_practice", "review_practice_feedback"):
        for pn in path_nodes_view:
            if pn["status"] == "in_progress" and pn["track"] == "mainline":
                return pn["id"]
        return None

    return None


def _has_valid_practice_attempt(
    db: Session,
    learning_session: LearningSession,
    node: LearningPathNode,
) -> bool:
    """Check if there is at least one valid code_lab verdict for the node's pack."""
    pack = db.scalar(
        select(LearningPack).where(
            LearningPack.learning_session_id == learning_session.id,
            LearningPack.learning_path_node_id == node.id,
        ).order_by(LearningPack.version.desc()).limit(1)
    )
    if pack is None:
        return False

    code_lab_ids = list(
        db.scalars(
            select(ResourceItem.id).where(
                ResourceItem.learning_pack_id == pack.id,
                ResourceItem.type == ResourceType.CODE_LAB,
            )
        ).all()
    )
    if not code_lab_ids:
        return False

    verdict = db.scalar(
        select(CodeLabSubmission).where(
            CodeLabSubmission.resource_item_id.in_(code_lab_ids),
            CodeLabSubmission.status == CodeSubmissionStatus.COMPLETED,
            CodeLabSubmission.passed.isnot(None),
        ).limit(1)
    )
    return verdict is not None


def _has_available_mistake_analysis(
    db: Session,
    learning_session: LearningSession,
    node: LearningPathNode,
) -> bool:
    """Check if there is an uncompleted mistake_analysis resource for the node's pack."""
    pack = db.scalar(
        select(LearningPack).where(
            LearningPack.learning_session_id == learning_session.id,
            LearningPack.learning_path_node_id == node.id,
        ).order_by(LearningPack.version.desc()).limit(1)
    )
    if pack is None:
        return False

    uncompleted = db.scalar(
        select(ResourceItem).where(
            ResourceItem.learning_pack_id == pack.id,
            ResourceItem.type == ResourceType.MISTAKE_ANALYSIS,
            ResourceItem.completion_status != "completed",
        ).limit(1)
    )
    return uncompleted is not None


def open_path_node(
    db: Session,
    session_id: UUID,
    node_id: UUID,
    resource_generation: "ResourceGenerationService",
) -> dict[str, Any]:
    """Open a path node and return the node detail + refreshed session projection.

    On first open, atomically generates the learning pack if none exists
    (lazy generation), transitioning from pre-generation on node unlock.

    Behavior table:
    - available -> status=in_progress, completion_mode stays mainline
    - in_progress -> idempotent, no state change
    - completed -> review, no state change
    - skipped -> status=in_progress, completion_mode=review_backfill
    - locked -> raises LookupError (mapped to 409 PATH_NODE_LOCKED)

    Raises:
    - LookupError when session_id not found (404)
    - LookupError when node_id not found or not in session's path (404)
    - ValueError when node is locked (mapped to 409)
    - RuntimeError when pack generation fails or no profile set
    """
    learning_session = db.get(LearningSession, session_id)
    if learning_session is None:
        raise LookupError("learning session not found")

    path_id = learning_session.current_learning_path_id
    if path_id is None:
        raise LookupError("learning session has no learning path")

    node = db.get(LearningPathNode, node_id)
    if node is None:
        raise LookupError("path node not found")

    if node.learning_path_id != path_id:
        raise LookupError("path node does not belong to the current session's learning path")

    if node.status == "locked":
        raise ValueError("path node is locked")

    # ── Switch to this node's pack (for all non-locked nodes) ──────────
    existing_pack = (
        db.query(LearningPack)
        .filter(
            LearningPack.learning_session_id == session_id,
            LearningPack.learning_path_node_id == node_id,
            LearningPack.status == LearningPackStatus.READY,
        )
        .first()
    )

    pack_changed = False

    if existing_pack is not None:
        learning_session.current_learning_pack_id = existing_pack.id
        pack_changed = True
    elif node.status in ("available", "skipped"):
        # Lazy generate pack only for nodes being opened for the first time
        current_profile = (
            db.get(StudentProfile, learning_session.current_profile_id)
            if learning_session.current_profile_id is not None
            else None
        )

        if current_profile is None:
            raise RuntimeError(
                f"Cannot generate learning pack: no current profile on session {session_id}"
            )

        try:
            pack = create_learning_pack_for_node(
                db,
                learning_session=learning_session,
                profile=current_profile,
                node=node,
                resource_generation=resource_generation,
            )
            learning_session.current_learning_pack_id = pack.id
            pack_changed = True
        except Exception as e:
            db.rollback()
            raise RuntimeError(
                f"LEARNING_PACK_GENERATION_FAILED: {e}"
            ) from e

    # ── Apply state transition ────────────────────────────────────────
    changed = False
    if node.status == "available":
        node.status = "in_progress"
        changed = True
    elif node.status == "skipped":
        node.status = "in_progress"
        node.completion_mode = "review_backfill"
        changed = True

    if changed or pack_changed:
        db.commit()

    session_view = get_learning_session_view(db, session_id)
    if session_view is None:
        raise LookupError("session view could not be built after opening node")

    return {
        "node": {
            "id": str(node.id),
            "title": node.title,
            "module": node.module,
            "status": node.status,
            "accessible": True,
            "track": "mainline" if node.completion_mode == "mainline" else "review_backfill",
            "bestScore": node.best_score,
        },
        "session": session_view,
    }


def compute_next_action(db: Session, learning_session: LearningSession) -> str:
    """Derive the read-only nextAction for the learning session view.

    Priority (first match wins):
    1. Session is IDLE -> "submit_profiling"
    2. Session is DIAGNOSING -> "submit_diagnosis"
    3. All mainline nodes completed -> "path_completed"
    4. First uncompleted mainline node is "available"/"skipped" and a
       completed node precedes it -> "open_next_node"
    5. First uncompleted mainline node is "available"/"skipped" (no
       preceding completed) -> "open_learning_node"
    6. First uncompleted mainline node is "in_progress" and an
       uncompleted mistake_analysis exists -> "review_practice_feedback"
    7. First uncompleted mainline node is "in_progress" -> "continue_node_practice"
    """
    if learning_session.state == LearningSessionState.IDLE:
        return "submit_profiling"

    if learning_session.state == LearningSessionState.DIAGNOSING:
        return "submit_diagnosis"

    path_id = learning_session.current_learning_path_id
    if path_id is None:
        return "submit_profiling"

    nodes = (
        db.scalars(
            select(LearningPathNode)
            .where(LearningPathNode.learning_path_id == path_id)
            .order_by(LearningPathNode.position)
        ).all()
    )
    if not nodes:
        return "submit_profiling"

    # Focus on mainline nodes to determine progression
    mainline_nodes = [n for n in nodes if n.completion_mode == "mainline"]
    if not mainline_nodes:
        return "path_completed"

    # Find first uncompleted mainline node, tracking whether a completed
    # node precedes it (used for "open_next_node" distinction)
    first_uncompleted: LearningPathNode | None = None
    has_preceding_completed = False
    for n in mainline_nodes:
        if n.status in ("available", "in_progress", "skipped"):
            first_uncompleted = n
            break
        if n.status == "completed":
            has_preceding_completed = True

    if first_uncompleted is None:
        return "path_completed"

    if first_uncompleted.status in ("available", "skipped"):
        if has_preceding_completed:
            return "open_next_node"
        return "open_learning_node"

    if first_uncompleted.status == "in_progress":
        # Priority per plan: continue_node_practice (4) before
        # review_practice_feedback (5).  Only show review_practice_feedback
        # when the student has already made at least one practice attempt.
        has_practice = (
            first_uncompleted.best_score is not None
            or _has_valid_practice_attempt(db, learning_session, first_uncompleted)
        )
        if has_practice and _has_available_mistake_analysis(db, learning_session, first_uncompleted):
            return "review_practice_feedback"
        return "continue_node_practice"

    return "path_completed"


def complete_resource(db: Session, session_id: UUID, resource_item_id: UUID) -> str:
    """Mark a non-code_lab resource as completed. Idempotent.

    Raises LookupError if session or resource not found.
    Raises LearningSessionConflictError for conflict.
    """
    learning_session = db.get(LearningSession, session_id)
    if learning_session is None:
        raise LookupError("session not found")

    resource = db.get(ResourceItem, resource_item_id)
    if resource is None:
        raise LookupError("resource not found")

    if resource.learning_pack_id != learning_session.current_learning_pack_id:
        raise LearningSessionConflictError("resource is not in current learning pack")

    if resource.type in (ResourceType.CODE_LAB, ResourceType.CODE_CASE):
        raise LearningSessionConflictError(
            f"{resource.type.value} cannot be completed via this endpoint"
        )

    if resource.completion_status == "completed":
        return "already_completed"

    resource.completion_status = "completed"
    db.commit()
    return "completed"


def _create_profile_from_node_feedback(
        db: Session,
        learning_session: LearningSession,
        node_feedback: NodeFeedback,
        pending_signals_snapshot: dict[str, object] | None = None,
) -> StudentProfile:
    """Create a new profile version from node feedback evidence.

    Preserves error_mode_stats, style_hint_stats, and code_ability verbatim
    (already incremented by code_lab profile update). Updates path_planning_hints.
    Consumes pending_signals if provided, writing signal_decisions and AgentTraces.
    """
    from app.models.runtime import AgentTrace as _AgentTrace

    profile_id = learning_session.current_profile_id
    if profile_id is None:
        raise LookupError("current profile not found")
    current = db.get(StudentProfile, profile_id)
    if current is None:
        raise LookupError("current profile not found")

    hints = dict(current.path_planning_hints)
    needs_replan = (
            node_feedback.self_assessed_mastery in ("needs_more_practice", "not_understood")
            or bool(node_feedback.help_request and node_feedback.help_request != "none")
    )
    hints["needsReplan"] = needs_replan
    hints["selfAssessedMastery"] = node_feedback.self_assessed_mastery
    hints["helpRequest"] = node_feedback.help_request

    resource_completion = node_feedback.resource_completion or {}
    if resource_completion.get("skippedRecommendedMistakeAnalysis"):
        hints["skippedRecommendedMistakeAnalysis"] = True
        uncompleted_id = resource_completion.get("uncompletedMistakeAnalysisResourceId")
        if uncompleted_id:
            hints["uncompletedMistakeAnalysisResourceId"] = uncompleted_id

    # Extract profile fields into mutable variables for signal application
    weak_modules = list(current.weak_modules)
    stuck_point_types = list(current.stuck_point_types)
    resource_preferences = dict(current.resource_preferences)

    # Consume pending signals
    signal_decisions: list[dict[str, object]] = list(current.signal_decisions or [])
    if pending_signals_snapshot:
        # Collect current weak modules from the profile for matching
        current_weak_module_names = {m.get("module") for m in weak_modules if isinstance(m, dict)}
        current_stuck_types = {s.get("type") for s in stuck_point_types if isinstance(s, dict)}

        for signal_id, signal_data in pending_signals_snapshot.items():
            signal_type = signal_data.get("signalType", "")
            target = signal_data.get("target", "")

            # Decide: adopt if signal matches existing weak_modules/stuck_points, otherwise ignore
            decision = "adopted"
            reason_code = None

            if signal_type == "suspected_weak_module":
                if target in current_weak_module_names:
                    decision = "adopted"
                else:
                    decision = "ignored"
                    reason_code = "not_validated_by_node_feedback"
            elif signal_type == "suspected_stuck_point":
                if target in current_stuck_types:
                    decision = "adopted"
                else:
                    decision = "ignored"
                    reason_code = "not_validated_by_node_feedback"
            elif signal_type == "resource_preference":
                # Resource preferences are always adopted (accumulated counters)
                decision = "adopted"

            decision_entry = {
                "signalId": signal_id,
                "signalType": signal_type,
                "target": target,
                "confidence": signal_data.get("confidence", 0.5),
                "consumedAt": datetime.now(timezone.utc).isoformat(),
                "decision": decision,
            }
            if reason_code:
                decision_entry["reasonCode"] = reason_code
            signal_decisions.append(decision_entry)

            # Apply adopted signals to profile fields
            if decision == "adopted":
                if signal_type == "suspected_weak_module":
                    existing = {m.get("module") for m in weak_modules if isinstance(m, dict)}
                    if target not in existing:
                        weak_modules.append({"module": target, "source": "backflow_signal", "confidence": 0.7})
                elif signal_type == "suspected_stuck_point":
                    existing = {s.get("type") for s in stuck_point_types if isinstance(s, dict)}
                    if target not in existing:
                        stuck_point_types.append({"type": target, "source": "backflow_signal", "confidence": 0.7})
                elif signal_type == "resource_preference":
                    resource_preferences[target] = resource_preferences.get(target, 0) + 1

            # Write AgentTrace for profile update
            trace = _AgentTrace(
                learning_session_id=learning_session.id,
                agent="profile_analysis",
                action="consume_signal",
                evidence_summary=f"Consumed {signal_type} signal: {target}",
                output_summary=f"Signal {signal_id} -> profile v{current.version + 1}, decision={decision}",
                adopted=(decision == "adopted"),
            )
            db.add(trace)

        # Clear pending_signals
        learning_session.pending_signals = {}

    new_profile = StudentProfile(
        student_id=learning_session.student_id,
        learning_session_id=learning_session.id,
        version=(current.version + 1),
        summary=current.summary,
        goals=dict(current.goals),
        resource_preferences=resource_preferences,
        weak_modules=weak_modules,
        stuck_point_types=stuck_point_types,
        knowledge_point_mastery=list(current.knowledge_point_mastery),
        error_mode_stats=dict(current.error_mode_stats),
        style_hint_stats=dict(current.style_hint_stats),
        code_ability=dict(current.code_ability),
        path_planning_hints=hints,
        evidence_refs=list(current.evidence_refs) + [f"node_feedback:{node_feedback.id}"],
        analysis_provider=current.analysis_provider,
        signal_decisions=signal_decisions,
    )
    db.add(new_profile)
    db.flush()
    learning_session.current_profile_id = new_profile.id
    return new_profile


def _has_valid_code_lab_verdict(db: Session, pack_id: UUID) -> bool:
    """Return True if the current pack has at least one valid code_lab verdict."""
    code_lab_ids = list(
        db.scalars(
            select(ResourceItem.id).where(
                ResourceItem.learning_pack_id == pack_id,
                ResourceItem.type == ResourceType.CODE_LAB,
            )
        ).all()
    )
    if not code_lab_ids:
        return False
    verdict = db.scalar(
        select(CodeLabSubmission).where(
            CodeLabSubmission.resource_item_id.in_(code_lab_ids),
            CodeLabSubmission.status == CodeSubmissionStatus.COMPLETED,
            CodeLabSubmission.passed.isnot(None),
        )
    )
    return verdict is not None


def submit_node_feedback(
        db: Session,
        session_id: UUID,
        payload: NodeFeedbackInput,
) -> dict[str, object]:
    """Submit node feedback + resource feedback in a single transaction.

    Raises LookupError for missing entities.
    Raises LearningSessionConflictError for validation failures.
    """
    learning_session = db.get(LearningSession, session_id)
    if learning_session is None:
        raise LookupError("session not found")

    pack_id = learning_session.current_learning_pack_id
    if pack_id is None:
        raise LearningSessionConflictError("no current learning pack")

    pack = db.get(LearningPack, pack_id)
    if pack is None:
        raise LookupError("current learning pack not found")

    if payload.learning_path_node_id != pack.learning_path_node_id:
        raise LearningSessionConflictError("node id does not match current learning pack")

    if not _has_valid_code_lab_verdict(db, pack_id):
        raise LearningSessionConflictError("code-lab gate not satisfied; submit code first")

    # If an uncompleted mistake_analysis exists, record skipped signal
    # but do not reject the submission; nextAction is a recommendation, not a hard gate.
    uncompleted_analysis = db.scalar(
        select(ResourceItem).where(
            ResourceItem.learning_pack_id == pack_id,
            ResourceItem.type == ResourceType.MISTAKE_ANALYSIS,
            ResourceItem.completion_status != "completed",
        )
    )
    skipped_analysis: dict[str, object] = {}
    if uncompleted_analysis is not None:
        skipped_analysis = {
            "skippedRecommendedMistakeAnalysis": True,
            "uncompletedMistakeAnalysisResourceId": str(uncompleted_analysis.id),
        }

    # Validate all resource_feedback items belong to the current pack
    if payload.resource_feedback:
        feedback_ids = {item.resource_item_id for item in payload.resource_feedback}
        matching_ids = set(
            db.scalars(
                select(ResourceItem.id).where(
                    ResourceItem.id.in_(feedback_ids),
                    ResourceItem.learning_pack_id == pack_id,
                )
            ).all()
        )
        if matching_ids != feedback_ids:
            raise LearningSessionConflictError(
                "resource_feedback contains resources not in current learning pack"
            )

    node = db.get(LearningPathNode, pack.learning_path_node_id)
    if node is None:
        raise LookupError("current learning path node not found")

    feedback_resource_completion = dict(payload.resource_completion) if payload.resource_completion else {}
    feedback_resource_completion.update(skipped_analysis)

    node_feedback = NodeFeedback(
        learning_session_id=learning_session.id,
        learning_path_node_id=payload.learning_path_node_id,
        self_assessed_mastery=payload.self_assessed_mastery,
        help_request=payload.help_request,
        resource_completion=feedback_resource_completion,
        time_spent_seconds=payload.time_spent_seconds,
    )
    db.add(node_feedback)
    db.flush()

    for item in payload.resource_feedback:
        db.add(
            ResourceFeedback(
                learning_session_id=learning_session.id,
                resource_item_id=item.resource_item_id,
                usefulness=item.usefulness,
                perceived_difficulty=item.perceived_difficulty,
                quality_issues=list(item.quality_issues),
                comment=item.comment,
            )
        )

    # Snapshot pending signals before creating profile
    pending_snapshot = dict(learning_session.pending_signals or {})

    new_profile = _create_profile_from_node_feedback(
        db, learning_session, node_feedback,
        pending_signals_snapshot=pending_snapshot if pending_snapshot else None,
    )

    node.status = "completed"
    pack.status = LearningPackStatus.COMPLETED
    db.commit()

    response: dict[str, object] = {
        "status": "created",
        "nodeFeedbackId": str(node_feedback.id),
        "newProfileId": str(new_profile.id),
        "nextAction": compute_next_action(db, learning_session),
    }
    if pending_snapshot:
        response["consumedSignalCount"] = len(pending_snapshot)
    return response
