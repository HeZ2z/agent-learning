import type {
  GovernanceStatus,
  RevisionDecision,
  CriticPerspective,
  CouncilTriggerCode,
  LearningPackFallbackReason,
  LearningPackGenerationSource,
  ProfilingProvider,
} from './types';

export const profilingProviderLabels: Record<ProfilingProvider, string> = {
  rule_based: '规则画像',
  llm: '模型画像',
  llm_fallback_rule_based: '模型降级为规则画像',
};

export const generationSourceLabels: Record<
  LearningPackGenerationSource,
  string
> = {
  static: '静态资源',
  llm: 'LLM 个性化',
};

export function formatFallbackReason(
  reason: LearningPackFallbackReason,
): string {
  if (reason === 'llm_generation_failed') return '已切换到内置资源';
  return 'LLM 输出不合法，已回退静态资源';
}

export const sessionStateLabels: Record<string, string> = {
  IDLE: '待建档',
  PROFILING: '建档中',
  DIAGNOSING: '诊断中',
  PATH_PLANNING: '路径规划中',
  RESOURCE_GENERATING: '资源生成中',
  AWAITING_FEEDBACK: '待完成反馈',
  UPDATING_PROFILE: '画像更新中',
};

// ---------------------------------------------------------------------------
// Governance labels — 治理审阅
// ---------------------------------------------------------------------------

export const governanceStatusLabels: Record<GovernanceStatus, string> = {
  draft: '草稿',
  review_pending: '质量审阅中',
  revision_required: '待修订',
  council_pending: '方案协商中',
  active: '审阅通过',
  critic_unavailable: '审阅暂不可用',
  governance_blocked: '审阅阻断',
};

export const failureLevelLabels: Record<string, string> = {
  minor: '轻微',
  moderate: '中等',
  critical: '严重',
};

export const revisionDecisionLabels: Record<RevisionDecision, string> = {
  pass: '审阅通过',
  owner_revision: '需修订',
  partial_regenerate: '需局部重生成',
  needs_council: '需方案协商',
  block: '阻断发布',
};

export const criticPerspectiveLabels: Record<CriticPerspective, string> = {
  fact_consistency: '事实与知识节点一致性',
  resource_usability: '资源类型与备考可用性',
};

export const councilTriggerLabels: Record<CouncilTriggerCode, string> = {
  critic_conclusion_conflict: '审阅结论冲突',
  critic_low_confidence: '审阅置信度不足',
};

export const governanceTimelineLabels: Record<string, string> = {
  review_created: '审阅已创建',
  critic_task_created: 'Critic 审阅已启动',
  critic_task_completed: 'Critic 审阅已完成',
  council_task_created: 'Council 协商已启动',
  council_task_completed: 'Council 协商已完成',
  review_completed: '审阅已结束',
};
