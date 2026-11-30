import type {
  ActivateRequest,
  BackflowSignalCandidate,
  CodeLabSubmissionAccepted,
  CodeLabSubmissionRequest,
  CodeLabSubmissionResult,
  ConversationTurnCreateResponse,
  ConversationTurnStatusResponse,
  CreateLearningSessionRequest,
  LearningSessionView,
  MaterialCreateRequest,
  MaterialListResponse,
  MaterialListItem,
  MaterialQuestionResponse,
  MaterialSessionView,
  MaterialSummaryResponse,
  NodeFeedbackRequest,
  NodeFeedbackResponse,
  ProfilingSubmissionRequest,
  ProfilingSubmissionResponse,
  QuestionRequest,
  ResourceCompleteResponse,
  TaskView,
} from '../types';
import { getConfiguredApiBaseUrl } from '../env';
import { joinApiPath, requestJson } from './request';

type ApiOptions = {
  signal?: AbortSignal;
};

export function createLearningSession(
  body: CreateLearningSessionRequest,
  options: ApiOptions = {},
) {
  return requestJson<LearningSessionView>(
    'learning-sessions',
    {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json',
      },
      body: JSON.stringify(body),
      signal: options.signal,
    },
    '创建学习会话失败',
  );
}

export function fetchLearningSession(sessionId: string, options: ApiOptions = {}) {
  return requestJson<LearningSessionView>(
    `learning-sessions/${encodeURIComponent(sessionId)}`,
    {
      method: 'GET',
      signal: options.signal,
    },
    '读取学习会话失败',
  );
}

export function submitCodeLabSubmission(
  sessionId: string,
  body: CodeLabSubmissionRequest,
  options: ApiOptions = {},
) {
  return requestJson<CodeLabSubmissionAccepted>(
    `learning-sessions/${encodeURIComponent(sessionId)}/code-lab-submissions`,
    {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json',
      },
      body: JSON.stringify(body),
      signal: options.signal,
    },
    '提交 code lab 失败',
  );
}

export function fetchTask(taskId: string, options: ApiOptions = {}) {
  return requestJson<TaskView>(
    `tasks/${encodeURIComponent(taskId)}`,
    {
      method: 'GET',
      signal: options.signal,
    },
    '读取任务状态失败',
  );
}

export function fetchCodeLabSubmission(
  submissionId: string,
  options: ApiOptions = {},
) {
  return requestJson<CodeLabSubmissionResult>(
    `code-lab-submissions/${encodeURIComponent(submissionId)}`,
    {
      method: 'GET',
      signal: options.signal,
    },
    '读取判题结果失败',
  );
}

export function completeResourceItem(
  sessionId: string,
  resourceItemId: string,
  options: ApiOptions = {},
) {
  return requestJson<ResourceCompleteResponse>(
    `learning-sessions/${encodeURIComponent(sessionId)}/resources/${encodeURIComponent(resourceItemId)}/complete`,
    { method: 'POST', signal: options.signal },
    '标记资源完成失败',
  );
}

export function submitNodeFeedback(
  sessionId: string,
  body: NodeFeedbackRequest,
  options: ApiOptions = {},
) {
  return requestJson<NodeFeedbackResponse>(
    `learning-sessions/${encodeURIComponent(sessionId)}/node-feedback`,
    {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body),
      signal: options.signal,
    },
    '提交节点反馈失败',
  );
}

export function submitProfiling(
  sessionId: string,
  body: ProfilingSubmissionRequest,
  options: ApiOptions = {},
) {
  return requestJson<ProfilingSubmissionResponse>(
    `learning-sessions/${encodeURIComponent(sessionId)}/profiling-submissions`,
    {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body),
      signal: options.signal,
    },
    '提交建档失败',
  );
}

import type {
  ConversationMessageRequest,
  DiagnosisQuestionsResponse,
  DiagnosisSubmissionRequest,
  DiagnosisSubmissionResponse,
  LearningCompletionRequest,
  LearningCompletionResponse,
  NodeConversationResponse,
  SuggestedPromptsResponse,
  WorkspaceResponse,
} from '../types';

export function fetchDiagnosisQuestions(sessionId: string, options: ApiOptions = {}) {
  return requestJson<DiagnosisQuestionsResponse>(
    `learning-sessions/${encodeURIComponent(sessionId)}/diagnosis-questions`,
    { method: 'GET', signal: options.signal },
    '读取诊断题目失败',
  );
}

