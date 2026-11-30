"use client";

import { useCallback, useEffect, useState } from "react";
import {
  AlertCircle,
  ChevronRight,
  FileText,
  Layers,
  Lightbulb,
  Loader2,
  MoreVertical,
  Network,
  Pencil,
  Target,
  Trash2,
} from "lucide-react";
import type { LucideIcon } from "lucide-react";
import type {
  ResourceStudioView,
  ResourceStudioItem,
  ResourceStudioResourceType,
  ResourceStudioVersion,
  StudioCitation,
  KnowledgeStructureContent,
} from "../lib/types";
import {
  resourceStudioTypeLabels,
} from "../lib/types";
import {
  buildAgentRunEventsUrl,
  createResourceStudioVersion,
  deleteResourceStudioVersion,
  fetchResourceStudioVersions,
  isAsyncVersionCreateResponse,
  renameResourceStudioVersion,
} from "../lib/api/resourceStudio";
import { ResourceStudioVersionView } from "./ResourceStudioVersionView";
import { Button, eyebrowClass } from "./ui";

interface ResourceStudioPanelProps {
  sessionId: string;
  nodeId: string;
  studioView: ResourceStudioView | null;
  loading: boolean;
  error: string | null;
  onReload: () => Promise<void>;
  onCitationClick?: (citation: StudioCitation) => void;
  onExplainNode?: (node: { id: string; kind: string; label: string }) => void;
  isGenerating?: boolean;
  onOpenKnowledgeFullscreen?: (content: KnowledgeStructureContent) => void;
}

const studioTypeStyles: Record<ResourceStudioResourceType, string> = {
  mistake_analysis: "hover:text-rose-600",
  review_outline: "hover:text-amber-600",
  flash_cards: "hover:text-sky-600",
  weakness_list: "hover:text-emerald-600",
  knowledge_structure: "hover:text-violet-600",
  concept_explanation: "hover:text-indigo-600",
};

const studioTypeIcons: Record<ResourceStudioResourceType, LucideIcon> = {
  mistake_analysis: AlertCircle,
  review_outline: FileText,
  flash_cards: Layers,
  weakness_list: Target,
  knowledge_structure: Network,
  concept_explanation: Lightbulb,
};

const KNOWLEDGE_STRUCTURE_DEFAULT_PROMPT =
  "生成适合图形展示的思维导图，包含当前学习节点的核心概念、前置依赖、后续衔接和相关易混知识点，标注它们之间的学习关系。";

type StudioVersionEntry = ResourceStudioVersion & {
  transientState?: "generating" | "failed";
  transientError?: string | null;
  draftTitle?: string | null;
  draftPrompt?: string | null;
};

