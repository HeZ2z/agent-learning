"use client";

import { lazy, Suspense, useState } from "react";
import { Maximize2 } from "lucide-react";
import type {
  ResourceStudioItem,
  ResourceStudioVersion,
  StudioCitation,
  KnowledgeStructureContent,
  ConceptExplanationContent,
  ConceptExplanationCitationRef,
  ResourceStudioVersionFeedbackCreate,
} from "../lib/types";
import { submitResourceStudioVersionFeedback } from "../lib/api/resourceStudio";
import { GovernancePanel } from "../features/governance/GovernancePanel";
import { Button } from "./ui";

const LazyKnowledgeGraph = lazy(
  () => import("./KnowledgeStructureGraph"),
);

interface ResourceStudioVersionViewProps {
  item: ResourceStudioItem;
  version?: ResourceStudioVersion;
  sessionId: string;
  nodeId: string;
  onCitationClick?: (citation: StudioCitation) => void;
  onExplainNode?: (node: { id: string; kind: string; label: string }) => void;
  isGenerating?: boolean;
  onOpenFullscreen?: (content: KnowledgeStructureContent) => void;
}

export function ResourceStudioVersionView({
  item,
  version: providedVersion,
  sessionId,
  nodeId,
  onCitationClick,
  onExplainNode,
  isGenerating = false,
  onOpenFullscreen,
}: ResourceStudioVersionViewProps) {
  const version = providedVersion ?? item.currentVersion;
  const [feedbackHelpfulness, setFeedbackHelpfulness] = useState<string | null>(null);
  const [feedbackDifficulty, setFeedbackDifficulty] = useState<string | null>(null);
  const [feedbackComment, setFeedbackComment] = useState("");
  const [feedbackSubmitted, setFeedbackSubmitted] = useState(false);
  const [feedbackSaving, setFeedbackSaving] = useState(false);
  const [feedbackError, setFeedbackError] = useState<string | null>(null);

  async function handleSubmitFeedback() {
    if (!version) return;
    if (feedbackSaving) return;
    setFeedbackSaving(true);
    setFeedbackError(null);
    const body: ResourceStudioVersionFeedbackCreate = {
      helpfulness: feedbackHelpfulness,
      perceivedDifficulty: feedbackDifficulty,
      qualityIssues: [],
      comment: feedbackComment.trim() || null,
    };
    const result = await submitResourceStudioVersionFeedback(
      sessionId,
      nodeId,
      version.type,
      version.versionId,
      body,
    );
    if (result.error) {
      setFeedbackError(result.error.message);
    } else {
      setFeedbackSubmitted(true);
    }
    setFeedbackSaving(false);
  }

  if (!version) return null;

  const isKnowledgeStructure = version.type === "knowledge_structure";
  // Baseline/synthetic knowledge_structure versions are exposed when no real
  // resource version exists yet. They can have generationSource="deterministic",
  // so use the item projection state rather than generationSource alone.
  const isBaselineSynthetic = isKnowledgeStructure && item.status === "not_generated" && item.versionCount === 0;

  // Governance review only applies to versions created through the agent runtime
  // pipeline (generationSource='agent_runtime'). Deterministic baseline, LLM, and
  // code_evidence resources skip governance to avoid requesting non-existent reviews.
  const isGovernanceEligible =
    version.generationSource === "agent_runtime" || version.agentRunId != null;

  return (
    <section className="px-6 py-4 shrink-0 flex flex-col gap-3">
      <div className="flex items-start justify-between gap-3">
        <div>
          <p className="eyebrow m-0 text-xs text-text-muted">已生成资源</p>
          <h3 className="m-0 text-sm font-bold text-text leading-snug">{version.title}</h3>
          <div className="flex items-center gap-2 mt-1 flex-wrap">
            {version.generationSource && (
              <span className="text-[10px] px-1.5 py-0.5 rounded-pill bg-slate-100 text-text-muted font-semibold">
                {version.generationSource === "llm"
                  ? "AI 生成"
                  : version.generationSource === "deterministic"
                    ? "系统生成"
                    : "练习证据"}
              </span>
            )}
          </div>
        </div>
        {isKnowledgeStructure && onOpenFullscreen && (
          <button
            className="flex h-8 w-8 shrink-0 items-center justify-center rounded-lg border border-slate-200 bg-white text-slate-500 hover:border-slate-300 hover:text-slate-700 hover:bg-slate-50 transition-colors"
            onClick={() => onOpenFullscreen(version.content as unknown as KnowledgeStructureContent)}
            aria-label="全屏查看知识结构"
            type="button"
          >
            <Maximize2 size={14} />
          </button>
        )}
      </div>

      <div className="flex flex-col gap-2.5">
        {renderVersionContent(version, onExplainNode, isGenerating)}
      </div>

      {version.citations && version.citations.length > 0 && (
        <div className="flex flex-col gap-2">
          <div className="flex items-center justify-between gap-3">
            <h4 className="m-0 text-xs font-bold text-text">来源引用</h4>
            <span className="text-[10px] text-text-muted font-semibold">{version.citations.length} 条</span>
          </div>
          <div className="flex flex-col gap-1.5">
            {version.citations.map((c: StudioCitation) => (
              <button
                key={c.citationId}
                onClick={() => onCitationClick?.(c)}
                className="w-full text-left text-xs p-2 bg-slate-50 hover:bg-white border border-slate-100 hover:border-primary/40 transition-colors"
                type="button"
              >
                <span className="font-bold text-text">{c.label}</span>
                <span className="text-text-muted ml-1">-</span>
                <span className="text-text-muted ml-1 line-clamp-1">{c.snippet}</span>
              </button>
            ))}
          </div>
        </div>
      )}

      {/* ── Governance review status ── */}
      {isGovernanceEligible ? (
        <GovernancePanel
          resourceVersionId={version.versionId}
          visibility="student"
        />
      ) : (
        <div className="flex items-center gap-2 rounded-lg border border-slate-100 bg-slate-50/60 px-3 py-2 text-[10px] text-text-muted">
          <span className="font-semibold">该资源不参与治理审阅</span>
        </div>
      )}

      {/* ── Version-level feedback ── */}
      {!isBaselineSynthetic && (
        <div className="border-t border-slate-100 pt-3 mt-1">
          <h4 className="m-0 text-xs font-bold text-text mb-2">资源反馈</h4>
          {feedbackSubmitted ? (
            <p className="m-0 text-[10px] text-emerald-600">感谢你的反馈。</p>
          ) : (
            <div className="flex flex-col gap-2.5">
              <div className="flex items-center gap-2">
                <span className="text-[10px] text-text-muted font-semibold shrink-0">有用程度</span>
                <div className="flex gap-1">
                  {["helpful", "not_helpful"].map((value) => (
                    <button
                      key={value}
                      type="button"
                      className={`text-[10px] px-2 py-1 rounded-pill border transition ${
                        feedbackHelpfulness === value
                          ? "bg-primary text-white border-primary"
                          : "bg-white text-text-muted border-slate-200 hover:border-primary/40"
                      }`}
                      onClick={() => setFeedbackHelpfulness(value === feedbackHelpfulness ? null : value)}
                    >
                      {value === "helpful" ? "有帮助" : "没帮助"}
                    </button>
                  ))}
                </div>
              </div>
              <div className="flex items-center gap-2">
                <span className="text-[10px] text-text-muted font-semibold shrink-0">体感难度</span>
                <div className="flex gap-1">
                  {["too_easy", "appropriate", "too_hard"].map((value) => (
                    <button
                      key={value}
                      type="button"
                      className={`text-[10px] px-2 py-1 rounded-pill border transition ${
                        feedbackDifficulty === value
                          ? "bg-primary text-white border-primary"
                          : "bg-white text-text-muted border-slate-200 hover:border-primary/40"
                      }`}
                      onClick={() => setFeedbackDifficulty(value === feedbackDifficulty ? null : value)}
                    >
                      {value === "too_easy" ? "太简单" : value === "appropriate" ? "适中" : "太难"}
                    </button>
                  ))}
                </div>
              </div>
              <textarea
                className="min-h-[60px] p-2 border border-slate-200 rounded-btn text-[10px] bg-slate-50 focus:bg-white focus:border-primary focus:outline-none placeholder-slate-400 resize-y leading-relaxed"
                value={feedbackComment}
                maxLength={1000}
                onChange={(e) => setFeedbackComment(e.target.value)}
                placeholder="简短备注（可选）"
              />
              {feedbackError && (
                <p className="m-0 text-[10px] text-red-600">{feedbackError}</p>
              )}
              <div className="flex justify-end">
                <Button
                  className="px-3 py-1 text-[10px]"
                  size="sm"
                  type="button"
                  disabled={feedbackSaving || (!feedbackHelpfulness && !feedbackDifficulty && !feedbackComment.trim())}
                  onClick={() => void handleSubmitFeedback()}
                >
                  {feedbackSaving ? "提交中..." : "提交反馈"}
                </Button>
              </div>
            </div>
          )}
        </div>
      )}
    </section>
  );
}

