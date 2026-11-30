export interface HealthResponse {
  status: string;
}

export type LearningResourceType =
  | 'personalized_note'
  | 'knowledge_card'
  | 'practice_quiz'
  | 'code_lab'
  | 'code_case'
  | 'mistake_analysis';

export type SourceRef =
  | string
  | {
      title?: string;
      url?: string;
      label?: string;
      [key: string]: unknown;
    };

export interface QuestionItem {
  prompt: string;
  answer: string;
  explanation: string;
}

export interface LearningResourceItem {
  resourceItemId: string;
  type: LearningResourceType;
  title: string;
  summary?: string;
  prompt?: string;
  functionSignature?: string;
  body?: string;
  focusPoints?: string[];
  concepts?: string[];
  commonPitfalls?: string[];
  questions?: QuestionItem[];
  errorModes?: string[];
  suggestions?: string;
  sourceRefs: SourceRef[];
  completionStatus?: string;
}

export type LearningPackGenerationSource = 'static' | 'llm';

export type LearningPackFallbackReason =
  | 'llm_generation_failed'
  | 'llm_output_invalid';

export interface LearningPackView {
  learningPackId: string;
  learningPathNodeId: string;
  status: string;
  generationSource?: LearningPackGenerationSource;
  fallbackReason?: LearningPackFallbackReason | null;
  resources: LearningResourceItem[];
}

export type ProfilingProvider =
  | 'rule_based'
  | 'llm'
  | 'llm_fallback_rule_based';

export interface LearningSessionView {
  sessionId: string;
  studentId: string;
  state: string;
  currentProfileId: string | null;
  currentLearningPathId: string | null;
  currentLearningPack: LearningPackView | null;
  nextAction?: NextAction;
  nextActionTargetNodeId?: string | null;
  capabilities?: { node_feedback_available?: boolean };
  pathNodes?: PathNodeView[];
  profileSignals?: ProfileSignalsView;
  pathWeaknessAnchors?: PathWeaknessAnchorView[];
  profilingProvider: ProfilingProvider | null;
}

export interface ProfileSignalOption {
  id: string;
  label: string;
}

export interface ProfileSignalsView {
  weakModules: ProfileSignalOption[];
  stuckPointTypes: ProfileSignalOption[];
}

export type WeaknessAnchorStatus = 'active' | 'upcoming' | 'reinforced';

export type WeaknessAnchorReasonCode =
  | 'first_accessible_unfinished_node'
  | 'first_upcoming_unfinished_node'
  | 'last_completed_related_node';

export interface PathWeaknessAnchorView {
  weakModuleId: string;
  anchorPathNodeId: string;
  relatedPathNodeIds: string[];
  anchorStatus: WeaknessAnchorStatus;
  reasonCode: WeaknessAnchorReasonCode;
  reason: string;
}

export interface CreateLearningSessionRequest {
  studentId: string;
}

export interface CodeLabSubmissionRequest {
  resourceItemId: string;
  rawCode: string;
}

export interface CodeLabSubmissionAccepted {
  submissionId: string;
  taskId: string;
  status: string;
}

export interface TaskView {
  taskId: string;
  kind: string;
  status: string;
  stage: string;
  message: string;
  result?: {
    submissionId: string;
  };
  error?: string;
}

export interface CodeLabSubmissionResult {
  submissionId: string;
  status: string;
  passed: boolean | null;
  failedCases: string[];
  errorModeTags: string[];
  styleHints: string[];
  sourceRefs: SourceRef[];
  judgeError?: string | null;
}

export interface ResourceFeedbackItem {
  resourceItemId: string;
  usefulness: string | null;
  perceivedDifficulty: string | null;
  qualityIssues: string[];
  comment: string;
}

export interface NodeFeedbackRequest {
  learningPathNodeId: string;
  selfAssessedMastery: string;
  helpRequest: string | null;
  timeSpentSeconds: number | null;
  resourceCompletion: Record<string, unknown>;
  resourceFeedback: ResourceFeedbackItem[];
}

export interface NodeFeedbackResponse {
  status: string;
  nodeFeedbackId: string;
  newProfileId: string | null;
  nextAction: string;
}

