# v0.1 Student Profile Schema

## Purpose

`StudentProfile` is the structured decision state written only by the profile analysis agent. It converts profiling answers, diagnosis reports, node feedback, resource-feedback patterns, material reflection signals, quiz results, and code-lab judge results into stable evidence for learning-path planning and resource personalization.

## Ownership

- Only the profile analysis agent writes `StudentProfile`.
- Other agents and services submit evidence.
- `errorModeStats` is cumulative evidence, not a replacement for raw submissions or judge results.
- Raw code submissions and judge results must remain separately persisted for audit.
- `StudentProfile` is decision-driving state, so updates create a new version rather than mutating the current version in place.
- `LearningSession.current_profile_id` points to the latest profile version for the active learning session.
- v0.1 does not need a public profile-version history API; version rows exist to preserve reproducible decision inputs.

## Required Error Mode Enum

v0.1 must support these keys globally:

```json
[
  "BASE_CASE_MISSING",
  "RECURSION_ORDER_WRONG",
  "OFF_BY_ONE",
  "COMPLEXITY_WRONG",
  "NULL_SAFETY"
]
```

All keys must exist in `errorModeStats`. Missing keys are invalid.
The global error-mode enum is the profile error vocabulary. Individual code labs still define their own allowed return set and must not emit unrelated global tags as speculative evidence.

## Required Style Hint Enum

v0.1 must support these style hint keys globally:

```json
[
  "ITERATIVE_NOT_EXPECTED"
]
```

Style hints are not error modes. They describe passing submissions whose implementation style differs from the teaching expectation.

## Minimal JSON Example

```json
{
  "profileId": "profile_demo_001",
  "studentId": "7e7f4c2e-2a9f-4fb7-98f0-a928f0e9d0b3",
  "learningSessionId": "session_demo_001",
  "version": 1,
  "summary": "该学生当前在树与二叉树的递归遍历上存在基例处理和空节点处理风险，适合先完成前序遍历补救节点。",
  "goals": {
    "exam": "408",
    "targetStage": "data_structure_review"
  },
  "resourcePreferences": {
    "preferredTypes": ["knowledge_card", "code_lab"],
    "styleHints": ["step_by_step", "code_first"]
  },
  "weakModules": [
    {
      "module": "tree_binary_tree",
      "confidence": 0.78,
      "evidenceRefs": ["diagnostic_report_demo_001", "code_submission_demo_001"]
    }
  ],
  "stuckPointTypes": [
    {
      "type": "code_implementation",
      "confidence": 0.82,
      "evidenceRefs": ["code_submission_demo_001"]
    },
    {
      "type": "step_derivation",
      "confidence": 0.55,
      "evidenceRefs": ["diagnostic_report_demo_001"]
    }
  ],
  "knowledgePointMastery": [
    {
      "knowledgePointId": "KB/tree/preorder_recursive",
      "mastery": 0.42,
      "confidence": 0.74,
      "evidenceCount": 3,
      "lastEvidenceAt": "2026-05-11T00:00:00Z"
    }
  ],
  "errorModeStats": {
    "BASE_CASE_MISSING": 2,
    "RECURSION_ORDER_WRONG": 1,
    "OFF_BY_ONE": 0,
    "COMPLEXITY_WRONG": 0,
    "NULL_SAFETY": 1
  },
  "styleHintStats": {
    "ITERATIVE_NOT_EXPECTED": 0
  },
  "codeAbility": {
    "status": "measured",
    "score": 0.38,
    "confidence": 0.66,
    "evidenceCount": 1,
    "lastEvidenceRef": "code_submission_demo_001"
  },
  "pathPlanningHints": {
    "needsReplan": true,
    "replanReasons": [
      "LOW_MASTERY_ON_CURRENT_NODE",
      "REPEATED_ERROR_MODE"
    ],
    "recommendedNextNodeTypes": ["remedial", "reinforcement"]
  },
  "analysisProvider": "llm",
  "updatedAt": "2026-05-11T00:00:00Z"
}
```

## Field Rules

### `knowledgePointMastery`

- Must be keyed by structured knowledge-base node IDs.
- Must operate at knowledge-point level, not only module level.
- Must include `mastery` and `confidence`.
- Low-confidence diagnosis evidence may create a low-confidence mastery estimate, but must not trigger broad path replanning by itself.

### `errorModeStats`

- Must use predefined enum keys.
- Must store cumulative counts.
- Must not store free-text error explanations.
- Must be updated from judge results and mistake-analysis outputs through the profile analysis agent.
- Must include zero values for known tags with no evidence.
- In the first fixed code lab, every returned `errorModeTags` value increments the matching cumulative count once on the newly created profile version after the judge result is persisted.

### `styleHintStats`

- Must use predefined style hint enum keys.
- Must store cumulative counts for style hints separately from error evidence.
- Must not reduce mastery, code correctness, or pass/fail-derived `codeAbility.score` by itself.
- In the first fixed code lab, every returned `styleHints` value increments the matching cumulative count once on the newly created profile version.

### `codeAbility`

- Must be independent from general knowledge mastery.
- `status` is `not_measured` until at least one accepted code-lab submission exists.
- `score` should be conservative when evidence count is low.
- Style hints may lower style-specific confidence or trigger a hint, but must not reduce pass/fail correctness by themselves.
- In the first fixed code lab, the minimal update creates a new profile version, sets `status="measured"`, increments `evidenceCount`, records the submission as `lastEvidenceRef`, and adjusts the conservative score from the passed/failed judge result.

### `analysisProvider`

- Must be one of `rule_based`, `llm`, `llm_fallback_rule_based`.
- Set once by `ProfileAnalysisService` when the initial profile (v1) is created.
- Subsequent profile versions (code_lab, node_feedback) inherit the value from the previous version — they do not recompute it.
- Stored as `VARCHAR(32) NOT NULL` with a CHECK constraint.
- Exposed to the frontend as `profilingProvider` in `LearningSessionView` (read-only projection).

## Replanning Use

The path planner must not read raw quiz or code submissions directly. It reads `StudentProfile`, especially:

- Low `knowledgePointMastery.mastery` with meaningful `confidence`
- Repeated `errorModeStats` patterns
- `codeAbility.status` and `codeAbility.score`
- `pathPlanningHints.needsReplan`

Example:

- `BASE_CASE_MISSING >= 2` on `KB/tree/preorder_recursive` can justify a remedial recursion-base-case node.
- `NULL_SAFETY >= 1` can justify a knowledge card or code lab focused on empty-tree handling.
- Low `codeAbility.score` with `code_implementation` stuck-point type can prioritize another code_lab over passive notes.

## Validation Rules

- Reject profiles missing any required `errorModeStats` enum key.
- Reject unknown `errorModeStats` keys unless the enum is explicitly versioned.
- Reject profiles missing any required `styleHintStats` enum key.
- Reject unknown `styleHintStats` keys unless the enum is explicitly versioned.
- Reject `knowledgePointMastery` entries whose `knowledgePointId` is not present in the structured knowledge base.
- Reject `codeAbility.status = "measured"` when `evidenceCount = 0`.