function renderVersionContent(
  version: ResourceStudioVersion,
  onExplainNode?: (node: { id: string; kind: string; label: string }) => void,
  isGenerating?: boolean,
) {
  const content = version.content;
  if (!content) return <div className="text-xs text-text-muted">暂无内容</div>;

  switch (version.type) {
    case "review_outline":
      return renderReviewOutline(content);
    case "flash_cards":
      return renderFlashCards(content);
    case "weakness_list":
      return renderWeaknessList(content);
    case "mistake_analysis":
      return renderMistakeAnalysis(content);
    case "knowledge_structure":
      return renderKnowledgeStructure(
        content as unknown as KnowledgeStructureContent,
        onExplainNode,
        isGenerating,
      );
    case "concept_explanation":
      return renderConceptExplanation(content as unknown as ConceptExplanationContent);
    default:
      return (
        <pre className="text-xs text-text-muted whitespace-pre-wrap m-0">
          {JSON.stringify(content, null, 2)}
        </pre>
      );
  }
}

function renderReviewOutline(content: Record<string, unknown>) {
  const sections = content.sections as
    | Array<{ heading: string; body: string }>
    | undefined;
  if (!sections?.length) return null;
  return (
    <div className="flex flex-col gap-2">
      {sections.map(
        (s: { heading: string; body: string }, i: number) => (
          <div key={i} className="border border-slate-100 bg-white rounded p-3">
            <div className="text-xs font-bold text-text">{s.heading}</div>
            <div className="text-xs text-text-muted leading-relaxed mt-1">{s.body}</div>
          </div>
        ),
      )}
    </div>
  );
}