export type NextAction =
  | 'submit_profiling'
  | 'submit_diagnosis'
  | 'submit_code_lab'
  | 'review_mistake_analysis'
  | 'submit_node_feedback'
  | 'demo_loop_completed'
  | 'open_learning_node'
  | 'continue_node_practice'
  | 'review_practice_feedback'
  | 'open_next_node'
  | 'path_completed';

export interface PathNodeView {
  id: string;
  title: string;
  module: string;
  status: 'locked' | 'available' | 'in_progress' | 'completed' | 'skipped';
  accessible: boolean;
  track: 'mainline' | 'review_backfill';
  bestScore: number | null;
  position?: number;
  rationale?: string;
}

export interface PracticeQuestionView {
  questionId: string;
  prompt: string;
  options?: { value: string; label: string }[];
}

export interface PracticeItemView {
  id: string;
  type: 'practice_quiz' | 'code_case' | 'code_lab';
  maxScore: number;
  questions?: PracticeQuestionView[];
  stub?: string | null;
  spec?: Record<string, unknown> | null;
  // 新增 —— 全部可选
  prompt?: string;
  description?: string;
  languageOptions?: string[];
  starterCode?: string;
  examples?: PracticeExample[];
  constraints?: string[];
}

export interface PracticeExample {
  name: string;
  input: string;
  expected: string;
  explanation?: string;
}

export interface NodePracticeResponse {
  nodeId: string;
  title: string;
  items: PracticeItemView[];
  passingScore: number;
}

export interface PracticeItemAnswer {
  itemId: string;
  type: 'practice_quiz' | 'code_case' | 'code_lab';
  answers?: { questionId: string; answer: string }[];
  code?: string;
}

export interface PracticeSubmissionResponse {
  submissionId: string;
  status: 'running' | 'completed' | 'failed';
  totalScore?: number;
  breakdown?: { itemId: string; type: string; score: number; maxScore: number }[];
  nextAction: NextAction;
  nextActionTargetNodeId: string | null;
  session?: LearningSessionView;
}

// ---------------------------------------------------------------------------
// Workspace types for three-column learning page
// ---------------------------------------------------------------------------

export interface KnowledgeCardItem {
  resourceItemId: string;
  title: string;
  type: 'knowledge_card';
  concepts: string[];
  commonPitfalls: string[];
}

export interface KnowledgePanelData {
  currentNodeId: string;
  cards: KnowledgeCardItem[];
}

export interface ConversationMessage {
  id: string;
  role: 'user' | 'assistant' | 'system';
  content: string;
  status: 'created' | 'streaming' | 'completed' | 'stopped' | 'failed';
  finishReason: 'completed' | 'user_stopped' | 'upstream_error' | string | null;
  sourceRefs: Record<string, unknown>[];
  agentRunId: string | null;
  createdAt: string;
}

export interface NodeConversationResponse {
  conversationId: string;
  learningSessionId: string;
  learningPathNodeId: string;
  messages: ConversationMessage[];
}

export interface SuggestedPromptsResponse {
  prompts: string[];
}

export interface ResourcePanelData {
  generationSource: LearningPackGenerationSource;
  fallbackReason: LearningPackFallbackReason | null;
  resources: LearningResourceItem[];
}

export interface ActionState {
  availablePractices: string[];
  canCompleteLearning: boolean;
  canSubmitNodeFeedback: boolean;
  nextAction: string;
}

export interface WorkspaceResponse {
  session: LearningSessionView;
  knowledgePanel: KnowledgePanelData;
  resourcePanel: ResourcePanelData;
  actionState: ActionState;
  nodeSummary: NodeSummaryView | null;
  practicePanel: PracticePanelView | null;
  feedbackState: FeedbackStateView | null;
}

// ---------------------------------------------------------------------------
// Workspace extension types for practice sub-route and feedback modal
// ---------------------------------------------------------------------------

export interface NodeSummaryView {
  learningPathNodeId: string;
  title: string;
  module: string | null;
  status: string;
}