export function ResourceStudioPanel({
  sessionId,
  nodeId,
  studioView,
  loading,
  error,
  onReload,
  onCitationClick,
  onExplainNode,
  isGenerating = false,
  onOpenKnowledgeFullscreen,
}: ResourceStudioPanelProps) {
  const [selectedType, setSelectedType] =
    useState<ResourceStudioResourceType | null>(null);
  const [selectedVersion, setSelectedVersion] = useState<ResourceStudioVersion | null>(null);
  const [versions, setVersions] = useState<StudioVersionEntry[]>([]);
  const [transientVersions, setTransientVersions] = useState<StudioVersionEntry[]>([]);
  const [versionsLoading, setVersionsLoading] = useState(false);
  const [generationDraftType, setGenerationDraftType] =
    useState<ResourceStudioResourceType | null>(null);
  const [generationTitle, setGenerationTitle] = useState("");
  const [generationPrompt, setGenerationPrompt] = useState("");
  const [openMenuVersionId, setOpenMenuVersionId] = useState<string | null>(null);
  const [renamingVersion, setRenamingVersion] = useState<ResourceStudioVersion | null>(null);
  const [renameTitle, setRenameTitle] = useState("");
  const [deletingVersion, setDeletingVersion] = useState<ResourceStudioVersion | null>(null);
  const [isMutatingVersion, setIsMutatingVersion] = useState(false);
  const [generating, setGenerating] = useState<ResourceStudioResourceType | null>(null);
  const [agentStageLabel, setAgentStageLabel] = useState<string | null>(null);
  const [actionError, setActionError] = useState<string | null>(null);

  const loadVersions = useCallback(async (view: ResourceStudioView) => {
    setVersionsLoading(true);
    const results = await Promise.all(
      view.items
        .filter((item) => item.versionCount > 0)
        .map((item) => fetchResourceStudioVersions(sessionId, nodeId, item.type, 50, 0)),
    );

    const nextVersions = results
      .flatMap((result) => result.data?.items ?? [])
      .sort((a, b) => Date.parse(b.createdAt) - Date.parse(a.createdAt));
    setVersions(dedupeVersionsById(nextVersions));
    setVersionsLoading(false);
  }, [nodeId, sessionId]);

  const displayVersions: StudioVersionEntry[] = [...transientVersions, ...versions].sort((a, b) => {
    if (a.transientState === "generating" && b.transientState !== "generating") return -1;
    if (b.transientState === "generating" && a.transientState !== "generating") return 1;
    return Date.parse(b.createdAt) - Date.parse(a.createdAt);
  });

  useEffect(() => {
    if (!studioView) {
      setVersions([]);
      setTransientVersions([]);
      return;
    }

    void loadVersions(studioView);
  }, [loadVersions, studioView]);

  useEffect(() => {
    setSelectedType(null);
    setSelectedVersion(null);
    setGenerationDraftType(null);
    setGenerationTitle("");
    setGenerationPrompt("");
    setOpenMenuVersionId(null);
    setRenamingVersion(null);
    setRenameTitle("");
    setDeletingVersion(null);
    setActionError(null);
    setTransientVersions([]);
  }, [nodeId, sessionId]);

  async function handleGenerate(type: ResourceStudioResourceType, title: string, prompt: string) {
    if (transientVersions.some((version) => version.type === type && version.transientState === "generating")) {
      return;
    }
    const placeholderId = `pending-${type}-${Date.now()}`;
    const draftTitle = title.trim();
    const draftPrompt =
      type === "knowledge_structure" && !prompt.trim()
        ? KNOWLEDGE_STRUCTURE_DEFAULT_PROMPT
        : prompt.trim();
    const placeholder = buildTransientVersion({
      id: placeholderId,
      type,
      title: draftTitle,
      prompt: draftPrompt,
      state: "generating",
    });
    setGenerationDraftType(null);
    setGenerationTitle("");
    setGenerationPrompt("");
    setTransientVersions((current) => [
      placeholder,
      ...current.filter((version) => version.type !== type),
    ]);
    setGenerating(type);
    setActionError(null);
    setAgentStageLabel(null);
    try {
      const result = await createResourceStudioVersion(sessionId, nodeId, type, {
        title: draftTitle || null,
        prompt: draftPrompt || null,
      });
      if (result.error) {
        setActionError(result.error.message);
        markTransientVersionFailed(placeholderId, result.error.message);
      } else if (isAsyncVersionCreateResponse(result.data)) {
        await followAgentRun(result.data.eventsUrl);
        clearTransientVersion(placeholderId);
      } else {
        await onReload();
        if (studioView) await loadVersions(studioView);
        clearTransientVersion(placeholderId);
        setSelectedType(type);
        setSelectedVersion(result.data);
      }
    } catch (e) {
      const message = e instanceof Error ? e.message : "生成失败";
      setActionError(message);
      markTransientVersionFailed(placeholderId, message);
    } finally {
      setGenerating(null);
      setAgentStageLabel(null);
    }
  }

  function clearTransientVersion(versionId: string) {
    setTransientVersions((current) => current.filter((version) => version.versionId !== versionId));
  }

  function markTransientVersionFailed(versionId: string, message: string) {
    setTransientVersions((current) =>
      current.map((version) =>
        version.versionId === versionId
          ? {
              ...version,
              status: "failed",
              transientState: "failed",
              transientError: message,
              title: `${resourceStudioTypeLabels[version.type] || version.type}生成失败`,
            }
          : version,
      ),
    );
  }

  async function followAgentRun(eventsUrl: string) {
    setAgentStageLabel("正在理解当前节点");
    await new Promise<void>((resolve, reject) => {
      const eventSource = new EventSource(buildAgentRunEventsUrl(eventsUrl));
      const timeout = window.setTimeout(() => {
        eventSource.close();
        reject(new Error("补充讲解卡生成超时，请稍后刷新资源生成工作台"));
      }, 120000);

      let seenTerminal = false;

      const complete = async () => {
        if (seenTerminal) return;
        seenTerminal = true;
        window.clearTimeout(timeout);
        eventSource.close();
        await refreshStudioAndVersions();
        setSelectedType("concept_explanation");
        resolve();
      };
      const fail = (message: string) => {
        if (seenTerminal) return;
        seenTerminal = true;
        window.clearTimeout(timeout);
        eventSource.close();
        reject(new Error(message));
      };
      const handleStage = (event: MessageEvent) => {
        const payload = parseAgentRunEvent(event);
        if (payload?.visibility !== "student") return;
        if (payload.message) setAgentStageLabel(payload.message);
      };
      ["turn_started", "agent_step_started", "agent_step_completed"].forEach((eventName) => {
        eventSource.addEventListener(eventName, handleStage);
      });
      eventSource.addEventListener("artifact_created", (event) => {
        handleStage(event);
        void complete();
      });
      eventSource.addEventListener("turn_completed", () => {
        void complete();
      });
      eventSource.addEventListener("turn_failed", (event) => {
        const payload = parseAgentRunEvent(event);
        fail(payload?.message ?? "补充讲解卡生成失败，可重试");
      });
      eventSource.addEventListener("turn_stopped", () => {
        fail("补充讲解卡生成已停止，可重试");
      });
      eventSource.onerror = () => {
        // EventSource fires onerror on clean close too; only treat as terminal
        // if we already saw a completion/failure event.
        window.clearTimeout(timeout);
        eventSource.close();
        if (seenTerminal) return;
        // Connection closed without terminal event — poll run status until terminal.
        void pollRunUntilTerminal(eventsUrl).then(
          () => { void refreshStudioAndVersions().then(resolve); },
          (err: Error) => { reject(err); },
        );
      };
    });
  }

  async function pollRunUntilTerminal(eventsUrl: string) {
    // Derive run ID from events URL and poll /agent-runs/{id} for terminal status.
    const match = eventsUrl.match(/agent-runs\/([^/]+)/);
    if (!match) return;
    const runId = match[1];
    const { getAgentRun } = await import("../lib/api/agentRuntime");
    const maxPolls = 30; // ~60s
    for (let i = 0; i < maxPolls; i++) {
      await new Promise((r) => setTimeout(r, 2000));
      const result = await getAgentRun(runId);
      if (result.data) {
        switch (result.data.status) {
          case "completed":
            return;
          case "cancelled":
            throw new Error("补充讲解卡生成已停止，可重试");
          case "failed":
            throw new Error(result.data.failureSummary || "补充讲解卡生成失败，可重试");
          case "expired":
            throw new Error("补充讲解卡生成已过期");
          // pending — continue polling
        }
      }
    }
    throw new Error("Agent run did not reach terminal state; check resource generation workbench");
  }

  async function refreshStudioAndVersions() {
    await onReload();
    if (studioView) await loadVersions(studioView);
  }

  async function handleRenameVersion() {
    if (!renamingVersion) return;
    const title = renameTitle.trim();
    if (!title) return;

    setIsMutatingVersion(true);
    setActionError(null);
    const result = await renameResourceStudioVersion(
      sessionId,
      nodeId,
      renamingVersion.type,
      renamingVersion.versionId,
      { title },
    );
    if (result.error) {
      setActionError(result.error.message);
    } else {
      setVersions((current) =>
        current.map((version) =>
          version.versionId === result.data.versionId ? result.data : version,
        ),
      );
      if (selectedVersion?.versionId === result.data.versionId) {
        setSelectedVersion(result.data);
      }
      setRenamingVersion(null);
      setRenameTitle("");
      await refreshStudioAndVersions();
    }
    setIsMutatingVersion(false);
  }

  async function handleDeleteVersion() {
    if (!deletingVersion) return;

    setIsMutatingVersion(true);
    setActionError(null);
    const result = await deleteResourceStudioVersion(
      sessionId,
      nodeId,
      deletingVersion.type,
      deletingVersion.versionId,
    );
    if (result.error) {
      setActionError(result.error.message);
    } else {
      setVersions((current) =>
        current.filter((version) => version.versionId !== deletingVersion.versionId),
      );
      if (selectedVersion?.versionId === deletingVersion.versionId) {
        setSelectedType(null);
        setSelectedVersion(null);
      }
      setDeletingVersion(null);
      await refreshStudioAndVersions();
    }
    setIsMutatingVersion(false);
  }

  if (loading && !studioView) {
    return (
      <aside className="flex flex-col h-full overflow-y-auto min-h-0">
        <div className="px-6 py-4 border-b border-slate-200 shrink-0 flex flex-col gap-2.5">
          <div className="h-3 bg-slate-100 rounded animate-pulse w-16" />
          <div className="h-4 bg-slate-100 rounded animate-pulse w-28" />
          <div className="grid grid-cols-2 gap-2">
            <div className="h-16 bg-slate-100 rounded animate-pulse" />
            <div className="h-16 bg-slate-100 rounded animate-pulse" />
            <div className="h-16 bg-slate-100 rounded animate-pulse" />
            <div className="h-16 bg-slate-100 rounded animate-pulse" />
          </div>
        </div>
      </aside>
    );
  }

  if (error && !studioView) {
    return (
      <aside className="flex flex-col h-full overflow-y-auto min-h-0">
        <div className="px-6 py-4 border-b border-red-200 bg-red-50 text-red-600 shrink-0 flex flex-col gap-2.5">
          <p className="m-0 text-xs font-semibold">资源工作台加载失败</p>
          <p className="m-0 text-xs leading-relaxed">{error}</p>
          <Button
            className="min-h-[26px] self-start px-2.5 py-1 text-[10px]"
            onClick={() => void onReload()}
            size="sm"
            type="button"
            variant="secondary"
          >
            重试
          </Button>
        </div>
      </aside>
    );
  }

  if (!studioView) return null;

  const selectedItem = selectedType
    ? studioView.items.find((i: ResourceStudioItem) => i.type === selectedType)
    : null;

  // If a specific type is selected, show its version view
  if (selectedItem && selectedVersion) {
    return (
      <aside className="flex flex-col h-full overflow-y-auto min-h-0">
        <div className="px-6 py-3.5 border-b border-slate-200 shrink-0">
          <Button
            onClick={() => setSelectedType(null)}
            className="min-h-[26px] px-2.5 py-1 text-[10px]"
            size="sm"
            type="button"
            variant="secondary"
          >
            返回工作台
          </Button>
        </div>
        <ResourceStudioVersionView
          item={selectedItem}
          version={selectedVersion}
          sessionId={sessionId}
          nodeId={nodeId}
          onCitationClick={onCitationClick}
          onExplainNode={onExplainNode}
          isGenerating={isGenerating}
          onOpenFullscreen={
            selectedVersion.type === "knowledge_structure"
              ? onOpenKnowledgeFullscreen
              : undefined
          }
        />
      </aside>
    );
  }

  // Extract weakness data for lightweight hint in the panel
  const weaknessItem = studioView.items.find((i) => i.type === "weakness_list");
  const hasWeaknessVersion = Boolean(weaknessItem?.currentVersion);

  return (
    <aside className="flex h-full min-h-0 flex-col overflow-y-auto">
      <section className="flex shrink-0 flex-col gap-3 border-b border-slate-200 px-6 py-4">
        <div className="flex items-start justify-between gap-3">
          <div>
            <p className={`${eyebrowClass} text-xs`}>资源生成</p>
            <h4 className="m-0 text-sm font-bold text-text leading-snug">资源生成工作台</h4>
          </div>
          {loading ? (
            <span className="text-[10px] text-text-muted font-semibold">同步中</span>
          ) : null}
        </div>

        {(error || actionError) && (
          <div className="text-xs text-red-600 bg-red-50 border border-red-100 p-2">
            {actionError ?? error}
          </div>
        )}

        {agentStageLabel ? (
          <div className="text-xs text-indigo-700 bg-indigo-50 border border-indigo-100 p-2">
            {agentStageLabel}
          </div>
        ) : null}

        {/* ── 薄弱点 → 专项练习提示 ── */}
        {hasWeaknessVersion && (
          <div className="flex items-center gap-2 border border-emerald-100 bg-emerald-50/50 px-3 py-2">
            <Target className="h-3.5 w-3.5 shrink-0 text-emerald-600" />
            <span className="text-[10px] font-semibold text-emerald-700 leading-snug">
              薄弱点已生成，可在「专项练习」标签页查看补强练习
            </span>
          </div>
        )}

        <div className="grid grid-cols-2 gap-2">
          {studioView.items.map((item: ResourceStudioItem) => {
            const itemGenerating =
              generating === item.type ||
              transientVersions.some(
                (version) => version.type === item.type && version.transientState === "generating",
              );
            return (
              <StudioEntryButton
                key={item.type}
                item={item}
                onGenerate={() => {
                  if (itemGenerating) return;
                  setGenerationDraftType(item.type);
                  setGenerationTitle("");
                  setGenerationPrompt(
                    item.type === "knowledge_structure" ? KNOWLEDGE_STRUCTURE_DEFAULT_PROMPT : "",
                  );
                }}
                generating={itemGenerating}
              />
            );
          })}
        </div>
      </section>

      <section className="flex shrink-0 flex-col gap-3 px-6 py-4">
        <div className="flex items-center justify-between gap-3">
          <h4 className="m-0 text-sm font-bold text-text">已生成资源</h4>
          <span className="text-[10px] text-text-muted font-semibold">
            {versionsLoading ? "同步中" : `${displayVersions.length} 项`}
          </span>
        </div>

        {displayVersions.length === 0 ? (
          <div className="border border-dashed border-slate-200 p-5 text-center text-xs text-slate-400">
            点击上方入口生成当前节点的学习资源。
          </div>
        ) : (
          <div className="flex flex-col">
            {displayVersions.map((version) => {
              const item = studioView.items.find((candidate) => candidate.type === version.type);
              if (!item) return null;
              return (
              <GeneratedResourceRow
                key={`${version.type}-${version.versionId}`}
                item={item}
                version={version}
                onOpen={() => {
                  if (version.transientState || version.status !== "ready") return;
                  setSelectedType(item.type);
                  setSelectedVersion(version);
                }}
                canManage={!version.transientState && version.status === "ready"}
                menuOpen={openMenuVersionId === version.versionId}
                onMenuToggle={() =>
                  setOpenMenuVersionId((current) =>
                    current === version.versionId ? null : version.versionId,
                  )
                }
                onRetry={() => {
                  if (version.transientState !== "failed") return;
                  void handleGenerate(version.type, version.draftTitle ?? "", version.draftPrompt ?? "");
                }}
                onRename={() => {
                  setOpenMenuVersionId(null);
                  setRenamingVersion(version);
                  setRenameTitle(version.title);
                }}
                onDelete={() => {
                  setOpenMenuVersionId(null);
                  setDeletingVersion(version);
                }}
              />
              );
            })}
          </div>
        )}
      </section>

      {generationDraftType ? (
        <GenerationDialog
          type={generationDraftType}
          title={generationTitle}
          prompt={generationPrompt}
          generating={generating === generationDraftType}
          onTitleChange={setGenerationTitle}
          onPromptChange={setGenerationPrompt}
          onCancel={() => {
            setGenerationDraftType(null);
            setGenerationTitle("");
            setGenerationPrompt("");
          }}
          onSubmit={() => {
            void handleGenerate(generationDraftType, generationTitle, generationPrompt);
          }}
        />
      ) : null}

      {renamingVersion ? (
        <RenameDialog
          title={renameTitle}
          saving={isMutatingVersion}
          onTitleChange={setRenameTitle}
          onCancel={() => {
            if (isMutatingVersion) return;
            setRenamingVersion(null);
            setRenameTitle("");
          }}
          onSubmit={() => {
            void handleRenameVersion();
          }}
        />
      ) : null}

      {deletingVersion ? (
        <DeleteDialog
          version={deletingVersion}
          deleting={isMutatingVersion}
          onCancel={() => {
            if (isMutatingVersion) return;
            setDeletingVersion(null);
          }}
          onConfirm={() => {
            void handleDeleteVersion();
          }}
        />
      ) : null}
    </aside>
  );
}

