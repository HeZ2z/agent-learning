"""Unit tests for profile analysis service boundary."""

import uuid

from app.models.runtime import default_error_mode_stats, default_style_hint_stats
from app.services.profile_analysis import (
    ProfileAnalysisResult,
    ProfileAnalysisService,
    ProfilingEvidence,
    RuleBasedProfileAnalysisService,
    StudentProfileDraft,
    _student_profile_from_draft,
)


def _tree_binary_evidence() -> ProfilingEvidence:
    return ProfilingEvidence(
        goal={"exam": "408", "targetStage": "data_structure_review"},
        self_assessment={
            "weakModules": ["tree_binary_tree"],
            "comfortableModules": [],
            "stuckPointTypes": ["code_implementation"],
        },
        preferences={
            "preferredResourceTypes": ["knowledge_card", "code_lab"],
            "pace": "normal",
            "explanationStyle": "step_by_step",
        },
        constraints={"dailyMinutes": 45},
        notes="",
    )


class TestRuleBasedProfileAnalysisService:
    def test_returns_rule_based_analysis_provider(self) -> None:
        service = RuleBasedProfileAnalysisService()
        result = service.create_initial_profile(
            student_id="s1",
            learning_session_id=uuid.UUID(
                "00000000-0000-0000-0000-000000000001"
            ),
            evidence=_tree_binary_evidence(),
            evidence_ref="profiling_submission:fake-id",
        )
        assert isinstance(result, ProfileAnalysisResult)
        assert result.analysis_provider == "rule_based"

    def test_provider_name_is_rule_based(self) -> None:
        service = RuleBasedProfileAnalysisService()
        assert service.provider_name == "rule_based"

    def test_draft_has_required_fields(self) -> None:
        service = RuleBasedProfileAnalysisService()
        result = service.create_initial_profile(
            student_id="s1",
            learning_session_id=uuid.UUID(
                "00000000-0000-0000-0000-000000000001"
            ),
            evidence=_tree_binary_evidence(),
            evidence_ref="profiling_submission:fake-id",
        )
        draft = result.draft
        assert isinstance(draft, StudentProfileDraft)
        assert isinstance(draft.summary, str)
        assert len(draft.summary) > 0
        assert isinstance(draft.goals, dict)
        assert isinstance(draft.resource_preferences, dict)
        assert isinstance(draft.weak_modules, list)
        assert isinstance(draft.stuck_point_types, list)
        assert isinstance(draft.knowledge_point_mastery, list)
        assert isinstance(draft.error_mode_stats, dict)
        assert isinstance(draft.style_hint_stats, dict)
        assert isinstance(draft.code_ability, dict)
        assert isinstance(draft.path_planning_hints, dict)
        assert isinstance(draft.evidence_refs, list)

    def test_draft_has_zero_error_style_stats(self) -> None:
        service = RuleBasedProfileAnalysisService()
        result = service.create_initial_profile(
            student_id="s1",
            learning_session_id=uuid.UUID(
                "00000000-0000-0000-0000-000000000001"
            ),
            evidence=_tree_binary_evidence(),
            evidence_ref="profiling_submission:fake-id",
        )
        draft = result.draft
        assert draft.error_mode_stats == default_error_mode_stats()
        assert draft.style_hint_stats == default_style_hint_stats()

    def test_draft_code_ability_not_measured(self) -> None:
        service = RuleBasedProfileAnalysisService()
        result = service.create_initial_profile(
            student_id="s1",
            learning_session_id=uuid.UUID(
                "00000000-0000-0000-0000-000000000001"
            ),
            evidence=_tree_binary_evidence(),
            evidence_ref="profiling_submission:fake-id",
        )
        assert result.draft.code_ability["status"] == "not_measured"
        assert result.draft.code_ability["evidenceCount"] == 0

    def test_draft_seeds_preorder_mastery_for_tree_module(self) -> None:
        service = RuleBasedProfileAnalysisService()
        result = service.create_initial_profile(
            student_id="s1",
            learning_session_id=uuid.UUID(
                "00000000-0000-0000-0000-000000000001"
            ),
            evidence=_tree_binary_evidence(),
            evidence_ref="profiling_submission:fake-id",
        )
        kp = result.draft.knowledge_point_mastery
        assert any(
            item["knowledgePointId"] == "KB/tree_binary_tree/preorder_recursive" for item in kp
        )

    def test_draft_preserves_preferences(self) -> None:
        service = RuleBasedProfileAnalysisService()
        result = service.create_initial_profile(
            student_id="s1",
            learning_session_id=uuid.UUID(
                "00000000-0000-0000-0000-000000000001"
            ),
            evidence=_tree_binary_evidence(),
            evidence_ref="profiling_submission:fake-id",
        )
        prefs = result.draft.resource_preferences
        assert "preferredTypes" in prefs
        assert "knowledge_card" in prefs["preferredTypes"]
        assert "code_lab" in prefs["preferredTypes"]