export interface CodeLabLatestResultView {
  submissionId: string;
  passed: boolean;
  judgeError: string | null;
}

export interface CodeLabPracticeView {
  resourceItemId: string;
  title: string;
  prompt: string;
  functionSignature: string;
  sourceRefs: SourceRef[];
  latestResult: CodeLabLatestResultView | null;
}

export interface PracticePanelView {
  codeLabs: CodeLabPracticeView[];
}

export interface FeedbackSummaryView {
  nodeTitle: string;
  codeLabTitle: string;
  resultText: string;
}

export interface FeedbackStateView {
  canOpenFeedback: boolean;
  summary: FeedbackSummaryView;
}

export interface ConversationMessageRequest {
  message: string;
}

export type ConversationTurnStatus = 'pending' | 'streaming' | 'stopping' | 'completed' | 'partial' | 'failed';

export interface ConversationTurnCreateResponse {
  turnId: string;
  status: ConversationTurnStatus;
  eventsUrl: string;
}

export interface ConversationTurnStatusResponse {
  turnId: string;
  status: ConversationTurnStatus;
  answerStatus?: 'completed' | 'partial' | 'failed' | null;
  finishReason?: 'completed' | 'user_stopped' | 'upstream_error' | null;
}

export interface ConversationTurnEvent {
  turnId: string;
  sequence: number;
  eventType: 'turn.created' | 'turn.stage' | 'message.delta' | 'turn.completed' | 'turn.partial' | 'turn.failed';
  agentId?: string;
  agentName?: string;
  role?: 'assistant';
  stage?: 'thinking' | 'retrieving' | 'answering' | 'finalizing';
  contentDelta?: string;
  sourceRefs?: string[];
  turnStatus?: ConversationTurnStatus;
  answerStatus?: 'completed' | 'partial' | 'failed';
  finishReason?: 'completed' | 'user_stopped' | 'upstream_error';
  createdAt?: string;
}

export interface LearningCompletionRequest {
  learningPathNodeId: string;
}

export interface LearningCompletionResponse {
  status: string;
  workspace: WorkspaceResponse;
}

export interface ProfilingGoal {
  exam: string;
  targetStage: string;
  targetDate: string | null;
}

export interface ProfilingSelfAssessment {
  weakModules: string[];
  comfortableModules: string[];
  stuckPointTypes: string[];
}

export interface ProfilingPreferences {
  preferredResourceTypes: string[];
  pace: string;
  explanationStyle: string;
}

export interface ProfilingConstraints {
  dailyMinutes: number | null;
}

export interface ProfilingSubmissionRequest {
  goal: ProfilingGoal;
  selfAssessment: ProfilingSelfAssessment;
  preferences: ProfilingPreferences;
  constraints: ProfilingConstraints;
  notes: string;
}

export interface ProfilingSubmissionResponse {
  profilingSubmissionId: string;
  newProfileId: string;
  session: LearningSessionView;
}

export interface DiagnosisOptionItem {
  value: string;
  label: string;
}

export interface DiagnosisQuestionItem {
  questionId: string;
  module: string;
  knowledgePointId: string;
  questionType: string;
  prompt: string;
  options: DiagnosisOptionItem[];
  tags: string[];
  difficulty: string;
}

export interface DiagnosisQuestionsResponse {
  questions: DiagnosisQuestionItem[];
}

export interface DiagnosisSubmissionRequest {
  answers: Record<string, string>;
}

export interface DiagnosisSubmissionResponse {
  diagnosisSubmissionId: string;
  newProfileId: string;
  score: number;
  session: LearningSessionView;
}

export interface ResourceCompleteResponse {
  status: string;
}

export interface ApiError {
  message: string;
  status?: number;
  error?: string;
  details?: Record<string, unknown>;
}

export interface CodeLabSubmissionViolation {
  code: string;
  message: string;
  line: number | null;
  column: number | null;
}

export interface OpenPathNodeResponse {
  node: PathNodeView;
  session: LearningSessionView;
}

export type ApiResult<T> =
  | {
      data: T;
      error: null;
    }
  | {
      data: null;
      error: ApiError;
    };

