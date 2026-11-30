/**
 * Governance API adapter — 治理审阅读取接口
 *
 * 生产和开发环境默认均走真实 API。fixture 仅用于演示/测试，
 * 必须通过 VITE_GOVERNANCE_FIXTURE=true 显式开启。
 *
 * @see docs/plan/critic-council-governance-impl-plan.md §11
 */

import { requestJson } from './request';
import type {
  ApiResult,
  CriticFinding,
  CriticReviewResult,
  CouncilDecision,
  CouncilDecisionValue,
  CouncilTriggerCode,
  GovernanceReview,
  GovernanceReviewRead,
  GovernanceResourceVersionRead,
  GovernanceReviewTimeline,
  GovernanceStateResponse,
  GovernanceTimelineEvent,
} from '../types';

// ── Fixture seam ────────────────────────────────────────────────────
// 仅当 VITE_GOVERNANCE_FIXTURE 严格等于 "true" 时启用 fixture；
// 所有其他值（含未设置）均走真实 API。
const FIXTURE_ENABLED =
  import.meta.env.VITE_GOVERNANCE_FIXTURE === 'true';

// ── Adapter functions ──────────────────────────────────────────────

/**
 * 从后端 findings dict 映射为 CriticFinding[]。
 *
 * 后端 findings 结构为：
 * {
 *   "critics": {
 *     "fact_consistency": { perspective, hardConstraintResult, confidence, findings: [...], ... },
 *     "resource_usability": { ... }
 *   }
 * }
 *
 * 同时返回扁平化的 findings 列表和逐视角的 CriticReviewResult[]。
 */
function adaptFindingsAndCriticReviews(raw: Record<string, unknown> | null): {
  findings: CriticFinding[];
  criticReviews: CriticReviewResult[];
} {
  if (!raw) return { findings: [], criticReviews: [] };

  const flatFindings: CriticFinding[] = [];
  const criticReviews: CriticReviewResult[] = [];

  // 提取 critics 子字典中的逐视角审阅结果
  const critics = raw.critics as Record<string, unknown> | undefined;
  if (critics && typeof critics === 'object') {
    for (const [perspective, criticData] of Object.entries(critics)) {
      if (!criticData || typeof criticData !== 'object') continue;
      const cr = criticData as Record<string, unknown>;

      // 提取该视角的 findings
      const rawFindings = cr.findings;
      const perspectiveFindings: CriticFinding[] = [];
      if (Array.isArray(rawFindings)) {
        for (const f of rawFindings) {
          if (
            f && typeof f === 'object' &&
            'category' in f && 'severity' in f && 'message' in f
          ) {
            const finding: CriticFinding = {
              category: String(f.category),
              severity: f.severity as CriticFinding['severity'],
              message: String(f.message),
            };
            perspectiveFindings.push(finding);
            flatFindings.push(finding);
          }
        }
      }

      criticReviews.push({
        perspective: perspective as CriticReviewResult['perspective'],
        hardConstraintResult:
          (cr.hardConstraintResult as CriticReviewResult['hardConstraintResult']) ?? 'passed',
        factAccuracy:
          (cr.factAccuracy as CriticReviewResult['factAccuracy']) ?? 'passed',
        resourceQuality:
          (cr.resourceQuality as CriticReviewResult['resourceQuality']) ?? 'passed',
        studentFit:
          (cr.studentFit as CriticReviewResult['studentFit']) ?? 'passed',
        confidence: typeof cr.confidence === 'number' ? cr.confidence : 0,
        findings: perspectiveFindings,
        failureLevel:
          (cr.failureLevel as CriticReviewResult['failureLevel']) ?? null,
        revisionDecision:
          (cr.revisionDecision as CriticReviewResult['revisionDecision']) ?? 'pass',
        needsCouncil: Boolean(cr.needsCouncil),
      });
    }
  }

  // 兼容旧格式：直接遍历 values 中的数组
  if (criticReviews.length === 0) {
    for (const value of Object.values(raw)) {
      if (Array.isArray(value)) {
        for (const item of value) {
          if (
            item && typeof item === 'object' &&
            'category' in item && 'severity' in item && 'message' in item
          ) {
            flatFindings.push({
              category: String(item.category),
              severity: item.severity as CriticFinding['severity'],
              message: String(item.message),
            });
          }
        }
      }
    }
  }

  return { findings: flatFindings, criticReviews };
}

/**
 * 从后端 councilDecision dict 映射为 CouncilDecision | null。
 *
 * 后端 council_decision 结构为：
 * {
 *   "decision": "pass" | "owner_revision" | "partial_regenerate" | "block",
 *   "confidence": 0.9,
 *   "triggerCode": "..." | null,
 *   "reasonSummary": "..." | null
 * }
 */