export function submitDiagnosis(
  sessionId: string,
  body: DiagnosisSubmissionRequest,
  options: ApiOptions = {},
) {
  return requestJson<DiagnosisSubmissionResponse>(
    `learning-sessions/${encodeURIComponent(sessionId)}/diagnosis-submissions`,
    {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body),
      signal: options.signal,
    },
    '提交诊断失败',
  );
}

// ---------------------------------------------------------------------------
// Workspace API
// ---------------------------------------------------------------------------

export function fetchWorkspace(
  sessionId: string,
  options: ApiOptions = {},
) {
  return requestJson<WorkspaceResponse>(
    `learning-sessions/${encodeURIComponent(sessionId)}/workspace`,
    { method: 'GET', signal: options.signal },
    '读取学习工作台失败',
  );
}

export function fetchNodeConversation(
  sessionId: string,
  nodeId: string,
  options: ApiOptions = {},
) {
  return requestJson<NodeConversationResponse>(
    `learning-sessions/${encodeURIComponent(sessionId)}/path-nodes/${encodeURIComponent(nodeId)}/conversation`,
    { method: 'GET', signal: options.signal },
    '读取节点对话失败',
  );
}

export function fetchNodeConversationSuggestedPrompts(
  sessionId: string,
  nodeId: string,
  options: ApiOptions = {},
) {
  return requestJson<SuggestedPromptsResponse>(
    `learning-sessions/${encodeURIComponent(sessionId)}/path-nodes/${encodeURIComponent(nodeId)}/conversation/suggested-prompts`,
    { method: 'GET', signal: options.signal },
    '读取推荐提问失败',
  );
}

export function createConversationTurn(
  sessionId: string,
  nodeId: string,
  body: ConversationMessageRequest,
  options: ApiOptions = {},
) {
  return requestJson<ConversationTurnCreateResponse>(
    `learning-sessions/${encodeURIComponent(sessionId)}/path-nodes/${encodeURIComponent(nodeId)}/conversation/turns`,
    {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body),
      signal: options.signal,
    },
    '创建流式对话失败',
  );
}

export function stopConversationTurn(
  sessionId: string,
  nodeId: string,
  turnId: string,
  options: ApiOptions = {},
) {
  return requestJson<ConversationTurnStatusResponse>(
    `learning-sessions/${encodeURIComponent(sessionId)}/path-nodes/${encodeURIComponent(nodeId)}/conversation/turns/${encodeURIComponent(turnId)}/stop`,
    {
      method: 'POST',
      signal: options.signal,
    },
    '停止生成失败',
  );
}

export function buildConversationTurnEventsUrl(eventsUrl: string) {
  return joinApiPath(getConfiguredApiBaseUrl(), eventsUrl.replace(/^\/api\/v1\/?/, ''));
}

export function completeLearning(
  sessionId: string,
  body: LearningCompletionRequest,
  options: ApiOptions = {},
) {
  return requestJson<LearningCompletionResponse>(
    `learning-sessions/${encodeURIComponent(sessionId)}/learning-completions`,
    {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body),
      signal: options.signal,
    },
    '完成学习失败',
  );
}

// ---------------------------------------------------------------------------
// Material Study API
// ---------------------------------------------------------------------------

export function createMaterial(studentId: string, body: MaterialCreateRequest, options: ApiOptions = {}) {
  return requestJson<MaterialListItem>(
    `students/${encodeURIComponent(studentId)}/materials`,
    { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body), signal: options.signal },
    '上传材料失败',
  );
}

export function listMaterials(studentId: string, options: ApiOptions = {}) {
  return requestJson<MaterialListResponse>(
    `students/${encodeURIComponent(studentId)}/materials`,
    { signal: options.signal },
    '获取材料列表失败',
  );
}

export function deleteMaterial(studentId: string, materialId: string, options: ApiOptions = {}) {
  return requestJson<{ status: string } | null>(
    `students/${encodeURIComponent(studentId)}/materials/${encodeURIComponent(materialId)}`,
    { method: 'DELETE', signal: options.signal },
    '删除材料失败',
  );
}

export function getMaterialSession(sessionId: string, options: ApiOptions = {}) {
  return requestJson<MaterialSessionView>(
    `learning-sessions/${encodeURIComponent(sessionId)}/material-session`,
    { signal: options.signal },
    '获取资料研读空间失败',
  );
}

export function activateMaterial(sessionId: string, body: ActivateRequest, options: ApiOptions = {}) {
  return requestJson<MaterialSessionView>(
    `learning-sessions/${encodeURIComponent(sessionId)}/material-session/activate`,
    { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body), signal: options.signal },
    '激活材料失败',
  );
}