// ---------------------------------------------------------------------------
// Material Study types
// ---------------------------------------------------------------------------

export interface MaterialListItem {
  materialId: string;
  title: string;
  charCount: number;
  truncated: boolean;
  segmentCount: number;
  summaryStatus: string;
  createdAt: string;
}

export interface MaterialListResponse {
  materials: MaterialListItem[];
}

export interface MaterialSessionView {
  status: 'active' | 'no_active_material';
  activeMaterial: {
    materialId: string;
    title: string;
    summary: string;
    summaryStatus: string;
    summaryProvider: string | null;
  } | null;
  candidateSignalCount: number;
  qaWindow: { total: number; recent: MaterialQAItem[] };
  segments: { segmentIndex: number; text: string }[] | null;
}

export interface MaterialQAItem {
  question: string;
  answer: string;
  answerStatus: string;
  answerProvider: string | null;
  sourceRefs: string[];
  createdAt: string;
}

export interface MaterialQuestionResponse {
  answer: string;
  answerStatus: string;
  answerProvider: string | null;
  sourceRefs: string[];
}

export interface MaterialSummaryResponse {
  summary: string;
  summaryStatus: string;
  summaryProvider: string | null;
}

export interface BackflowSignalCandidate {
  signalId: string;
  signalType: string;
  target: string;
  reasonText: string;
  confirmable: boolean;
}

export interface MaterialCreateRequest {
  title: string;
  content: string;
  inputMode: 'text' | 'pdf';
}

export interface ActivateRequest {
  materialId: string;
}

export interface QuestionRequest {
  question: string;
}

export interface LocalResourceRequest {
  resourceType: string;
}

// ---------------------------------------------------------------------------
// Identity types
// ---------------------------------------------------------------------------

/** Current user stored in localStorage */
export interface CurrentUser {
  userId: string;
  userName: string;
}

/** Account-layer user profile projection from GET /users/{id} */
export interface UserProfileView {
  id: string;
  name: string;
  hasPin: boolean;
}

/** Minimal resume context for path page landing */
export interface ResumeContext {
  hasSession: boolean;
  sessionId: string | null;
  nextAction: string | null;
  nextActionTargetNodeId: string | null;
}

/** POST /identity and GET /resume-context response shape */
export interface IdentityResponse {
  user: {
    id: string;
    name: string;
  };
  resumeContext: ResumeContext;
}

/** POST /identity request body */
export interface IdentityRequest {
  name: string;
  pin?: string;
}

/** POST /users/{id}/pin request */
export interface SetPinRequest {
  newPin: string;
}

/** PUT /users/{id}/pin request */
export interface ChangePinRequest {
  currentPin: string;
  newPin: string;
}

/** DELETE /users/{id}/pin request */
export interface ClearPinRequest {
  currentPin: string;
}

// ── Practice Run (代码运行尝试) ─────────────────────────────────────

export type PracticeRunStatus = 'passed' | 'failed' | 'rejected' | 'judge_error';

export interface PracticeRunCaseResult {
  name: string;
  passed: boolean;
  actual: string;
  expected: string;
  explanation?: string;
}

export interface PracticeRunResponse {
  runId: string;
  status: PracticeRunStatus;
  durationMs: number;
  stdout: string;
  stderr: string | null;
  message: string | null;
  caseResults: PracticeRunCaseResult[];
}

// ── Resource Studio ────────────────────────────────────────────────

export type ResourceStudioResourceType =
  | "mistake_analysis"
  | "review_outline"
  | "flash_cards"
  | "weakness_list"
  | "knowledge_structure"
  | "concept_explanation";

export interface StudioCitationLocator {
  kind: string;
  sourceId: string;
  segmentId: string;
}

export interface StudioCitation {
  citationId: string;
  sourceType: string;
  sourceRef: string;
  label: string;
  snippet: string;
  locator: StudioCitationLocator;
}

export interface ResourceStudioVersion {
  versionId: string;
  type: ResourceStudioResourceType;
  version: number;
  status: string;
  title: string;
  content?: Record<string, unknown>;
  citations?: StudioCitation[];
  generationSource?: string;
  agentRunId?: string;
  createdAt: string;
}

