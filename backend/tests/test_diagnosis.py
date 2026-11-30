"""Unit tests for DiagnosisService."""

import uuid

from app.models.runtime import StudentProfile
from app.services.diagnosis import (
    DiagnosisProfileUpdate,
    DiagnosisQuestion,
    DiagnosisResult,
    DiagnosisService,
    RuleBasedDiagnosisService,
    _DIAGNOSIS_QUESTION_BANK,
)


def _tree_profile() -> StudentProfile:
    """Minimal StudentProfile with tree_binary_tree weak module and low preorder mastery."""
    return StudentProfile(
        student_id="test_student",
        learning_session_id=uuid.UUID("00000000-0000-0000-0000-000000000001"),
        version=1,
        summary="测试画像",
        goals={"exam": "408"},
        resource_preferences={},
        weak_modules=[{"module": "tree_binary_tree", "confidence": 0.55}],
        stuck_point_types=[{"type": "code_implementation", "confidence": 0.5}],
        knowledge_point_mastery=[
            {
                "knowledgePointId": "KB/tree_binary_tree/preorder_recursive",
                "mastery": 0.45,
                "confidence": 0.55,
            },
        ],
        analysis_provider="rule_based",
    )


def _no_mastery_profile() -> StudentProfile:
    """Profile with no knowledge_point_mastery entries."""
    return StudentProfile(
        student_id="test_student",
        learning_session_id=uuid.UUID("00000000-0000-0000-0000-000000000002"),
        version=1,
        summary="空掌握度",
        goals={},
        resource_preferences={},
        weak_modules=[],
        stuck_point_types=[],
        knowledge_point_mastery=[],
        analysis_provider="rule_based",
    )


# ── select_questions ──


class TestSelectQuestions:
    def test_returns_questions_for_known_module(self) -> None:
        service = RuleBasedDiagnosisService()
        profile = _tree_profile()
        questions = service.select_questions(module="tree_binary_tree", profile=profile, count=4)
        assert len(questions) == 4

    def test_respects_count_limit(self) -> None:
        service = RuleBasedDiagnosisService()
        profile = _tree_profile()
        questions = service.select_questions(module="tree_binary_tree", profile=profile, count=3)
        assert len(questions) == 3

    def test_returns_empty_for_unknown_module(self) -> None:
        service = RuleBasedDiagnosisService()
        profile = _tree_profile()
        questions = service.select_questions(module="unknown_module", profile=profile, count=5)
        assert questions == []

    def test_count_exceeding_bank_returns_all(self) -> None:
        service = RuleBasedDiagnosisService()
        profile = _tree_profile()
        bank_size = len(_DIAGNOSIS_QUESTION_BANK.get("tree_binary_tree", []))
        questions = service.select_questions(module="tree_binary_tree", profile=profile, count=999)
        assert len(questions) == bank_size

    def test_prioritises_low_mastery_kp(self) -> None:
        """Questions matching low-mastery knowledge points should come first."""
        service = RuleBasedDiagnosisService()
        profile = _tree_profile()  # has low mastery on KB/tree_binary_tree/preorder_recursive
        questions = service.select_questions(module="tree_binary_tree", profile=profile, count=4)
        # DQ_tree_001 and DQ_tree_002 reference preorder_recursive
        preorder_ids = {"DQ_tree_001", "DQ_tree_002"}
        first_ids = {q.question_id for q in questions[:2]}
        assert bool(preorder_ids & first_ids)

    def test_stable_ordering_no_random(self) -> None:
        """Same inputs should produce same output — no randomization."""
        service = RuleBasedDiagnosisService()
        profile = _tree_profile()
        first = service.select_questions(module="tree_binary_tree", profile=profile, count=4)
        second = service.select_questions(module="tree_binary_tree", profile=profile, count=4)
        assert [q.question_id for q in first] == [q.question_id for q in second]

    def test_no_mastery_profile_returns_stable_order(self) -> None:
        """Profile with no knowledge_point_mastery still returns questions in stable order."""
        service = RuleBasedDiagnosisService()
        profile = _no_mastery_profile()
        questions = service.select_questions(module="tree_binary_tree", profile=profile, count=3)
        assert len(questions) == 3
        # Should be stable: easy → medium → hard
        difficulties = [q.difficulty for q in questions]
        assert difficulties == sorted(difficulties, key=lambda d: {"easy": 0, "medium": 1, "hard": 2}[d])