function parseAgentRunEvent(event: MessageEvent) {
  try {
    return JSON.parse(event.data) as { visibility?: string; message?: string };
  } catch {
    return null;
  }
}

function dedupeVersionsById(versions: ResourceStudioVersion[]) {
  const seen = new Set<string>();
  return versions.filter((version) => {
    if (seen.has(version.versionId)) return false;
    seen.add(version.versionId);
    return true;
  });
}

function buildTransientVersion({
  id,
  type,
  title,
  prompt,
  state,
}: {
  id: string;
  type: ResourceStudioResourceType;
  title: string;
  prompt: string;
  state: "generating" | "failed";
}): StudioVersionEntry {
  const label = resourceStudioTypeLabels[type] || type;
  return {
    versionId: id,
    type,
    version: 0,
    status: state,
    title: title || `${label}（${state === "generating" ? "生成中" : "生成失败"}）`,
    generationSource: "llm",
    createdAt: new Date().toISOString(),
    transientState: state,
    draftTitle: title,
    draftPrompt: prompt,
  };
}

function StudioEntryButton({
  item,
  onGenerate,
  generating,
}: {
  item: ResourceStudioItem;
  onGenerate: () => void;
  generating: boolean;
}) {
  const label = resourceStudioTypeLabels[item.type] || item.type;
  const Icon = studioTypeIcons[item.type];
  const actionLabel = generating
    ? "生成中"
    : "新建";

  return (
    <button
      className={`flex min-h-[70px] cursor-pointer flex-col justify-between gap-2 border border-slate-200 bg-white p-2.5 text-left text-slate-600 transition-colors disabled:cursor-wait disabled:opacity-70 ${studioTypeStyles[item.type]}`}
      onClick={onGenerate}
      disabled={generating}
      type="button"
      aria-label={`${label} — ${actionLabel}`}
    >
      <div className="flex items-start justify-between gap-2">
        <div className="flex items-center gap-1.5 min-w-0">
          <Icon className="h-4 w-4 shrink-0 text-current opacity-60" aria-hidden="true" />
          <span className="line-clamp-2 text-xs font-semibold leading-snug">{label}</span>
        </div>
        <ChevronRight className="h-4 w-4 shrink-0 text-slate-300" aria-hidden="true" />
      </div>
      <div className="flex items-center justify-between gap-2 text-[10px] font-semibold">
        <span className="truncate">{item.recommended && item.recommendationReason ? item.recommendationReason : actionLabel}</span>
        {item.versionCount > 0 ? <span className="shrink-0">{item.versionCount} 份</span> : null}
      </div>
    </button>
  );
}

