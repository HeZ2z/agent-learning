import type {
  ResourcePanelData,
} from '../lib/types';
import {
  resourceTypeLabels,
  SourceRefs,
} from './ResourceHelpers';
import { MarkdownText } from './MarkdownText';

type ResourcePanelProps = {
  data: ResourcePanelData;
};

const upcomingGenerators = [
  '错题分析',
  '复习提纲',
  '速记卡片',
  '讲解稿',
  '知识图谱',
  '薄弱点清单',
];

export function ResourcePanel({
  data,
}: ResourcePanelProps) {
  const { resources, generationSource, fallbackReason } = data;
  const generatedResources = resources.filter((resource) =>
    resource.type === 'mistake_analysis',
  );

  return (
    <aside className="flex flex-col gap-2.5 h-full overflow-hidden">
      {/* Header Panel */}
      <div className="p-3.5 border border-slate-200 rounded-card bg-surface shadow-sm shrink-0 flex flex-col gap-1">
        <p className="eyebrow m-0 text-xs text-text-muted">资源生成</p>
        <h3 className="m-0 text-sm font-bold text-text leading-snug">练习与反馈材料</h3>
        {generationSource ? (
          <p className="m-0 text-[10px] text-text-muted">
            来源：
            <span className="font-semibold text-primary">
              {generationSource === 'llm' ? 'LLM 个性化' : '静态资源'}
            </span>
            {fallbackReason ? (
              <span className="text-danger">
                （{fallbackReason === 'llm_generation_failed'
                  ? 'LLM 生成失败，已回退静态资源'
                  : 'LLM 输出不合法，已回退静态资源'}）
              </span>
            ) : null}
          </p>
        ) : null}
      </div>

      {/* Generator Tool Grid */}
      <div className="p-2 border border-slate-200 bg-slate-50/50 rounded-card shrink-0">
        <div className="grid grid-cols-3 gap-1.5" aria-label="即将上线的资源生成类型">
          {upcomingGenerators.map((generator) => (
            <button
              key={generator}
              className="flex flex-col items-center justify-center py-2 px-1 rounded border border-slate-200/60 bg-white/70 text-[10px] font-semibold text-slate-400 opacity-60 text-center select-none cursor-not-allowed"
              type="button"
              disabled
            >
              <span>{generator}</span>
            </button>
          ))}
        </div>
      </div>

      {/* Generated Resources List */}
      {generatedResources.length > 0 ? (
        <div className="flex flex-col gap-2.5 overflow-y-auto pr-1 flex-1 min-h-0">
          {generatedResources.map((resource) => (
            <article
              key={resource.resourceItemId}
              className="p-3.5 border border-slate-200 rounded-card bg-surface shadow-sm flex flex-col gap-2.5"
            >
              <div className="flex flex-col gap-0.5 border-b border-slate-100 pb-2">
                <span className="eyebrow m-0 text-xs text-text-muted font-mono">
                  {resourceTypeLabels[resource.type] ?? resource.type}
                </span>
                <span className="text-xs font-bold text-text">
                  {resource.title}
                </span>
              </div>
              <div className="text-xs text-text-muted leading-relaxed flex flex-col gap-2">
                {resource.summary ? (
                  <MarkdownText text={resource.summary} />
                ) : null}
                {resource.errorModes && resource.errorModes.length > 0 ? (
                  <section className="bg-red-50/40 border border-red-100/50 p-2.5 rounded-card" aria-label="错误模式">
                    <h5 className="m-0 mb-1 font-bold text-danger text-[11px]">错误模式</h5>
                    <ul className="m-0 pl-4 list-disc flex flex-col gap-0.5">
                      {resource.errorModes.map((mode) => (
                        <li key={mode}>{mode}</li>
                      ))}
                    </ul>
                  </section>
                ) : null}
                {resource.suggestions ? (
                  <div className="bg-primary-soft/10 border border-primary-soft/30 p-2.5 rounded-card text-text mt-1">
                    <h5 className="m-0 mb-1 font-bold text-primary text-[11px]">复习建议</h5>
                    <MarkdownText text={resource.suggestions} />
                  </div>
                ) : null}

                <SourceRefs sourceRefs={resource.sourceRefs} />
              </div>
            </article>
          ))}
        </div>
      ) : (
        <div className="flex-1 border border-slate-200 border-dashed rounded-card bg-surface/50 flex flex-col items-center justify-center p-6 text-center text-xs text-slate-400 gap-1.5" role="status">
          <p className="font-bold m-0 text-slate-500">练习后生成</p>
          <span className="leading-relaxed px-2">完成练习后，这里会生成错题分析、复习提纲和补强材料。</span>
        </div>
      )}
    </aside>
  );
}