class TestStudentProfileFromDraft:
    def test_passes_analysis_provider_to_orm_object(self) -> None:
        import uuid as _uuid

        sid = uuid.UUID("00000000-0000-0000-0000-000000000001")
        draft = RuleBasedProfileAnalysisService().create_initial_profile(
            student_id="s1",
            learning_session_id=sid,
            evidence=_tree_binary_evidence(),
            evidence_ref="profiling_submission:fake-id",
        ).draft

        profile = _student_profile_from_draft(
            draft,
            student_id="s1",
            learning_session_id=sid,
            analysis_provider="llm",
        )
        assert profile.analysis_provider == "llm"

    def test_passes_rule_based_provider(self) -> None:
        import uuid as _uuid

        sid = uuid.UUID("00000000-0000-0000-0000-000000000001")
        draft = RuleBasedProfileAnalysisService().create_initial_profile(
            student_id="s1",
            learning_session_id=sid,
            evidence=_tree_binary_evidence(),
            evidence_ref="profiling_submission:fake-id",
        ).draft

        profile = _student_profile_from_draft(
            draft,
            student_id="s1",
            learning_session_id=sid,
            analysis_provider="rule_based",
        )
        assert profile.analysis_provider == "rule_based"


class TestProfileAnalysisServiceProtocol:
    """Verify that RuleBasedProfileAnalysisService satisfies the Protocol."""

    def test_satisfies_protocol(self) -> None:
        service: ProfileAnalysisService = RuleBasedProfileAnalysisService()
        assert service.provider_name == "rule_based"
        result = service.create_initial_profile(
            student_id="s1",
            learning_session_id=uuid.UUID(
                "00000000-0000-0000-0000-000000000001"
            ),
            evidence=_tree_binary_evidence(),
            evidence_ref="profiling_submission:fake-id",
        )
        assert isinstance(result, ProfileAnalysisResult)