function GeneratedResourceRow({
  item,
  version,
  onOpen,
  canManage,
  menuOpen,
  onMenuToggle,
  onRetry,
  onRename,
  onDelete,
}: {
  item: ResourceStudioItem;
  version: StudioVersionEntry;
  onOpen: () => void;
  canManage: boolean;
  menuOpen: boolean;
  onMenuToggle: () => void;
  onRetry: () => void;
  onRename: () => void;
  onDelete: () => void;
}) {
  const label = resourceStudioTypeLabels[item.type] || item.type;
  const Icon = studioTypeIcons[item.type];
  const citationCount = version.citations?.length ?? 0;
  const isGenerating = version.transientState === "generating";
  const isFailed = version.transientState === "failed";
  const isClickable = !version.transientState && version.status === "ready";

  return (
    <article
      className={`relative py-3 flex items-start gap-2.5 border-b border-slate-200 transition ${
        isGenerating
          ? "opacity-80 grayscale"
          : isFailed
            ? "bg-red-50/30"
            : "hover:bg-slate-50/50"
      }`}
      aria-busy={isGenerating}
    >
      <span className="w-7 h-7 rounded bg-white border border-slate-200 flex items-center justify-center shrink-0">
        {isGenerating ? (
          <Loader2 className="h-3.5 w-3.5 animate-spin text-slate-400" aria-hidden="true" />
        ) : (
          <Icon className="h-3.5 w-3.5 text-text-muted" aria-hidden="true" />
        )}
      </span>
      <button
        className={`min-w-0 flex-1 text-left ${isClickable ? "" : "cursor-default"}`}
        type="button"
        onClick={onOpen}
        disabled={!isClickable}
      >
        <h5 className="m-0 text-xs font-bold text-text leading-snug line-clamp-2">{version.title || label}</h5>
        <p className="m-0 mt-0.5 text-[10px] text-text-muted leading-snug">
          {isGenerating
            ? `${label} · 正在生成`
            : isFailed
              ? `${label} · 生成失败`
              : `${label} · ${citationCount} 个来源 · ${formatStudioTime(version.createdAt)}`}
        </p>
        {isFailed && version.transientError ? (
          <p className="m-0 mt-1 text-[10px] text-red-600 leading-snug line-clamp-2">
            {version.transientError}
          </p>
        ) : null}
      </button>
      {isFailed ? (
        <button
          className="shrink-0 rounded border border-red-200 bg-white px-2.5 py-1 text-[10px] font-semibold text-red-600 transition hover:bg-red-50"
          type="button"
          onClick={onRetry}
        >
          重试
        </button>
      ) : null}
      {canManage ? (
        <button
          className="w-7 h-7 rounded-full flex items-center justify-center text-text-muted hover:bg-white hover:text-text border border-transparent hover:border-slate-200 transition shrink-0"
          type="button"
          aria-label="资源操作"
          onClick={onMenuToggle}
        >
          <MoreVertical className="h-3.5 w-3.5" aria-hidden="true" />
        </button>
      ) : null}
      {canManage && menuOpen ? (
        <div className="absolute right-2 top-9 z-20 w-28 rounded border border-slate-200 bg-white shadow-lg p-1.5 flex flex-col gap-1">
          <button
            className="flex items-center gap-1.5 text-left text-xs font-semibold text-text px-2.5 py-2 hover:bg-slate-50"
            type="button"
            onClick={onRename}
          >
            <Pencil className="h-3 w-3" aria-hidden="true" />
            重命名
          </button>
          <button
            className="flex items-center gap-1.5 text-left text-xs font-semibold text-red-600 px-2.5 py-2 hover:bg-red-50"
            type="button"
            onClick={onDelete}
          >
            <Trash2 className="h-3 w-3" aria-hidden="true" />
            删除
          </button>
        </div>
      ) : null}
    </article>
  );
}