# ── evaluate ──


class TestEvaluate:
    def test_all_correct(self) -> None:
        service = RuleBasedDiagnosisService()
        profile = _tree_profile()
        questions = service.select_questions(module="tree_binary_tree", profile=profile, count=3)
        answers = {q.question_id: q.correct_answer for q in questions}
        result = service.evaluate(questions=questions, answers=answers, profile=profile)
        assert result.score == 1.0

    def test_all_wrong(self) -> None:
        service = RuleBasedDiagnosisService()
        profile = _tree_profile()
        questions = service.select_questions(module="tree_binary_tree", profile=profile, count=3)
        # Pick deliberately wrong answers (first option that's not correct)
        answers = {}
        for q in questions:
            wrong = next(opt.value for opt in q.options if opt.value != q.correct_answer)
            answers[q.question_id] = wrong
        result = service.evaluate(questions=questions, answers=answers, profile=profile)
        assert result.score == 0.0

    def test_partial_score(self) -> None:
        service = RuleBasedDiagnosisService()
        profile = _tree_profile()
        questions = service.select_questions(module="tree_binary_tree", profile=profile, count=4)
        answers = {q.question_id: q.correct_answer for q in questions}
        # Make first question wrong
        first_q = questions[0]
        wrong = next(opt.value for opt in first_q.options if opt.value != first_q.correct_answer)
        answers[first_q.question_id] = wrong
        result = service.evaluate(questions=questions, answers=answers, profile=profile)
        assert result.score == 0.75

    def test_empty_questions_returns_zero_score(self) -> None:
        service = RuleBasedDiagnosisService()
        profile = _tree_profile()
        result = service.evaluate(questions=[], answers={}, profile=profile)
        assert result.score == 0.0

    def test_missing_answer_treated_as_wrong(self) -> None:
        service = RuleBasedDiagnosisService()
        profile = _tree_profile()
        questions = service.select_questions(module="tree_binary_tree", profile=profile, count=3)
        answers = {q.question_id: q.correct_answer for q in questions}
        # Remove answer for first question
        del answers[questions[0].question_id]
        result = service.evaluate(questions=questions, answers=answers, profile=profile)
        assert result.score < 1.0

    def test_returns_profile_update(self) -> None:
        service = RuleBasedDiagnosisService()
        profile = _tree_profile()
        questions = service.select_questions(module="tree_binary_tree", profile=profile, count=3)
        answers = {q.question_id: q.correct_answer for q in questions}
        # Make one wrong so we get weak_module_signals
        first_q = questions[0]
        wrong = next(opt.value for opt in first_q.options if opt.value != first_q.correct_answer)
        answers[first_q.question_id] = wrong

        result = service.evaluate(questions=questions, answers=answers, profile=profile)
        assert isinstance(result.profile_update, DiagnosisProfileUpdate)
        assert isinstance(result.profile_update.knowledge_point_mastery, list)
        assert isinstance(result.profile_update.weak_modules, list)
        assert isinstance(result.profile_update.stuck_point_types, list)
        assert isinstance(result.profile_update.path_planning_hints, dict)

    def test_path_planning_hints_has_diagnosis_completed(self) -> None:
        service = RuleBasedDiagnosisService()
        profile = _tree_profile()
        questions = service.select_questions(module="tree_binary_tree", profile=profile, count=3)
        answers = {q.question_id: q.correct_answer for q in questions}
        result = service.evaluate(questions=questions, answers=answers, profile=profile)
        assert result.profile_update.path_planning_hints["diagnosisCompleted"] is True

    def test_path_planning_hints_has_score(self) -> None:
        service = RuleBasedDiagnosisService()
        profile = _tree_profile()
        questions = service.select_questions(module="tree_binary_tree", profile=profile, count=3)
        answers = {q.question_id: q.correct_answer for q in questions}
        result = service.evaluate(questions=questions, answers=answers, profile=profile)
        assert result.profile_update.path_planning_hints["diagnosisScore"] == 1.0

    def test_error_mode_tags_on_base_case_wrong(self) -> None:
        """Wrong answer on a base-case question should produce BASE_CASE_MISSING tag."""
        service = RuleBasedDiagnosisService()
        profile = _tree_profile()
        # Find a base-case tagged question
        bank = _DIAGNOSIS_QUESTION_BANK["tree_binary_tree"]
        base_case_qs = [q for q in bank if "base_case" in q.tags]
        assert len(base_case_qs) > 0
        q = base_case_qs[0]
        wrong = next(opt.value for opt in q.options if opt.value != q.correct_answer)
        answers = {q.question_id: wrong}
        result = service.evaluate(questions=[q], answers=answers, profile=profile)
        assert "BASE_CASE_MISSING" in result.error_mode_tags

    def test_error_mode_tags_on_null_safety_wrong(self) -> None:
        """Wrong answer on a null_safety question should produce NULL_SAFETY tag."""
        service = RuleBasedDiagnosisService()
        profile = _tree_profile()
        bank = _DIAGNOSIS_QUESTION_BANK["tree_binary_tree"]
        null_qs = [q for q in bank if "null_safety" in q.tags]
        assert len(null_qs) > 0
        q = null_qs[0]
        wrong = next(opt.value for opt in q.options if opt.value != q.correct_answer)
        answers = {q.question_id: wrong}
        result = service.evaluate(questions=[q], answers=answers, profile=profile)
        assert "NULL_SAFETY" in result.error_mode_tags

    def test_case_insensitive_answer_matching(self) -> None:
        service = RuleBasedDiagnosisService()
        profile = _tree_profile()
        questions = service.select_questions(module="tree_binary_tree", profile=profile, count=1)
        q = questions[0]
        answers = {q.question_id: q.correct_answer.lower()}
        result = service.evaluate(questions=questions, answers=answers, profile=profile)
        assert result.score == 1.0

    def test_weak_module_signals_on_wrong_answer(self) -> None:
        service = RuleBasedDiagnosisService()
        profile = _tree_profile()
        bank = _DIAGNOSIS_QUESTION_BANK["tree_binary_tree"]
        q = bank[0]
        wrong = next(opt.value for opt in q.options if opt.value != q.correct_answer)
        answers = {q.question_id: wrong}
        result = service.evaluate(questions=[q], answers=answers, profile=profile)
        # tree_binary_tree should appear in weak_module_signals
        modules = [s["module"] for s in result.weak_module_signals]
        assert "tree_binary_tree" in modules


