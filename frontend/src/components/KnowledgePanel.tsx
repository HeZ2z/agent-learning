import { EmptyState } from './EmptyState';
import type { KnowledgePanelData, LearningResourceItem } from '../lib/types';
import {
  resourceTypeLabels,
  SourceRefs,
} from './ResourceHelpers';
import { MarkdownText } from './MarkdownText';

type KnowledgePanelProps = {
  data: KnowledgePanelData;
  resources: LearningResourceItem[];
};

function LearningMaterialCard({ resource }: { resource: LearningResourceItem }) {
  return (
    <article className="flex flex-col gap-2 border-b border-slate-200 px-6 py-4">
      <p className="eyebrow m-0 text-xs text-text-muted">
        {resourceTypeLabels[resource.type] ?? resource.type}
      </p>
      <h4 className="m-0 mb-1 text-sm font-bold text-text leading-snug">{resource.title}</h4>
      {resource.summary ? (
        <div className="text-xs text-text-muted leading-relaxed">
          <MarkdownText text={resource.summary} />
        </div>
      ) : null}
      {resource.body ? (
        <div className="text-xs text-text-muted leading-relaxed">
          <MarkdownText text={resource.body} />
        </div>
      ) : null}

      {resource.focusPoints && resource.focusPoints.length > 0 ? (
        <section className="mt-1 text-xs" aria-label="个性化重点">
          <h5 className="m-0 mb-1 font-bold text-primary">个性化重点</h5>
          <ul className="m-0 pl-4 list-disc text-text-muted flex flex-col gap-0.5">
            {resource.focusPoints.map((point) => (
              <li key={point}>{point}</li>
            ))}
          </ul>
        </section>
      ) : null}
      {resource.questions && resource.questions.length > 0 ? (
        <section className="mt-1 text-xs" aria-label="自检小测">
          <h5 className="m-0 mb-1 font-bold text-teal">自检小测</h5>
          <ol className="m-0 pl-4 list-decimal text-text-muted flex flex-col gap-2">
            {resource.questions.map((question, index) => (
              <li key={index} className="flex flex-col gap-1">
                <p className="m-0 text-text leading-relaxed">
                  <strong>第{index + 1}题：</strong>
                  {question.prompt}
                </p>
                <details className="group border border-slate-100 bg-white/70 p-2 rounded">
                  <summary className="font-semibold text-primary cursor-pointer hover:underline text-[11px] outline-none select-none">查看答案</summary>
                  <p className="m-0 mt-1.5 text-text font-medium">{question.answer}</p>
                  {question.explanation ? (
                    <p className="m-0 mt-1 text-[11px] text-text-muted italic">
                      {question.explanation}
                    </p>
                  ) : null}
                </details>
              </li>
            ))}
          </ol>
        </section>
      ) : null}
      <SourceRefs sourceRefs={resource.sourceRefs} />
    </article>
  );
}

export function KnowledgePanel({ data, resources }: KnowledgePanelProps) {
  const { cards } = data;
  const supplementalMaterials = resources.filter((resource) =>
    resource.type === 'personalized_note' || resource.type === 'practice_quiz',
  );

  if (cards.length === 0 && supplementalMaterials.length === 0) {
    return (
      <aside className="flex h-full min-h-0 flex-col overflow-hidden">
        <div className="shrink-0 border-b border-slate-200 px-6 py-4">
          <p className="eyebrow m-0 text-xs text-text-muted">知识卡片 / 当前知识点</p>
          <h3 className="m-0 text-sm font-bold text-text leading-snug">学习材料</h3>
        </div>
        <EmptyState
          label="暂无学习材料"
          title="暂无学习材料"
          description="当前学习节点暂未生成知识卡片或个性化提示。"
        />
      </aside>
    );
  }

  return (
    <aside className="flex h-full min-h-0 flex-col overflow-hidden">
        <div className="shrink-0 border-b border-slate-200 px-6 py-4">
          <p className="eyebrow m-0 text-xs text-text-muted">知识卡片 / 当前知识点</p>
          <h3 className="m-0 text-sm font-bold text-text leading-snug">学习材料</h3>
        </div>
        <div className="flex min-h-0 flex-1 flex-col overflow-y-auto">
          {cards.map((card) => (
            <article key={card.resourceItemId} className="flex flex-col gap-2 border-b border-slate-200 px-6 py-4">
            <h4 className="m-0 mb-1 text-sm font-bold text-text leading-snug">{card.title}</h4>
            {card.concepts.length > 0 ? (
              <section className="mt-1 text-xs" aria-label="核心概念">
                <h5 className="m-0 mb-1 font-bold text-primary">核心概念</h5>
                <ul className="m-0 pl-4 list-disc text-text-muted flex flex-col gap-0.5">
                  {card.concepts.map((concept) => (
                    <li key={concept}>{concept}</li>
                  ))}
                </ul>
              </section>
            ) : null}
            {card.commonPitfalls.length > 0 ? (
              <section className="mt-1 text-xs" aria-label="常见误区">
                <h5 className="m-0 mb-1 font-bold text-danger">常见误区</h5>
                <ul className="m-0 pl-4 list-disc text-text-muted flex flex-col gap-0.5">
                  {card.commonPitfalls.map((pitfall) => (
                    <li key={pitfall}>{pitfall}</li>
                  ))}
                </ul>
              </section>
            ) : null}
          </article>
        ))}
        {supplementalMaterials.map((resource) => (
          <LearningMaterialCard
            key={resource.resourceItemId}
            resource={resource}
          />
        ))}
      </div>
    </aside>
  );
}