function GenerationDialog({
  type,
  title,
  prompt,
  generating,
  onTitleChange,
  onPromptChange,
  onCancel,
  onSubmit,
}: {
  type: ResourceStudioResourceType;
  title: string;
  prompt: string;
  generating: boolean;
  onTitleChange: (value: string) => void;
  onPromptChange: (value: string) => void;
  onCancel: () => void;
  onSubmit: () => void;
}) {
  const label = resourceStudioTypeLabels[type] || type;
  const defaultPrompt = type === "knowledge_structure" ? KNOWLEDGE_STRUCTURE_DEFAULT_PROMPT : undefined;

  return (
    <div className="fixed inset-0 z-50 bg-slate-900/35 flex items-center justify-center p-6">
      <div className="w-full max-w-[620px] rounded bg-white shadow-lg border border-slate-200 overflow-hidden">
        <div className="p-4 border-b border-slate-200 flex items-center justify-between gap-3">
          <div>
            <p className={`${eyebrowClass} text-xs`}>新建资源</p>
            <h3 className="m-0 text-sm font-bold text-text">{label}</h3>
          </div>
          <Button
            className="min-h-[30px] px-2.5 py-1 text-xs"
            disabled={generating}
            onClick={onCancel}
            size="sm"
            type="button"
            variant="secondary"
          >
            关闭
          </Button>
        </div>
        <div className="p-4 flex flex-col gap-3">
          <label className="flex flex-col gap-2 text-xs font-semibold text-text">
            资源名称
            <input
              className="min-h-[38px] px-3 border border-slate-200 text-xs bg-slate-50 focus:bg-white focus:border-primary focus:outline-none placeholder-slate-400"
              value={title}
              maxLength={80}
              onChange={(event) => onTitleChange(event.target.value)}
              placeholder="留空则由学习向导根据提示词命名"
              disabled={generating}
            />
          </label>
          <label className="flex flex-col gap-2 text-xs font-semibold text-text">
            自定义提示词
            <textarea
              className="min-h-[140px] p-3 border border-slate-200 text-xs bg-slate-50 focus:bg-white focus:border-primary focus:outline-none placeholder-slate-400 resize-y leading-relaxed"
              value={prompt}
              maxLength={2000}
              onChange={(event) => onPromptChange(event.target.value)}
              placeholder={defaultPrompt ?? "例如：请更偏向 408 考点总结，先讲易错点，再给 3 个自测问题。"}
              disabled={generating}
            />
          </label>
          <div className="flex items-center justify-between gap-3">
            <span className="text-[10px] text-text-muted">
              名称 {title.length}/80 · 提示词 {prompt.length}/2000
            </span>
            <Button
              className="px-4 py-2 text-xs"
              disabled={generating}
              onClick={onSubmit}
              size="sm"
              type="button"
            >
              {generating ? "生成中..." : "生成"}
            </Button>
          </div>
        </div>
      </div>
    </div>
  );
}