# ── Protocol compliance ──


class TestDiagnosisServiceProtocol:
    def test_rule_based_satisfies_protocol(self) -> None:
        service: DiagnosisService = RuleBasedDiagnosisService()
        assert service.provider_name == "rule_based"

    def test_select_and_evaluate_roundtrip(self) -> None:
        service: DiagnosisService = RuleBasedDiagnosisService()
        profile = _tree_profile()
        questions = service.select_questions(module="tree_binary_tree", profile=profile, count=4)
        assert len(questions) == 4
        answers = {q.question_id: q.correct_answer for q in questions}
        result = service.evaluate(questions=questions, answers=answers, profile=profile)
        assert isinstance(result, DiagnosisResult)


# ── Question bank integrity ──


class TestDiagnosisQuestionBank:
    def test_all_ids_unique(self) -> None:
        all_ids: list[str] = []
        for qs in _DIAGNOSIS_QUESTION_BANK.values():
            for q in qs:
                all_ids.append(q.question_id)
        assert len(all_ids) == len(set(all_ids))

    def test_all_options_have_distinct_values(self) -> None:
        for qs in _DIAGNOSIS_QUESTION_BANK.values():
            for q in qs:
                values = [opt.value for opt in q.options]
                assert len(values) == len(set(values)), f"Duplicate options in {q.question_id}"

    def test_all_correct_answers_exist_in_options(self) -> None:
        for qs in _DIAGNOSIS_QUESTION_BANK.values():
            for q in qs:
                option_values = {opt.value for opt in q.options}
                assert q.correct_answer in option_values, (
                    f"correct_answer {q.correct_answer} not in options for {q.question_id}"
                )

    def test_all_have_valid_difficulty(self) -> None:
        valid = {"easy", "medium", "hard"}
        for qs in _DIAGNOSIS_QUESTION_BANK.values():
            for q in qs:
                assert q.difficulty in valid, f"{q.question_id} has invalid difficulty: {q.difficulty}"