function adaptCouncilDecision(
  raw: Record<string, unknown> | null,
): CouncilDecision | null {
  if (!raw) return null;

  const rawDecision = String(raw.decision ?? 'pass');
  // 映射后端可能返回的所有合法值到前端 CouncilDecisionValue
  const validDecisions = new Set<string>(['pass', 'owner_revision', 'partial_regenerate', 'block']);
  const decision: CouncilDecisionValue = validDecisions.has(rawDecision)
    ? (rawDecision as CouncilDecisionValue)
    : 'pass';

  // triggerCode 可能不在 dict 中（直接由 critic 冲突触发时）
  const triggerCode = raw.triggerCode != null
    ? (String(raw.triggerCode) as CouncilTriggerCode)
    : 'critic_conclusion_conflict';

  return {
    decision,
    triggerCode,
    reasonSummary: String(raw.reasonSummary ?? raw.reason ?? ''),
    confidence: typeof raw.confidence === 'number' ? raw.confidence : 0,
  };
}

/** 适配后端 GovernanceReviewRead → UI GovernanceReview */
function adaptReview(raw: GovernanceReviewRead): GovernanceReview {
  const { findings, criticReviews } = adaptFindingsAndCriticReviews(raw.findings);
  return {
    reviewId: raw.reviewId,
    resourceVersionId: raw.resourceVersionId,
    agentRunId: raw.agentRunId,
    councilTaskId: raw.councilTaskId ?? null,
    attempt: raw.attempt,
    status: raw.status,
    failureLevel: raw.failureLevel,
    revisionDecision: raw.revisionDecision,
    reviewedContentHash: raw.reviewedContentHash,
    findings,
    criticReviews,
    councilDecision: adaptCouncilDecision(raw.councilDecision),
    createdAt: raw.createdAt,
    completedAt: raw.completedAt,
  };
}

// ── Real API paths (§11.1) ─────────────────────────────────────────

/** GET /agent-team/governance/resource-versions/{version_id} */
export async function fetchGovernanceState(
  versionId: string,
): Promise<ApiResult<GovernanceStateResponse>> {
  if (FIXTURE_ENABLED) {
    return Promise.resolve({
      data: fixtureGovernanceState(versionId),
      error: null,
    });
  }

  // 1. Fetch version state
  const versionResult = await requestJson<GovernanceResourceVersionRead>(
    `agent-team/governance/resource-versions/${encodeURIComponent(versionId)}`,
    { method: 'GET' },
    '获取治理状态失败',
  );
  if (versionResult.error || !versionResult.data) {
    return versionResult as ApiResult<GovernanceStateResponse>;
  }

  const raw = versionResult.data;
  let timeline: GovernanceTimelineEvent[] = [];

  // 2. Fetch timeline if review exists
  if (raw.latestReview) {
    const timelineResult = await requestJson<GovernanceReviewTimeline>(
      `agent-team/governance/reviews/${encodeURIComponent(raw.latestReview.reviewId)}/timeline`,
      { method: 'GET' },
      '获取治理时间线失败',
    );
    if (timelineResult.data) {
      timeline = timelineResult.data.events;
    }
  }

  return {
    data: {
      versionId: raw.versionId,
      resourceType: raw.resourceType,
      version: raw.version,
      generationStatus: raw.generationStatus,
      governanceStatus: raw.governanceStatus,
      revisionNumber: raw.revisionNumber,
      parentVersionId: raw.parentVersionId,
      contentHash: raw.contentHash,
      title: raw.title,
      latestReview: raw.latestReview ? adaptReview(raw.latestReview) : null,
      timeline,
      createdAt: raw.createdAt,
    },
    error: null,
  };
}

/** GET /agent-team/governance/reviews/{review_id} */
export function fetchGovernanceReview(
  reviewId: string,
): Promise<ApiResult<GovernanceReview>> {
  if (FIXTURE_ENABLED) {
    return Promise.resolve({
      data: fixtureGovernanceReview(reviewId),
      error: null,
    });
  }
  return requestJson<GovernanceReviewRead>(
    `agent-team/governance/reviews/${encodeURIComponent(reviewId)}`,
    { method: 'GET' },
    '获取审阅记录失败',
  ).then((result) => {
    if (result.error || !result.data) {
      return result as ApiResult<GovernanceReview>;
    }
    return { data: adaptReview(result.data), error: null };
  });
}