export function closeMaterialSession(sessionId: string, options: ApiOptions = {}) {
  return requestJson<MaterialSessionView>(
    `learning-sessions/${encodeURIComponent(sessionId)}/material-session/close`,
    { method: 'POST', signal: options.signal },
    '关闭资料研读空间失败',
  );
}

export function askMaterialQuestion(sessionId: string, body: QuestionRequest, options: ApiOptions = {}) {
  return requestJson<MaterialQuestionResponse>(
    `learning-sessions/${encodeURIComponent(sessionId)}/material-session/questions`,
    { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body), signal: options.signal },
    '提问失败',
  );
}

export function fetchMaterialSuggestedPrompts(sessionId: string, options: ApiOptions = {}) {
  return requestJson<SuggestedPromptsResponse>(
    `learning-sessions/${encodeURIComponent(sessionId)}/material-session/suggested-prompts`,
    { method: 'GET', signal: options.signal },
    '读取材料推荐提问失败',
  );
}

export function generateMaterialSummary(sessionId: string, options: ApiOptions = {}) {
  return requestJson<MaterialSummaryResponse>(
    `learning-sessions/${encodeURIComponent(sessionId)}/material-session/summary`,
    { method: 'POST', signal: options.signal },
    '生成摘要失败',
  );
}

export function getBackflowSignals(sessionId: string, options: ApiOptions = {}) {
  return requestJson<{ candidates: BackflowSignalCandidate[] }>(
    `learning-sessions/${encodeURIComponent(sessionId)}/material-session/backflow-signals`,
    { signal: options.signal },
    '获取回流信号候选失败',
  );
}

export function confirmBackflowSignal(sessionId: string, signalId: string, options: ApiOptions = {}) {
  return requestJson<{ status: string }>(
    `learning-sessions/${encodeURIComponent(sessionId)}/material-session/backflow-signals/${encodeURIComponent(signalId)}/confirm`,
    { method: 'POST', signal: options.signal },
    '确认回流信号失败',
  );
}

// ---------------------------------------------------------------------------
// Path Node API
// ---------------------------------------------------------------------------

import type { NodePracticeResponse, OpenPathNodeResponse, PracticeItemAnswer, PracticeRunResponse, PracticeSubmissionResponse } from '../types';

export function openPathNode(
  sessionId: string,
  nodeId: string,
  options: ApiOptions = {},
) {
  return requestJson<OpenPathNodeResponse>(
    `learning-sessions/${encodeURIComponent(sessionId)}/path-nodes/${encodeURIComponent(nodeId)}/open`,
    { method: 'POST', signal: options.signal },
    '打开学习节点失败',
  );
}

export function getNodePractice(
  sessionId: string,
  nodeId: string,
  options: ApiOptions = {},
) {
  return requestJson<NodePracticeResponse>(
    `learning-sessions/${encodeURIComponent(sessionId)}/path-nodes/${encodeURIComponent(nodeId)}/practice`,
    { method: 'GET', signal: options.signal },
    '读取节点练习失败',
  );
}

export function submitPractice(
  sessionId: string,
  nodeId: string,
  items: PracticeItemAnswer[],
  options: ApiOptions = {},
) {
  return requestJson<PracticeSubmissionResponse>(
    `learning-sessions/${encodeURIComponent(sessionId)}/path-nodes/${encodeURIComponent(nodeId)}/practice-submissions`,
    {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ items }),
      signal: options.signal,
    },
    '提交练习失败',
  );
}

export function fetchPracticeSubmission(
  sessionId: string,
  nodeId: string,
  submissionId: string,
  options: ApiOptions = {},
) {
  return requestJson<PracticeSubmissionResponse>(
    `learning-sessions/${encodeURIComponent(sessionId)}/path-nodes/${encodeURIComponent(nodeId)}/practice-submissions/${encodeURIComponent(submissionId)}`,
    { method: 'GET', signal: options.signal },
    '读取练习结果失败',
  );
}

export function postPracticeRun(
  sessionId: string,
  nodeId: string,
  body: { practiceItemId: string; code: string },
  options: ApiOptions = {},
) {
  return requestJson<PracticeRunResponse>(
    `learning-sessions/${encodeURIComponent(sessionId)}/path-nodes/${encodeURIComponent(nodeId)}/practice-runs`,
    {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body),
      signal: options.signal,
    },
    '运行代码尝试失败',
  );
}