class TestLLMProfileAnalysisService:
    def test_raises_when_no_client_configured(self) -> None:
        import pytest as _pytest

        from app.services.llm_profile_analysis import (
            LLMProfileAnalysisError,
            LLMProfileAnalysisService,
        )

        service = LLMProfileAnalysisService(
            fallback_service=RuleBasedProfileAnalysisService(),
            strict=False,
        )
        with _pytest.raises(LLMProfileAnalysisError):
            service.create_initial_profile(
                student_id="s1",
                learning_session_id=uuid.UUID(
                    "00000000-0000-0000-0000-000000000001"
                ),
                evidence=_tree_binary_evidence(),
                evidence_ref="profiling_submission:fake-id",
            )

    def test_strict_mode_raises_when_no_client(self) -> None:
        import pytest as _pytest

        from app.services.llm_profile_analysis import (
            LLMProfileAnalysisError,
            LLMProfileAnalysisService,
        )

        service = LLMProfileAnalysisService(
            fallback_service=RuleBasedProfileAnalysisService(),
            strict=True,
        )
        with _pytest.raises(LLMProfileAnalysisError):
            service.create_initial_profile(
                student_id="s1",
                learning_session_id=uuid.UUID(
                    "00000000-0000-0000-0000-000000000001"
                ),
                evidence=_tree_binary_evidence(),
                evidence_ref="profiling_submission:fake-id",
            )

    def test_returns_llm_when_client_succeeds(self) -> None:
        from app.services.llm_profile_analysis import LLMProfileAnalysisService

        draft = RuleBasedProfileAnalysisService().create_initial_profile(
            student_id="s1",
            learning_session_id=uuid.UUID(
                "00000000-0000-0000-0000-000000000001"
            ),
            evidence=_tree_binary_evidence(),
            evidence_ref="profiling_submission:fake-id",
        ).draft

        class _FakeClient:
            def complete_json(self, prompt: str) -> dict[str, object]:
                return {
                    "summary": draft.summary,
                    "goals": draft.goals,
                    "resource_preferences": draft.resource_preferences,
                    "weak_modules": list(draft.weak_modules),
                    "stuck_point_types": list(draft.stuck_point_types),
                    "knowledge_point_mastery": list(draft.knowledge_point_mastery),
                    "error_mode_stats": draft.error_mode_stats,
                    "style_hint_stats": draft.style_hint_stats,
                    "code_ability": draft.code_ability,
                    "path_planning_hints": draft.path_planning_hints,
                    "evidence_refs": list(draft.evidence_refs),
                }

        service = LLMProfileAnalysisService(
            fallback_service=RuleBasedProfileAnalysisService(),
            strict=False,
            llm_client=_FakeClient(),
        )
        result = service.create_initial_profile(
            student_id="s1",
            learning_session_id=uuid.UUID(
                "00000000-0000-0000-0000-000000000001"
            ),
            evidence=_tree_binary_evidence(),
            evidence_ref="profiling_submission:fake-id",
        )
        assert result.analysis_provider == "llm"

    def test_client_error_falls_back_in_non_strict_mode(self) -> None:
        from app.services.llm_profile_analysis import LLMProfileAnalysisService

        class _FailingClient:
            def complete_json(self, prompt: str) -> dict[str, object]:
                raise RuntimeError("LLM unavailable")

        service = LLMProfileAnalysisService(
            fallback_service=RuleBasedProfileAnalysisService(),
            strict=False,
            llm_client=_FailingClient(),
        )
        result = service.create_initial_profile(
            student_id="s1",
            learning_session_id=uuid.UUID(
                "00000000-0000-0000-0000-000000000001"
            ),
            evidence=_tree_binary_evidence(),
            evidence_ref="profiling_submission:fake-id",
        )
        assert result.analysis_provider == "llm_fallback_rule_based"

    def test_client_error_raises_in_strict_mode(self) -> None:
        import pytest as _pytest

        from app.services.llm_profile_analysis import (
            LLMProfileAnalysisError,
            LLMProfileAnalysisService,
        )

        class _FailingClient:
            def complete_json(self, prompt: str) -> dict[str, object]:
                raise RuntimeError("LLM unavailable")

        service = LLMProfileAnalysisService(
            fallback_service=RuleBasedProfileAnalysisService(),
            strict=True,
            llm_client=_FailingClient(),
        )
        with _pytest.raises(LLMProfileAnalysisError):
            service.create_initial_profile(
                student_id="s1",
                learning_session_id=uuid.UUID(
                    "00000000-0000-0000-0000-000000000001"
                ),
                evidence=_tree_binary_evidence(),
                evidence_ref="profiling_submission:fake-id",
            )

    def test_llm_output_with_fake_evidence_is_rejected(self) -> None:
        from app.services.llm_profile_analysis import LLMProfileAnalysisService

        class _FakeClient:
            def complete_json(self, prompt: str) -> dict[str, object]:
                return {
                    "summary": "test",
                    "goals": {},
                    "resource_preferences": {},
                    "weak_modules": [],
                    "stuck_point_types": [],
                    "knowledge_point_mastery": [],
                    "error_mode_stats": {"NULL_SAFETY": 1},
                    "style_hint_stats": {},
                    "code_ability": {"status": "not_measured", "evidenceCount": 0},
                    "path_planning_hints": {},
                    "evidence_refs": [],
                }

        service = LLMProfileAnalysisService(
            fallback_service=RuleBasedProfileAnalysisService(),
            strict=False,
            llm_client=_FakeClient(),
        )
        result = service.create_initial_profile(
            student_id="s1",
            learning_session_id=uuid.UUID(
                "00000000-0000-0000-0000-000000000001"
            ),
            evidence=_tree_binary_evidence(),
            evidence_ref="profiling_submission:fake-id",
        )
        assert result.analysis_provider == "llm_fallback_rule_based"

    def test_provider_name_is_llm(self) -> None:
        from app.services.llm_profile_analysis import LLMProfileAnalysisService

        service = LLMProfileAnalysisService(
            fallback_service=RuleBasedProfileAnalysisService(),
            strict=False,
        )
        assert service.provider_name == "llm"