function RenameDialog({
  title,
  saving,
  onTitleChange,
  onCancel,
  onSubmit,
}: {
  title: string;
  saving: boolean;
  onTitleChange: (value: string) => void;
  onCancel: () => void;
  onSubmit: () => void;
}) {
  return (
    <div className="fixed inset-0 z-50 bg-slate-900/35 flex items-center justify-center p-6">
      <div className="w-full max-w-[420px] rounded bg-white shadow-lg border border-slate-200 overflow-hidden">
        <div className="p-4 border-b border-slate-200">
          <p className={`${eyebrowClass} text-xs`}>资源管理</p>
          <h3 className="m-0 text-sm font-bold text-text">重命名</h3>
        </div>
        <div className="p-4 flex flex-col gap-3">
          <label className="flex flex-col gap-2 text-xs font-semibold text-text">
            资源名称
            <input
              className="min-h-[38px] px-3 border border-slate-200 text-xs bg-slate-50 focus:bg-white focus:border-primary focus:outline-none placeholder-slate-400"
              value={title}
              maxLength={80}
              onChange={(event) => onTitleChange(event.target.value)}
              disabled={saving}
              autoFocus
            />
          </label>
          <div className="flex items-center justify-between gap-3">
            <span className="text-[10px] text-text-muted">{title.length}/80</span>
            <div className="flex items-center gap-2">
              <Button
                className="px-3 py-1.5 text-xs"
                disabled={saving}
                size="sm"
                type="button"
                variant="secondary"
                onClick={onCancel}
              >
                取消
              </Button>
              <Button
                className="px-4 py-2 text-xs"
                disabled={saving || !title.trim()}
                size="sm"
                type="button"
                onClick={onSubmit}
              >
                {saving ? "保存中..." : "保存"}
              </Button>
            </div>
          </div>
        </div>
      </div>
    </div>
  );
}

