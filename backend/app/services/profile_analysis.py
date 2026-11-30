"""Profile analysis service boundary for v0.1 real profiling.

Defines the Protocol that separates profiling evidence from profile creation,
and a deterministic rule-based implementation for the v0.1 starter phase.
"""

from dataclasses import dataclass
from typing import Literal, Mapping, Protocol
from uuid import UUID

AnalysisProvider = Literal["rule_based", "llm", "llm_fallback_rule_based"]

from app.models.runtime import StudentProfile, default_error_mode_stats, default_style_hint_stats


@dataclass(frozen=True)
class ProfilingEvidence:
    goal: Mapping[str, object]
    self_assessment: Mapping[str, object]
    preferences: Mapping[str, object]
    constraints: Mapping[str, object]
    notes: str


@dataclass(frozen=True)
class StudentProfileDraft:
    summary: str
    goals: dict[str, object]
    resource_preferences: dict[str, object]
    weak_modules: list[dict[str, object]]
    stuck_point_types: list[dict[str, object]]
    knowledge_point_mastery: list[dict[str, object]]
    error_mode_stats: dict[str, int]
    style_hint_stats: dict[str, int]
    code_ability: dict[str, object]
    path_planning_hints: dict[str, object]
    evidence_refs: list[str]


@dataclass(frozen=True)
class ProfileAnalysisResult:
    """The outcome of a profile analysis call.

    draft is the computed profile contents.
    analysis_provider records the actual execution path.
    """

    draft: StudentProfileDraft
    analysis_provider: AnalysisProvider


class ProfileAnalysisService(Protocol):
    provider_name: str

    def create_initial_profile(
        self,
        *,
        student_id: str,
        learning_session_id: UUID,
        evidence: ProfilingEvidence,
        evidence_ref: str,
    ) -> ProfileAnalysisResult:
        ...


class RuleBasedProfileAnalysisService:
    """Deterministic rule-based profile creation from structured profiling evidence.

    All confidence values are conservative because the evidence source is
    student self-assessment, not measured performance.
    """

    provider_name = "rule_based"

    def create_initial_profile(
        self,
        *,
        student_id: str,
        learning_session_id: UUID,
        evidence: ProfilingEvidence,
        evidence_ref: str,
    ) -> ProfileAnalysisResult:
        goal = dict(evidence.goal)
        preferences = dict(evidence.preferences)
        self_assessment = dict(evidence.self_assessment)
        weak_modules_raw = self_assessment.get("weakModules", [])
        stuck_types_raw = self_assessment.get("stuckPointTypes", [])

        # Build summary
        weak_mod_names = ", ".join(str(m) for m in weak_modules_raw) if weak_modules_raw else "未指定"
        summary = f"学生自述薄弱模块：{weak_mod_names}。"

        # Resource preferences
        pref_types = preferences.get("preferredResourceTypes", [])
        resource_prefs: dict[str, object] = {
            "preferredTypes": list(pref_types) if isinstance(pref_types, (list, tuple)) else [],
        }

        # Weak modules from self-assessment with conservative confidence
        weak_modules: list[dict[str, object]] = []
        if isinstance(weak_modules_raw, (list, tuple)):
            for mod in weak_modules_raw:
                weak_modules.append({
                    "module": str(mod),
                    "confidence": 0.55,
                    "source": "self_assessment",
                })

        # Stuck point types
        stuck_point_types: list[dict[str, object]] = []
        if isinstance(stuck_types_raw, (list, tuple)):
            for spt in stuck_types_raw:
                stuck_point_types.append({
                    "type": str(spt),
                    "confidence": 0.5,
                    "source": "self_assessment",
                })

        # Seed knowledge point mastery for tree_binary_tree
        knowledge_point_mastery: list[dict[str, object]] = []
        has_tree = any(str(m) == "tree_binary_tree" for m in (weak_modules_raw if isinstance(weak_modules_raw, (list, tuple)) else []))
        has_code = any(str(s) in ("code_implementation",) for s in (stuck_types_raw if isinstance(stuck_types_raw, (list, tuple)) else []))
        if has_tree or has_code:
            knowledge_point_mastery.append({
                "knowledgePointId": "KB/tree_binary_tree/preorder_recursive",
                "mastery": 0.45,
                "confidence": 0.55,
                "evidenceCount": 0,
                "source": "profiling_self_assessment",
            })

        # Default zero stats
        error_mode_stats = default_error_mode_stats()
        style_hint_stats = default_style_hint_stats()

        # Code ability not yet measured
        code_ability: dict[str, object] = {
            "status": "not_measured",
            "evidenceCount": 0,
        }

        # Path planning hints
        path_planning_hints: dict[str, object] = {}

        # Evidence refs
        evidence_refs = [evidence_ref]

        return ProfileAnalysisResult(
            draft=StudentProfileDraft(
                summary=summary,
                goals=goal,
                resource_preferences=resource_prefs,
                weak_modules=weak_modules,
                stuck_point_types=stuck_point_types,
                knowledge_point_mastery=knowledge_point_mastery,
                error_mode_stats=error_mode_stats,
                style_hint_stats=style_hint_stats,
                code_ability=code_ability,
                path_planning_hints=path_planning_hints,
                evidence_refs=evidence_refs,
            ),
            analysis_provider="rule_based",
        )


def _student_profile_from_draft(
    draft: StudentProfileDraft,
    *,
    student_id: str,
    learning_session_id: UUID,
    analysis_provider: AnalysisProvider,
) -> StudentProfile:
    """Build a StudentProfile ORM instance from a draft. Does NOT add to session."""
    return StudentProfile(
        student_id=student_id,
        learning_session_id=learning_session_id,
        version=1,
        summary=draft.summary,
        goals=draft.goals,
        resource_preferences=draft.resource_preferences,
        weak_modules=list(draft.weak_modules),
        stuck_point_types=list(draft.stuck_point_types),
        knowledge_point_mastery=list(draft.knowledge_point_mastery),
        error_mode_stats=dict(draft.error_mode_stats),
        style_hint_stats=dict(draft.style_hint_stats),
        code_ability=dict(draft.code_ability),
        path_planning_hints=dict(draft.path_planning_hints),
        evidence_refs=list(draft.evidence_refs),
        analysis_provider=analysis_provider,
    )