class TestBuildUserPrompt:
    def test_produces_valid_json_with_evidence(self) -> None:
        import json

        from app.services.llm_profile_analysis import _build_user_prompt

        prompt = _build_user_prompt(_tree_binary_evidence())
        assert "tree_binary_tree" in prompt
        assert "code_implementation" in prompt
        # Verify it contains valid JSON after the prefix line
        assert "{" in prompt
        # The prompt should be parseable after the description line
        json_str = prompt.split("\n\n", 1)[1]
        parsed = json.loads(json_str)
        assert parsed["self_assessment"]["weakModules"] == ["tree_binary_tree"]

    def test_includes_notes(self) -> None:
        from app.services.llm_profile_analysis import _build_user_prompt

        evidence = ProfilingEvidence(
            goal={"exam": "408", "targetStage": "data_structure_review"},
            self_assessment={
                "weakModules": ["tree_binary_tree"],
                "comfortableModules": [],
                "stuckPointTypes": [],
            },
            preferences={"preferredResourceTypes": [], "pace": "normal", "explanationStyle": "step_by_step"},
            constraints={"dailyMinutes": 60},
            notes="我递归理解比较薄弱",
        )
        prompt = _build_user_prompt(evidence)
        assert "递归理解比较薄弱" in prompt


class TestOpenAILLMClient:
    def test_requires_api_key(self, monkeypatch) -> None:  # type: ignore[no-untyped-def]
        import pytest as _pytest

        from app.services.llm_profile_analysis import OpenAILLMClient

        # Remove any ambient API key from env so the guard fires
        monkeypatch.delenv("LLM_API_KEY", raising=False)
        monkeypatch.delenv("OPENAI_API_KEY", raising=False)
        monkeypatch.setattr(
            "app.services.llm_profile_analysis.settings.llm_api_key", "",
        )
        with _pytest.raises(ValueError, match="LLM_API_KEY"):
            OpenAILLMClient(api_key="", model="gpt-4o-mini")

    def test_accepts_explicit_key(self) -> None:
        from app.services.llm_profile_analysis import OpenAILLMClient

        # Constructor should not raise when given a key string
        client = OpenAILLMClient(api_key="sk-test", model="gpt-4o-mini")
        assert client._model == "gpt-4o-mini"  # type: ignore[reportPrivateUsage]

    def test_complete_text_raises_on_empty_content(self) -> None:
        import pytest
        from app.services.llm_profile_analysis import OpenAILLMClient

        client = OpenAILLMClient(api_key="sk-test", model="gpt-4o-mini")

        class _Message:
            content = "   "

        class _Choice:
            message = _Message()

        class _Response:
            choices = [_Choice()]

        class _ChatCompletions:
            @staticmethod
            def create(**kwargs):  # type: ignore[no-untyped-def]
                return _Response()

        class _Chat:
            completions = _ChatCompletions()

        class _StubClient:
            chat = _Chat()

        client._client = _StubClient()  # type: ignore[attr-defined,reportPrivateUsage]

        with pytest.raises(ValueError, match="empty content"):
            client.complete_text("test prompt")