export interface ResourceStudioItem {
  type: ResourceStudioResourceType;
  status: "not_generated" | "ready";
  recommended: boolean;
  recommendationReason?: string;
  currentVersion: ResourceStudioVersion | null;
  versionCount: number;
}

export interface ResourceStudioView {
  nodeId: string;
  items: ResourceStudioItem[];
}

export interface ResourceStudioVersionList {
  items: ResourceStudioVersion[];
  total: number;
  limit: number;
  offset: number;
}

export interface ResourceStudioVersionCreate {
  title?: string | null;
  prompt?: string | null;
  sourceMessageId?: string | null;
}

export interface ResourceStudioAsyncVersionCreateResponse {
  agentRunId: string;
  status: string;
  eventsUrl: string;
}

export interface AgentRunRead {
  id: string;
  learningSessionId: string;
  learningPathNodeId: string | null;
  triggerType: string;
  runIntent: string;
  mutationScope: string;
  status: string;
  outcomeType: string | null;
  failureType: string | null;
  failureSummary: string | null;
  createdAt: string;
  startedAt: string | null;
  completedAt: string | null;
}

export interface AgentRunEvent {
  agentRunId: string;
  agentId: string;
  eventType: string;
  visibility: 'student' | string;
  status: string;
  message: string;
}

export interface ResourceStudioVersionUpdate {
  title: string;
}

export interface ResourceStudioVersionFeedbackCreate {
  helpfulness?: string | null;
  perceivedDifficulty?: string | null;
  qualityIssues?: string[];
  comment?: string | null;
}

export interface ResourceStudioVersionFeedbackRead {
  id: string;
  learningSessionId: string;
  learningPathNodeId: string;
  resourceType: string;
  versionId: string;
  helpfulness: string | null;
  perceivedDifficulty: string | null;
  qualityIssues: string[];
  comment: string;
  createdAt: string;
  updatedAt: string;
}

// Knowledge structure specific types
export interface KnowledgeStructureNode {
  id: string;
  label: string;
  kind: "current_node" | "prerequisite" | "next_node" | "related_node";
  module: string;
  knowledgeNodeRefs: string[];
  summary?: string;
}

export interface KnowledgeStructureEdge {
  id: string;
  source: string;
  target: string;
  relation: string;
  label?: string;
}

export interface KnowledgeStructureContent {
  focusNodeId: string;
  nodes: KnowledgeStructureNode[];
  edges: KnowledgeStructureEdge[];
}

export interface ConceptExplanationCitationRef {
  citationId?: string;
  label?: string;
  sourceRef?: string;
  snippet?: string;
}

export interface ConceptExplanationContent {
  title?: string;
  summary?: string;
  explanation?: string;
  keyPoints?: string[];
  key_points?: string[];
  example?: string;
  commonMisconceptions?: string[];
  common_misconceptions?: string[];
  nextStep?: string;
  next_step?: string;
  citations?: ConceptExplanationCitationRef[];
}

// ---------------------------------------------------------------------------
// Governance types — Critic / Council 资源治理闭环
// ---------------------------------------------------------------------------

/** 治理审阅状态（ResourceStudioVersion.governance_status） */
export type GovernanceStatus =
  | 'draft'
  | 'review_pending'
  | 'revision_required'
  | 'council_pending'
  | 'active'
  | 'critic_unavailable'
  | 'governance_blocked';

/** Critic 审阅失败等级 */
export type FailureLevel = 'minor' | 'moderate' | 'critical' | null;

/** 治理修订决策 */
export type RevisionDecision =
  | 'pass'
  | 'owner_revision'
  | 'partial_regenerate'
  | 'needs_council'
  | 'block';

/** Council 触发码 */
export type CouncilTriggerCode =
  | 'critic_conclusion_conflict'
  | 'critic_low_confidence';

/** Critic 评议视角 */
export type CriticPerspective = 'fact_consistency' | 'resource_usability';