function renderFlashCards(content: Record<string, unknown>) {
  const cards = content.cards as
    | Array<{ front: string; back: string }>
    | undefined;
  if (!cards?.length) return null;
  return (
    <div className="flex flex-col gap-2">
      {cards.map(
        (card: { front: string; back: string }, i: number) => (
          <div key={i} className="rounded border border-slate-100 bg-white p-3">
            <div className="text-xs font-bold text-text">
              Q: {card.front}
            </div>
            <div className="text-xs text-text-muted leading-relaxed mt-2 pt-2 border-t border-slate-100">
              A: {card.back}
            </div>
          </div>
        ),
      )}
    </div>
  );
}

function renderWeaknessList(content: Record<string, unknown>) {
  const weaknesses = (content.weaknessPoints ?? content.weaknesses) as
    | Array<{ point: string; severity?: string; suggestion: string; knowledgeTags?: string[]; patternTags?: string[] }>
    | undefined;
  if (!weaknesses?.length) return null;
  return (
    <div className="flex flex-col gap-2">
      {weaknesses.map(
        (w: { point: string; severity?: string; suggestion: string; knowledgeTags?: string[]; patternTags?: string[] }, i: number) => (
          <div key={i} className="rounded bg-white border border-slate-100 p-3">
            <div className="flex items-center gap-2">
              <div className="text-xs font-bold text-text">{w.point}</div>
              {w.severity && (
                <span className={`text-[10px] px-1.5 py-0.5 rounded-pill font-semibold ${
                  w.severity === 'high' ? 'bg-red-100 text-red-700' :
                  w.severity === 'medium' ? 'bg-amber-100 text-amber-700' :
                  'bg-emerald-100 text-emerald-700'
                }`}>{w.severity}</span>
              )}
            </div>
            {w.knowledgeTags && w.knowledgeTags.length > 0 && (
              <div className="flex flex-wrap gap-1 mt-1.5">
                {w.knowledgeTags.map((tag) => (
                  <span key={tag} className="text-[9px] px-1.5 py-0.5 rounded bg-blue-50 text-blue-600 font-mono leading-none">
                    {tag.replace(/^KB\//, "")}
                  </span>
                ))}
                {w.patternTags && w.patternTags.length > 0 && w.patternTags.map((tag) => (
                  <span key={tag} className="text-[9px] px-1.5 py-0.5 rounded bg-violet-50 text-violet-600 font-mono leading-none">
                    {tag.replace(/^PATTERN\//, "")}
                  </span>
                ))}
              </div>
            )}
            <div className="text-xs text-text-muted leading-relaxed mt-1">{w.suggestion}</div>
          </div>
        ),
      )}
    </div>
  );
}

function renderConceptExplanation(content: ConceptExplanationContent) {
  const keyPoints = content.keyPoints ?? content.key_points ?? [];
  const commonMisconceptions =
    content.commonMisconceptions ?? content.common_misconceptions ?? [];
  const nextStep = content.nextStep ?? content.next_step;
  const citations = content.citations ?? [];

  return (
    <div className="flex flex-col gap-2">
      {(content.title || content.summary || content.explanation) && (
        <div className="rounded bg-white border border-slate-100 p-3">
          {content.title ? (
            <div className="text-xs font-bold text-text">{content.title}</div>
          ) : null}
          {content.summary ? (
            <div className="text-xs text-text-muted leading-relaxed mt-1">{content.summary}</div>
          ) : null}
          {content.explanation ? (
            <div className="text-xs text-text leading-relaxed mt-2 pt-2 border-t border-slate-100 whitespace-pre-wrap">
              {content.explanation}
            </div>
          ) : null}
        </div>
      )}

      {keyPoints.length > 0 ? (
        <ContentList title="关键要点" items={keyPoints} />
      ) : null}

      {content.example ? (
        <div className="rounded bg-white border border-slate-100 p-3">
          <div className="text-xs font-bold text-text mb-1">例子</div>
          <div className="text-xs text-text-muted leading-relaxed whitespace-pre-wrap">
            {content.example}
          </div>
        </div>
      ) : null}

      {commonMisconceptions.length > 0 ? (
        <ContentList title="常见误区" items={commonMisconceptions} />
      ) : null}

      {nextStep ? (
        <div className="rounded bg-white border border-slate-100 p-3">
          <div className="text-xs font-bold text-text mb-1">下一步</div>
          <div className="text-xs text-text-muted leading-relaxed">{nextStep}</div>
        </div>
      ) : null}

      {citations.length > 0 ? (
        <div className="rounded bg-white border border-slate-100 p-3">
          <div className="text-xs font-bold text-text mb-1">内容引用</div>
          <div className="flex flex-col gap-1.5">
            {citations.map((citation: ConceptExplanationCitationRef, index: number) => (
              <div
                key={citation.citationId ?? citation.sourceRef ?? index}
                className="text-xs text-text-muted leading-relaxed"
              >
                <span className="font-semibold text-text">
                  {citation.label ?? citation.sourceRef ?? `引用 ${index + 1}`}
                </span>
                {citation.snippet ? <span className="ml-1">{citation.snippet}</span> : null}
              </div>
            ))}
          </div>
        </div>
      ) : null}
    </div>
  );
}

function ContentList({
  title,
  items,
}: {
  title: string;
  items: string[];
}) {
  return (
    <div className="rounded bg-white border border-slate-100 p-3">
      <div className="text-xs font-bold text-text mb-1">{title}</div>
      <ul className="text-xs text-text-muted leading-relaxed space-y-1 list-disc list-inside m-0 p-0">
        {items.map((item: string, index: number) => (
          <li key={index}>{item}</li>
        ))}
      </ul>
    </div>
  );
}

function renderMistakeAnalysis(content: Record<string, unknown>) {
  const errorModes = content.errorModes as
    | Array<{ pattern: string; explanation: string; correction: string }>
    | undefined;
  const suggestions = content.suggestions as string[] | undefined;
  return (
    <div className="flex flex-col gap-2">
      {errorModes?.map(
        (em: { pattern: string; explanation: string; correction: string }, i: number) => (
          <div key={i} className="rounded bg-white border border-slate-100 p-3">
            <div className="text-xs font-bold text-text">{em.pattern}</div>
            <div className="text-xs text-text-muted leading-relaxed mt-1">{em.explanation}</div>
            <div className="text-xs text-text leading-relaxed mt-2 pt-2 border-t border-slate-100">{em.correction}</div>
          </div>
        ),
      )}
      {suggestions?.length && (
        <div className="rounded bg-white border border-slate-100 p-3">
          <div className="text-xs font-bold text-text mb-1">改进建议</div>
          <ul className="text-xs text-text-muted leading-relaxed space-y-1 list-disc list-inside m-0 p-0">
            {suggestions.map((s: string, i: number) => (
              <li key={i}>{s}</li>
            ))}
          </ul>
        </div>
      )}
    </div>
  );
}

// ---------------------------------------------------------------------------
// Knowledge Structure — lazy-loaded React Flow graph
// ---------------------------------------------------------------------------

function KnowledgeGraphFallback() {
  return (
    <div
      className="knowledge-structure-graph flex items-center justify-center"
      style={{ width: "100%", height: 304 }}
    >
      <div
        style={{
          width: 80,
          height: 8,
          borderRadius: 4,
          background: "var(--color-border)",
          opacity: 0.6,
        }}
      />
    </div>
  );
}

function renderKnowledgeStructure(
  ks: KnowledgeStructureContent,
  onExplainNode?: (node: { id: string; kind: string; label: string }) => void,
  isGenerating?: boolean,
) {
  return (
    <Suspense fallback={<KnowledgeGraphFallback />}>
      <LazyKnowledgeGraph
        content={ks}
        mode="inline"
        onExplainNode={onExplainNode}
        isGenerating={isGenerating}
      />
    </Suspense>
  );
}