function DeleteDialog({
  version,
  deleting,
  onCancel,
  onConfirm,
}: {
  version: ResourceStudioVersion;
  deleting: boolean;
  onCancel: () => void;
  onConfirm: () => void;
}) {
  return (
    <div className="fixed inset-0 z-50 bg-slate-900/35 flex items-center justify-center p-6">
      <div className="w-full max-w-[420px] rounded bg-white shadow-lg border border-slate-200 overflow-hidden">
        <div className="p-4 border-b border-slate-200">
          <p className={`${eyebrowClass} text-xs`}>资源管理</p>
          <h3 className="m-0 text-sm font-bold text-text">删除资源</h3>
        </div>
        <div className="p-4 flex flex-col gap-4">
          <p className="m-0 text-xs text-text-muted leading-relaxed">
            确定删除「{version.title}」？删除后它将从当前节点的已生成资源列表中隐藏。
          </p>
          <div className="flex justify-end gap-2">
            <Button
              className="px-3 py-1.5 text-xs"
              disabled={deleting}
              size="sm"
              type="button"
              variant="secondary"
              onClick={onCancel}
            >
              取消
            </Button>
            <Button
              className="px-4 py-2 text-xs"
              disabled={deleting}
              size="sm"
              type="button"
              onClick={onConfirm}
            >
              {deleting ? "删除中..." : "删除"}
            </Button>
          </div>
        </div>
      </div>
    </div>
  );
}

function formatStudioTime(value: string) {
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return "刚刚";
  return date.toLocaleString("zh-CN", {
    month: "2-digit",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
  });
}