/** Critic 单条审阅发现 */
export interface CriticFinding {
  category: string;
  severity: 'info' | 'warning' | 'error';
  message: string;
}

/** 单个 Critic 视角审阅结果 */
export interface CriticReviewResult {
  perspective: CriticPerspective;
  hardConstraintResult: 'passed' | 'failed';
  factAccuracy: 'passed' | 'warning' | 'failed';
  resourceQuality: 'passed' | 'warning' | 'failed';
  studentFit: 'passed' | 'warning' | 'failed';
  confidence: number;
  findings: CriticFinding[];
  failureLevel: FailureLevel;
  revisionDecision: RevisionDecision;
  needsCouncil: boolean;
}

/** Council 裁决结果 — 覆盖后端实际返回的所有合法值 */
export type CouncilDecisionValue =
  | 'pass'
  | 'owner_revision'
  | 'partial_regenerate'
  | 'block';

export interface CouncilDecision {
  decision: CouncilDecisionValue;
  triggerCode: CouncilTriggerCode;
  reasonSummary: string;
  confidence: number;
}

// ── Backend contract types ────────────────────────────────────────────

/**
 * 治理审阅记录 — 对应后端 GovernanceReviewRead。
 * findings 为结构化 dict（非数组），由 adapter 映射为 CriticFinding[]。
 */
export interface GovernanceReviewRead {
  reviewId: string;
  resourceVersionId: string;
  agentRunId: string;
  councilTaskId: string | null;
  attempt: number;
  status: string;
  failureLevel: FailureLevel;
  revisionDecision: RevisionDecision | null;
  reviewedContentHash: string | null;
  findings: Record<string, unknown> | null;
  councilDecision: Record<string, unknown> | null;
  createdAt: string;
  completedAt: string | null;
}

/** 资源版本治理状态 — 对应后端 GovernanceResourceVersionRead */
export interface GovernanceResourceVersionRead {
  versionId: string;
  resourceType: string;
  version: number;
  generationStatus: string;
  governanceStatus: GovernanceStatus;
  revisionNumber: number;
  parentVersionId: string | null;
  contentHash: string | null;
  title: string;
  latestReview: GovernanceReviewRead | null;
  createdAt: string;
}

/** 治理时间线事件 — 对应后端 GovernanceReviewTimelineEvent */
export interface GovernanceTimelineEvent {
  eventType: string;
  agent: string;
  action: string;
  summary: string;
  createdAt: string;
}

/** 治理审阅时间线 — 对应后端 GovernanceReviewTimeline */
export interface GovernanceReviewTimeline {
  reviewId: string;
  events: GovernanceTimelineEvent[];
}

// ── UI adapter types ─────────────────────────────────────────────────

/** 治理审阅记录 — UI 适配层（findings 已映射为 CriticFinding[]） */
export interface GovernanceReview {
  reviewId: string;
  resourceVersionId: string;
  agentRunId: string;
  councilTaskId: string | null;
  attempt: number;
  status: string;
  failureLevel: FailureLevel;
  revisionDecision: RevisionDecision | null;
  reviewedContentHash: string | null;
  findings: CriticFinding[];
  criticReviews: CriticReviewResult[];
  councilDecision: CouncilDecision | null;
  createdAt: string;
  completedAt: string | null;
}

/** 治理状态查询响应 — UI 适配层（由 GovernanceResourceVersionRead + timeline 适配生成） */
export interface GovernanceStateResponse {
  versionId: string;
  resourceType: string;
  version: number;
  generationStatus: string;
  governanceStatus: GovernanceStatus;
  revisionNumber: number;
  parentVersionId: string | null;
  contentHash: string | null;
  title: string;
  latestReview: GovernanceReview | null;
  timeline: GovernanceTimelineEvent[];
  createdAt: string;
}

// Labels for display
export const resourceStudioTypeLabels: Record<ResourceStudioResourceType, string> = {
  mistake_analysis: "错题卡点解析",
  review_outline: "复习提纲",
  flash_cards: "速记卡片",
  weakness_list: "薄弱点清单",
  knowledge_structure: "知识结构视图",
  concept_explanation: "补充讲解卡",
};