/** GET /agent-team/governance/reviews/{review_id}/timeline */
export function fetchGovernanceTimeline(
  reviewId: string,
): Promise<ApiResult<GovernanceTimelineEvent[]>> {
  if (FIXTURE_ENABLED) {
    return Promise.resolve({
      data: fixtureTimeline(reviewId),
      error: null,
    });
  }
  return requestJson<GovernanceReviewTimeline>(
    `agent-team/governance/reviews/${encodeURIComponent(reviewId)}/timeline`,
    { method: 'GET' },
    '获取治理时间线失败',
  ).then((result) => {
    if (result.error || !result.data) {
      return result as ApiResult<GovernanceTimelineEvent[]>;
    }
    return { data: result.data.events, error: null };
  });
}

// ── Fixture data generators ─────────────────────────────────────────
// 真实接口可用后可安全删除此区块。

function fixtureGovernanceState(versionId: string): GovernanceStateResponse {
  return {
    versionId,
    resourceType: 'knowledge_card',
    version: 1,
    generationStatus: 'completed',
    governanceStatus: 'review_pending',
    revisionNumber: 0,
    parentVersionId: null,
    contentHash: null,
    title: '补充讲解卡 — 哈希表',
    latestReview: fixtureGovernanceReview(`review-${versionId}`),
    timeline: fixtureTimeline(`review-${versionId}`),
    createdAt: new Date(Date.now() - 120_000).toISOString(),
  };
}

function fixtureGovernanceReview(reviewId: string): GovernanceReview {
  return {
    reviewId,
    resourceVersionId: 'ver-demo-001',
    agentRunId: 'run-demo-001',
    councilTaskId: null,
    attempt: 1,
    status: 'evaluating',
    failureLevel: null,
    findings: [
      {
        category: '事实准确性',
        severity: 'warning',
        message:
          '讲解中"哈希表最坏时间复杂度"表述不够严谨，建议补充说明摊销分析',
      },
      {
        category: '备考适配',
        severity: 'info',
        message:
          '当前讲解深度适合基础阶段，建议在进阶版补充考研真题对应点',
      },
    ],
    criticReviews: [
      {
        perspective: 'fact_consistency',
        hardConstraintResult: 'passed',
        factAccuracy: 'warning',
        resourceQuality: 'passed',
        studentFit: 'passed',
        confidence: 0.89,
        findings: [
          {
            category: '事实准确性',
            severity: 'warning',
            message: '哈希表最坏时间复杂度表述需补充摊销分析说明',
          },
        ],
        failureLevel: 'minor',
        revisionDecision: 'pass',
        needsCouncil: false,
      },
      {
        perspective: 'resource_usability',
        hardConstraintResult: 'passed',
        factAccuracy: 'passed',
        resourceQuality: 'passed',
        studentFit: 'passed',
        confidence: 0.93,
        findings: [
          {
            category: '备考适配',
            severity: 'info',
            message: '讲解深度适合基础阶段',
          },
        ],
        failureLevel: null,
        revisionDecision: 'pass',
        needsCouncil: false,
      },
    ],
    revisionDecision: 'pass',
    reviewedContentHash: 'sha256:abcdef1234567890',
    councilDecision: null,
    createdAt: new Date(Date.now() - 120_000).toISOString(),
    completedAt: null,
  };
}

function fixtureTimeline(reviewId: string): GovernanceTimelineEvent[] {
  void reviewId; // reserved for future API path binding
  const now = Date.now();
  return [
    {
      eventType: 'review_created',
      agent: 'governance_coordinator',
      action: '创建审阅',
      summary: '第 1 轮治理审阅开始',
      createdAt: new Date(now - 180_000).toISOString(),
    },
    {
      eventType: 'critic_task_created',
      agent: 'critic_agent',
      action: '审阅 (事实一致性)',
      summary: 'Critic 审阅视角: 事实一致性',
      createdAt: new Date(now - 150_000).toISOString(),
    },
    {
      eventType: 'critic_task_created',
      agent: 'critic_agent',
      action: '审阅 (资源可用性)',
      summary: 'Critic 审阅视角: 资源可用性',
      createdAt: new Date(now - 149_000).toISOString(),
    },
    {
      eventType: 'critic_task_completed',
      agent: 'critic_agent',
      action: '审阅完成 (事实一致性)',
      summary: 'Critic 审阅通过',
      createdAt: new Date(now - 90_000).toISOString(),
    },
    {
      eventType: 'critic_task_completed',
      agent: 'critic_agent',
      action: '审阅完成 (资源可用性)',
      summary: 'Critic 审阅通过',
      createdAt: new Date(now - 80_000).toISOString(),
    },
  ];
}