class TestSystemPrompt:
    def test_contains_required_json_field_descriptions(self) -> None:
        from app.services.llm_profile_analysis import _PROFILING_SYSTEM_PROMPT

        required = [
            "summary",
            "goals",
            "resource_preferences",
            "weak_modules",
            "stuck_point_types",
            "knowledge_point_mastery",
            "error_mode_stats",
            "style_hint_stats",
            "code_ability",
            "path_planning_hints",
            "evidence_refs",
        ]
        for field in required:
            assert field in _PROFILING_SYSTEM_PROMPT, (
                f"System prompt missing field: {field}"
            )

    def test_forbids_fake_evidence(self) -> None:
        from app.services.llm_profile_analysis import _PROFILING_SYSTEM_PROMPT

        assert "not_measured" in _PROFILING_SYSTEM_PROMPT
        assert "全为零" in _PROFILING_SYSTEM_PROMPT


class TestParseJson:
    def test_plain_json(self) -> None:
        from app.services.llm_profile_analysis import _parse_json

        assert _parse_json('{"a": 1}') == {"a": 1}

    def test_json_with_whitespace(self) -> None:
        from app.services.llm_profile_analysis import _parse_json

        assert _parse_json('\n  {"a": 1}\n') == {"a": 1}

    def test_json_in_markdown_fence(self) -> None:
        from app.services.llm_profile_analysis import _parse_json

        content = '```json\n{"a": 1}\n```'
        assert _parse_json(content) == {"a": 1}

    def test_json_in_plain_fence(self) -> None:
        from app.services.llm_profile_analysis import _parse_json

        content = '```\n{"a": 1}\n```'
        assert _parse_json(content) == {"a": 1}

    def test_empty_string_raises(self) -> None:
        import pytest as _pytest

        from app.services.llm_profile_analysis import _parse_json

        with _pytest.raises(ValueError, match="empty"):
            _parse_json("")

    def test_blank_string_raises(self) -> None:
        import pytest as _pytest

        from app.services.llm_profile_analysis import _parse_json

        with _pytest.raises(ValueError, match="empty"):
            _parse_json("   \n  ")

    def test_invalid_json_raises(self) -> None:
        import pytest as _pytest

        from app.services.llm_profile_analysis import _parse_json

        with _pytest.raises(ValueError, match="not valid JSON"):
            _parse_json("not json")


class TestExtractContent:
    def test_standard_chat_completion(self) -> None:
        from app.services.llm_profile_analysis import _extract_content

        class _Choice:
            class _Msg:
                content = '{"key": "val"}'
            message = _Msg()

        class _Response:
            choices = [_Choice()]

        assert _extract_content(_Response()) == '{"key": "val"}'

    def test_dict_with_choices(self) -> None:
        from app.services.llm_profile_analysis import _extract_content

        response = {
            "choices": [
                {"message": {"content": '{"key": "val"}'}}
            ]
        }
        assert _extract_content(response) == '{"key": "val"}'

    def test_plain_string(self) -> None:
        from app.services.llm_profile_analysis import _extract_content

        assert _extract_content('{"key": "val"}') == '{"key": "val"}'

    def test_empty_choices(self) -> None:
        from app.services.llm_profile_analysis import _extract_content

        class _Response:
            choices = []

        assert _extract_content(_Response()) is None

    def test_none_content(self) -> None:
        from app.services.llm_profile_analysis import _extract_content

        class _Choice:
            class _Msg:
                content = None
            message = _Msg()

        class _Response:
            choices = [_Choice()]

        assert _extract_content(_Response()) is None
