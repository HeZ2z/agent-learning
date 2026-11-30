import { useLayoutEffect, useMemo, useRef, useState } from 'react';
import {
  ArrowRight,
  BookOpen,
  CheckCircle2,
  CircleDot,
  GitBranch,
  Lock,
  Route,
  ShieldAlert,
  SlidersHorizontal,
  Sprout,
  X,
} from 'lucide-react';

import { EmptyState } from '../components/EmptyState';
import { DiagnosisPage } from '../pages/DiagnosisPage';
import { ProfilingWizard } from '../components/ProfilingWizard';
import {
  Badge,
  Button,
  Panel,
  StatusMessage,
  eyebrowClass,
  pageClass,
  pageCopyClass,
  pageLeadClass,
  pagePanelClass,
} from '../components/ui';
import { cn } from '../lib/cn';
import { createLearningSession, openPathNode } from '../lib/api/learning';
import type {
  CurrentUser,
  LearningSessionView,
  PathNodeView,
  PathWeaknessAnchorView,
} from '../lib/types';

type PathPageProps = {
  learningSession: LearningSessionView | null;
  onSessionUpdated: (session: LearningSessionView) => void;
  currentUser?: CurrentUser | null;
};

type SelectedDetail =
  | { kind: 'node'; nodeId: string | null }
  | { kind: 'weakness'; weakModuleId: string };

type PathConnector = {
  id: string;
  d: string;
  kind: 'main' | 'leaf';
  status: PathWeaknessAnchorView['anchorStatus'] | PathNodeView['status'];
  related: boolean;
};

const MODULE_LABELS: Record<string, string> = {
  tree_binary_tree: '树与二叉树',
  linear_list: '线性表',
  stack_queue: '栈与队列',
  string: '字符串',
  searching: '查找',
  sorting: '排序',
  graph: '图',
};

const TRACK_LABELS: Record<string, string> = {
  mainline: '主线推进',
  review_backfill: '错题回补',
};

const NEXT_ACTION_LABELS: Record<string, string> = {
  submit_profiling: '完成建档',
  submit_diagnosis: '完成快速诊断',
  submit_code_lab: '提交代码实操',
  review_mistake_analysis: '查看错题卡点解析',
  submit_node_feedback: '提交节点反馈',
  demo_loop_completed: '演示闭环已完成',
  open_learning_node: '打开推荐学习节点',
  continue_node_practice: '继续当前节点练习',
  review_practice_feedback: '查看练习反馈',
  open_next_node: '打开下一学习节点',
  path_completed: '学习路径已完成',
};

const ANCHOR_STATUS_LABELS: Record<string, string> = {
  active: '当前可处理',
  upcoming: '后续处理',
  reinforced: '已补强',
};

const EMPTY_PATH_NODES: PathNodeView[] = [];
const EMPTY_WEAKNESS_ANCHORS: PathWeaknessAnchorView[] = [];
const EMPTY_PROFILE_SIGNALS = {
  weakModules: [],
  stuckPointTypes: [],
};

export function PathPage({
  learningSession,
  onSessionUpdated,
  currentUser,
}: PathPageProps) {
  const [isStarting, setIsStarting] = useState(false);
  const [startError, setStartError] = useState<string | null>(null);
  const [openingNodeId, setOpeningNodeId] = useState<string | null>(null);
  const [openError, setOpenError] = useState<string | null>(null);
  const [selectedDetail, setSelectedDetail] = useState<SelectedDetail>({
    kind: 'node',
    nodeId: null,
  });
  const mapCanvasRef = useRef<HTMLDivElement | null>(null);
  const [connectors, setConnectors] = useState<PathConnector[]>([]);

  const pathNodes: PathNodeView[] = learningSession?.pathNodes ?? EMPTY_PATH_NODES;
  const targetNodeId = learningSession?.nextActionTargetNodeId ?? null;
  const anchors = learningSession?.pathWeaknessAnchors ?? EMPTY_WEAKNESS_ANCHORS;
  const profileSignals = learningSession?.profileSignals ?? EMPTY_PROFILE_SIGNALS;

  const nodesById = useMemo(
    () => new Map(pathNodes.map((node) => [node.id, node])),
    [pathNodes],
  );
  const visibleAnchors = useMemo(
    () => anchors.filter((anchor) => (
      nodesById.has(anchor.anchorPathNodeId)
      && anchor.relatedPathNodeIds.some((nodeId) => nodesById.has(nodeId))
    )),
    [anchors, nodesById],
  );
  const weakModuleLabels = useMemo(
    () => new Map(profileSignals.weakModules.map((item) => [item.id, item.label])),
    [profileSignals.weakModules],
  );
  const anchorsByNodeId = useMemo(() => {
    const grouped = new Map<string, PathWeaknessAnchorView[]>();
    for (const anchor of visibleAnchors) {
      const current = grouped.get(anchor.anchorPathNodeId) ?? [];
      current.push(anchor);
      grouped.set(anchor.anchorPathNodeId, current);
    }
    return grouped;
  }, [visibleAnchors]);

  const selectedAnchor = selectedDetail.kind === 'weakness'
    ? visibleAnchors.find((anchor) => anchor.weakModuleId === selectedDetail.weakModuleId) ?? null
    : null;
  const selectedExplicitNodeId = selectedDetail.kind === 'node' ? selectedDetail.nodeId : null;
  const selectedNodeId = selectedAnchor?.anchorPathNodeId
    ?? selectedExplicitNodeId
    ?? targetNodeId
    ?? pathNodes[0]?.id
    ?? null;
  const selectedNode = selectedNodeId ? nodesById.get(selectedNodeId) ?? null : null;
  const highlightedNodeIds = useMemo(
    () => (
      selectedAnchor
        ? new Set(selectedAnchor.relatedPathNodeIds)
        : new Set(selectedNodeId ? [selectedNodeId] : [])
    ),
    [selectedAnchor, selectedNodeId],
  );

  useLayoutEffect(() => {
    const canvas = mapCanvasRef.current;
    if (!canvas || pathNodes.length === 0) {
      setConnectors([]);
      return undefined;
    }

    function drawConnectors() {
      if (!canvas) return;
      const canvasRect = canvas.getBoundingClientRect();
      const nextConnectors: PathConnector[] = [];

      pathNodes.forEach((node, index) => {
        const fromEl = findPathNodeElement(canvas, node.id);
        const toNode = pathNodes[index + 1];
        if (!fromEl || !toNode) return;
        const toEl = findPathNodeElement(canvas, toNode.id);
        if (!toEl) return;

        const fromRect = fromEl.getBoundingClientRect();
        const toRect = toEl.getBoundingClientRect();
        const x1 = fromRect.left + fromRect.width / 2 - canvasRect.left;
        const y1 = fromRect.bottom - canvasRect.top;
        const x2 = toRect.left + toRect.width / 2 - canvasRect.left;
        const y2 = toRect.top - canvasRect.top;
        const dy = Math.max(Math.abs(y2 - y1) * 0.55, 20);

        nextConnectors.push({
          id: `main-${node.id}-${toNode.id}`,
          d: `M ${x1} ${y1} C ${x1} ${y1 + dy}, ${x2} ${y2 - dy}, ${x2} ${y2}`,
          kind: 'main',
          status: toNode.status,
          related: selectedAnchor
            ? highlightedNodeIds.has(node.id) && highlightedNodeIds.has(toNode.id)
            : selectedNodeId === node.id || selectedNodeId === toNode.id,
        });
      });

      visibleAnchors.forEach((anchor) => {
        const nodeEl = findPathNodeElement(canvas, anchor.anchorPathNodeId);
        const leafEl = findWeakAnchorElement(canvas, anchor.weakModuleId);
        if (!nodeEl || !leafEl) return;

        const nodeRect = nodeEl.getBoundingClientRect();
        const leafRect = leafEl.getBoundingClientRect();
        const leafOnLeft = leafRect.left + leafRect.width / 2 < nodeRect.left + nodeRect.width / 2;
        const x1 = (leafOnLeft ? nodeRect.left : nodeRect.right) - canvasRect.left;
        const y1 = nodeRect.top + nodeRect.height / 2 - canvasRect.top;
        const x2 = (leafOnLeft ? leafRect.right : leafRect.left) - canvasRect.left;
        const y2 = leafRect.top + leafRect.height / 2 - canvasRect.top;
        const dx = Math.max(Math.abs(x2 - x1) * 0.55, 28);
        const direction = leafOnLeft ? -1 : 1;

        nextConnectors.push({
          id: `leaf-${anchor.weakModuleId}`,
          d: `M ${x1} ${y1} C ${x1 + direction * dx} ${y1 + 12}, ${x2 - direction * dx} ${y2 - 12}, ${x2} ${y2}`,
          kind: 'leaf',
          status: anchor.anchorStatus,
          related: selectedAnchor?.weakModuleId === anchor.weakModuleId,
        });
      });

      setConnectors(nextConnectors);
    }

    drawConnectors();
    const observer = typeof ResizeObserver === 'undefined'
      ? null
      : new ResizeObserver(() => drawConnectors());
    observer?.observe(canvas);
    window.addEventListener('resize', drawConnectors);

    return () => {
      observer?.disconnect();
      window.removeEventListener('resize', drawConnectors);
    };
  }, [highlightedNodeIds, pathNodes, selectedAnchor, selectedNodeId, visibleAnchors]);

  async function handleStartLearning() {
    if (!currentUser) return;
    setIsStarting(true);
    setStartError(null);
    const result = await createLearningSession({ studentId: currentUser.userId });
    if (result.error) {
      if (result.error.error === 'ACTIVE_LEARNING_SESSION_ALREADY_EXISTS') {
        setStartError('你已有学习会话。请刷新页面恢复。');
        setIsStarting(false);
        return;
      }
      setStartError(result.error.message || '创建学习会话失败，请稍后重试。');
      setIsStarting(false);
      return;
    }
    if (result.data) {
      onSessionUpdated(result.data);
    }
  }

  async function handleOpenNode(session: LearningSessionView, node: PathNodeView) {
    if (!node.accessible || openingNodeId !== null) return;
    setOpeningNodeId(node.id);
    setOpenError(null);
    const result = await openPathNode(session.sessionId, node.id);
    if (result.error) {
      setOpenError(result.error.message ?? '打开学习节点失败，请重试');
      setOpeningNodeId(null);
      return;
    }
    onSessionUpdated(result.data.session);
    window.location.hash = `#/path/${encodeURIComponent(node.id)}`;
  }

  // ── No session ──
  if (!learningSession) {
    if (currentUser) {
      return (
        <section className={pageClass}>
          <div className={pageLeadClass}>
            <p className={eyebrowClass}>学习路径</p>
            <h2 className="m-0 text-xl font-bold text-text">{currentUser.userName}，开始你的备考学习</h2>
            <p className={pageCopyClass}>
              创建学习会话后，系统将根据你的情况生成个性化学习路径。
            </p>
          </div>
          <div className={`${pagePanelClass} grid gap-3`}>
            <Button
              type="button"
              disabled={isStarting}
              onClick={() => { void handleStartLearning(); }}
            >
              {isStarting ? '正在创建...' : '开始建档'}
            </Button>
            {startError ? (
              <StatusMessage tone="danger">
                {startError}
              </StatusMessage>
            ) : null}
          </div>
        </section>
      );
    }

    return (
      <section className={pageClass}>
        <div className={pageLeadClass}>
          <p className={eyebrowClass}>学习路径</p>
          <h2 className="m-0 text-xl font-bold text-text">学习进度</h2>
          <p className={pageCopyClass}>
            暂无学习会话，请先在起始页创建或恢复身份。
          </p>
        </div>
        <EmptyState
          label="尚未创建学习会话"
          title="尚无学习进度"
          description="请先在起始页创建或恢复你的身份。"
        />
      </section>
    );
  }

  // ── Profiling wizard ──
  if (learningSession.nextAction === 'submit_profiling') {
    return (
      <ProfilingWizard
        learningSession={learningSession}
        onSessionUpdated={onSessionUpdated}
      />
    );
  }

  // ── Diagnosis ──
  if (learningSession.nextAction === 'submit_diagnosis') {
    return (
      <DiagnosisPage
        learningSession={learningSession}
        onSessionUpdated={onSessionUpdated}
      />
    );
  }

  return (
    <section className={cn(pageClass, 'h-full min-h-0 grid-rows-[auto_minmax(0,1fr)] gap-0')}>
      <div className="border-b border-slate-200 bg-white px-5 py-4">
        <p className={eyebrowClass}>学习路径</p>
        <h2 className="m-0 text-xl font-bold text-text">学习进度</h2>
        <p className={pageCopyClass}>
          沿着后端推荐路径推进；侧挂薄弱模块叶子只解释画像弱项在当前路径中的行动锚点。
        </p>
      </div>

      {pathNodes.length > 0 ? (
        <div className="grid min-h-0 grid-rows-[auto_minmax(0,1fr)] gap-0">
          <div>
            {openError ? (
              <div className="flex items-center justify-between gap-3 rounded-card border border-danger bg-danger-soft px-3 py-2 text-sm font-medium text-danger">
                <span>{openError}</span>
                <button
                  className="rounded-btn px-2 py-1 text-xs font-semibold underline underline-offset-2 hover:text-danger"
                  onClick={() => setOpenError(null)}
                  type="button"
                >
                  关闭
                </button>
              </div>
            ) : null}
          </div>

          <div className="grid min-h-0 gap-0 xl:grid-cols-[minmax(760px,1fr)_400px]">
            <Panel className="relative grid min-h-0 grid-rows-[auto_minmax(0,1fr)] overflow-hidden rounded-none border-0 border-r border-slate-200 bg-white/95 p-0 shadow-none">
              <div className="pointer-events-none absolute inset-0 opacity-[0.35] [background-image:radial-gradient(#cbd5e1_1px,transparent_1px)] [background-size:22px_22px]" />
              <div className="flex items-center justify-between border-b border-slate-100 bg-slate-50/70 px-4 py-3">
                <div className="flex items-center gap-2 text-xs font-semibold text-text">
                  <Route className="h-4 w-4 text-primary" aria-hidden="true" />
                  单主干学习路径图
                </div>
                <span className="text-[11px] font-medium text-text-muted">
                  点击节点或薄弱模块叶子查看右侧行动详情
                </span>
              </div>

              <div className="min-h-0 overflow-auto px-6 py-6">
                <div
                  className="relative min-w-[860px]"
                  ref={mapCanvasRef}
                >
                  <svg
                    className="pointer-events-none absolute inset-0 z-0 h-full w-full overflow-visible"
                    aria-hidden="true"
                  >
                    <defs>
                      <linearGradient id="path-main-completed" x1="0%" y1="0%" x2="0%" y2="100%">
                        <stop offset="0%" stopColor="#0f766e" stopOpacity="0.65" />
                        <stop offset="100%" stopColor="#14b8a6" stopOpacity="0.25" />
                      </linearGradient>
                      <linearGradient id="path-main-active" x1="0%" y1="0%" x2="0%" y2="100%">
                        <stop offset="0%" stopColor="#2563eb" stopOpacity="0.72" />
                        <stop offset="100%" stopColor="#4f46e5" stopOpacity="0.28" />
                      </linearGradient>
                      <linearGradient id="path-main-locked" x1="0%" y1="0%" x2="0%" y2="100%">
                        <stop offset="0%" stopColor="#cbd5e1" stopOpacity="0.55" />
                        <stop offset="100%" stopColor="#e2e8f0" stopOpacity="0.25" />
                      </linearGradient>
                    </defs>
                    {connectors.map((connector) => (
                      <path
                        key={connector.id}
                        d={connector.d}
                        fill="none"
                        stroke={connectorStroke(connector)}
                        strokeWidth={connector.related ? 3 : 2}
                        strokeLinecap="round"
                        strokeDasharray={connector.kind === 'leaf' ? '5 6' : undefined}
                        className="transition-opacity duration-200"
                        opacity={connector.related ? 0.95 : 0.38}
                      />
                    ))}
                    {connectors.map((connector) => connector.related ? (
                      <path
                        key={`${connector.id}-flow`}
                        d={connector.d}
                        fill="none"
                        stroke={connectorFlowStroke(connector)}
                        strokeWidth={connector.kind === 'leaf' ? 1.8 : 2.2}
                        strokeLinecap="round"
                        strokeDasharray="7 9"
                        className="animate-[dash-flow_1.35s_linear_infinite]"
                        opacity={0.9}
                      />
                    ) : null)}
                  </svg>
                  <div
                    className="relative z-10 grid gap-4"
                    role="list"
                    aria-label="学习路径节点列表"
                  >
                    {pathNodes.map((node, index) => {
                      const nodeAnchors = anchorsByNodeId.get(node.id) ?? [];
                      const isSelected = selectedNodeId === node.id && selectedDetail.kind === 'node';
                      const isRecommended = node.id === targetNodeId;
                      const isHighlighted = highlightedNodeIds.has(node.id);
                      const isDimmed = selectedAnchor !== null && !isHighlighted;
                      const leafSide = index % 2 === 0 ? 'right' : 'left';

                      return (
                        <div
                          key={node.id}
                          className={cn(
                            'relative grid grid-cols-[minmax(190px,1fr)_300px_minmax(190px,1fr)] items-center gap-5 transition-opacity duration-200',
                            isDimmed && 'opacity-40',
                          )}
                          role="listitem"
                        >
                          <div className="flex justify-end">
                            {leafSide === 'left' ? (
                              <WeaknessLeafStack
                                anchors={nodeAnchors}
                                anchorNodeModule={node.module}
                                weakModuleLabels={weakModuleLabels}
                                selectedWeakModuleId={selectedAnchor?.weakModuleId ?? null}
                                onSelect={(weakModuleId) => {
                                  setSelectedDetail({ kind: 'weakness', weakModuleId });
                                  setOpenError(null);
                                }}
                              />
                            ) : null}
                          </div>

                          <div className="relative">
                            <button
                              type="button"
                              data-path-node-id={node.id}
                              className={cn(
                                'group relative z-10 flex min-h-24 w-full flex-col justify-between rounded-card border bg-surface p-4 text-left shadow-sm transition-all duration-200 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary/30',
                                nodeCardClass(node),
                                isSelected && 'ring-2 ring-primary/25 animate-[node-glow_2.2s_ease-in-out_infinite]',
                                isRecommended && 'shadow-[0_0_0_3px_var(--color-primary-soft),_0_14px_28px_rgb(36_87_214_/_16%)] animate-[node-glow_2.2s_ease-in-out_infinite]',
                                !node.accessible && 'cursor-pointer',
                                node.accessible && 'hover:-translate-y-0.5 hover:shadow-card-hover',
                              )}
                              onClick={() => {
                                setSelectedDetail({ kind: 'node', nodeId: node.id });
                                setOpenError(null);
                              }}
                              aria-pressed={isSelected}
                            >
                              <div className="flex items-start justify-between gap-3">
                                <div className="grid gap-2">
                                  <span className="flex items-center gap-2 text-[11px] font-semibold text-text-muted">
                                    <span className={cn('h-2.5 w-2.5 rounded-full', statusDotClass(node.status))} />
                                    {moduleLabel(node.module)}
                                  </span>
                                  <h3 className="m-0 line-clamp-2 text-sm font-bold leading-snug text-text">
                                    {node.title}
                                  </h3>
                                </div>
                                {nodeIcon(node)}
                              </div>
                              <div className="flex flex-wrap items-center gap-2 pt-3">
                                <Badge variant={statusBadgeVariant(node.status)}>
                                  {statusLabel(node.status)}
                                </Badge>
                                {isRecommended ? <Badge variant="primary">推荐下一步</Badge> : null}
                                {node.bestScore !== null ? (
                                  <Badge variant="warning">最佳 {node.bestScore}</Badge>
                                ) : null}
                              </div>
                            </button>
                          </div>

                          <div className="flex justify-start">
                            {leafSide === 'right' ? (
                              <WeaknessLeafStack
                                anchors={nodeAnchors}
                                anchorNodeModule={node.module}
                                weakModuleLabels={weakModuleLabels}
                                selectedWeakModuleId={selectedAnchor?.weakModuleId ?? null}
                                onSelect={(weakModuleId) => {
                                  setSelectedDetail({ kind: 'weakness', weakModuleId });
                                  setOpenError(null);
                                }}
                              />
                            ) : null}
                          </div>
                        </div>
                      );
                    })}
                  </div>
                </div>
              </div>
            </Panel>

            <PathDetailPanel
              learningSession={learningSession}
              selectedNode={selectedNode}
              selectedAnchor={selectedAnchor}
              nodesById={nodesById}
              weakModuleLabels={weakModuleLabels}
              openingNodeId={openingNodeId}
              onOpenNode={(node) => { void handleOpenNode(learningSession, node); }}
              onSelectNode={(nodeId) => setSelectedDetail({ kind: 'node', nodeId })}
              onClearWeakness={() => setSelectedDetail({ kind: 'node', nodeId: selectedNode?.id ?? targetNodeId })}
            />
          </div>
        </div>
      ) : (
        <EmptyState
          label="暂无路径节点"
          title="学习路径尚未生成"
          description="学习路径正在规划中，请稍后再查看。"
        />
      )}
    </section>
  );
}

function WeaknessLeafStack({
  anchors,
  anchorNodeModule,
  weakModuleLabels,
  selectedWeakModuleId,
  onSelect,
}: {
  anchors: PathWeaknessAnchorView[];
  anchorNodeModule: string;
  weakModuleLabels: Map<string, string>;
  selectedWeakModuleId: string | null;
  onSelect: (weakModuleId: string) => void;
}) {
  if (anchors.length === 0) return null;
  return (
    <div className="grid max-w-[240px] gap-2">
      {anchors.map((anchor) => {
        const selected = selectedWeakModuleId === anchor.weakModuleId;
        return (
          <div key={anchor.weakModuleId} className="flex items-center gap-2">
            <button
              type="button"
              data-weak-anchor-id={anchor.weakModuleId}
              className={cn(
                'grid min-h-11 min-w-0 grid-cols-[auto_minmax(0,1fr)] items-center gap-x-2 gap-y-0.5 rounded-card border bg-white px-3 py-2 text-left text-[11px] font-semibold shadow-sm transition-all duration-200 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary/30 hover:-translate-y-0.5 hover:shadow-card',
                anchorLeafClass(anchor.anchorStatus),
                selected && 'ring-2 ring-primary/25',
              )}
              onClick={() => onSelect(anchor.weakModuleId)}
            >
              <Sprout className="row-span-2 h-3.5 w-3.5 shrink-0" aria-hidden="true" />
              <span className="min-w-0 truncate">
                {weakModuleLabels.get(anchor.weakModuleId) ?? anchor.weakModuleId}
              </span>
              <span className="min-w-0 truncate text-[10px] font-medium opacity-70">
                挂在 {moduleLabel(anchorNodeModule)}
              </span>
            </button>
          </div>
        );
      })}
    </div>
  );
}

function PathDetailPanel({
  learningSession,
  selectedNode,
  selectedAnchor,
  nodesById,
  weakModuleLabels,
  openingNodeId,
  onOpenNode,
  onSelectNode,
  onClearWeakness,
}: {
  learningSession: LearningSessionView;
  selectedNode: PathNodeView | null;
  selectedAnchor: PathWeaknessAnchorView | null;
  nodesById: Map<string, PathNodeView>;
  weakModuleLabels: Map<string, string>;
  openingNodeId: string | null;
  onOpenNode: (node: PathNodeView) => void;
  onSelectNode: (nodeId: string) => void;
  onClearWeakness: () => void;
}) {
  if (selectedAnchor) {
    const anchorNode = nodesById.get(selectedAnchor.anchorPathNodeId) ?? selectedNode;
    const relatedNodes = selectedAnchor.relatedPathNodeIds
      .map((nodeId) => nodesById.get(nodeId))
      .filter((node): node is PathNodeView => node !== undefined);
    const weakModuleLabel = weakModuleLabels.get(selectedAnchor.weakModuleId) ?? selectedAnchor.weakModuleId;

    return (
      <Panel className="grid h-full content-start gap-0 overflow-auto rounded-none border-0 bg-slate-50/50 p-0 shadow-none">
        <div className="border-b border-slate-100 bg-white px-5 py-5">
          <div className="flex items-start justify-between gap-3">
            <div className="grid gap-2">
              <Badge variant={anchorBadgeVariant(selectedAnchor.anchorStatus)}>
                {ANCHOR_STATUS_LABELS[selectedAnchor.anchorStatus]}
              </Badge>
              <div className="grid gap-1">
                <h3 className="m-0 text-base font-bold leading-tight text-text">{weakModuleLabel}</h3>
                <p className="m-0 text-xs text-text-muted">
                  锚定节点：{anchorNode?.title ?? '当前路径节点'}
                </p>
              </div>
            </div>
            <button
              type="button"
              className="rounded-btn p-1.5 text-text-muted transition-colors hover:bg-surface-muted hover:text-text"
              onClick={onClearWeakness}
              aria-label="收起弱项筛选"
            >
              <X className="h-4 w-4" aria-hidden="true" />
            </button>
          </div>
        </div>

        <div className="grid gap-4 bg-white px-5 py-5">
          <div className="border-b border-slate-100 pb-4">
            <h4 className="m-0 mb-2 flex items-center gap-2 text-xs font-bold text-primary">
              <ShieldAlert className="h-4 w-4" aria-hidden="true" />
              为什么挂在这里
            </h4>
            <p className="m-0 text-xs leading-relaxed text-text-muted">{selectedAnchor.reason}</p>
          </div>

          {anchorNode ? (
            <NodeFactList
              node={anchorNode}
              nextAction={learningSession.nextAction}
              nextActionTargetNodeId={learningSession.nextActionTargetNodeId}
            />
          ) : null}

          <div className="grid gap-2 border-t border-slate-100 pt-4">
            <div className="flex items-center justify-between">
              <h4 className="m-0 text-xs font-bold text-text">关联路径节点</h4>
              <span className="text-[11px] text-text-muted">{relatedNodes.length} 个</span>
            </div>
            <div className="grid gap-2">
              {relatedNodes.map((node) => (
                <button
                  key={node.id}
                  type="button"
                  className="flex items-center justify-between gap-3 rounded-card border border-border bg-surface-muted px-3 py-2 text-left text-xs transition-colors hover:border-primary/30 hover:bg-white"
                  onClick={() => onSelectNode(node.id)}
                >
                  <span className="min-w-0 truncate font-semibold text-text">{node.title}</span>
                  <span className="shrink-0 text-text-muted">{statusLabel(node.status)}</span>
                </button>
              ))}
            </div>
          </div>

          <div className="grid gap-2 border-t border-slate-100 pt-4">
            {anchorNode ? (
              <Button
                className="justify-self-start"
                disabled={!anchorNode.accessible || openingNodeId !== null}
                onClick={() => onOpenNode(anchorNode)}
              >
                <BookOpen className="h-4 w-4" aria-hidden="true" />
                {openingNodeId === anchorNode.id ? '正在打开...' : anchorActionLabel(selectedAnchor.anchorStatus)}
              </Button>
            ) : null}
            <Button className="justify-self-start" variant="secondary" onClick={onClearWeakness}>
              收起弱项筛选
            </Button>
          </div>
        </div>
      </Panel>
    );
  }

  return (
    <Panel className="grid h-full content-start gap-0 overflow-auto rounded-none border-0 bg-slate-50/50 p-0 shadow-none">
      <div className="border-b border-slate-100 bg-white px-5 py-5">
        <div className="grid gap-2">
          <span className="inline-flex w-fit items-center gap-1.5 rounded-md border border-indigo-100 bg-indigo-50 px-2 py-0.5 text-[10px] font-bold text-indigo-600">
            <SlidersHorizontal className="h-3 w-3" aria-hidden="true" />
            当前节点
          </span>
          <div className="grid gap-1">
            <h3 className="m-0 text-base font-bold leading-tight text-text">{selectedNode?.title ?? '选择学习节点'}</h3>
            <p className="m-0 text-xs text-text-muted">
              {selectedNode ? `模块：${moduleLabel(selectedNode.module)}` : '点击左侧主干节点查看学习向导详情。'}
            </p>
          </div>
        </div>
      </div>

      {selectedNode ? (
        <div className="grid gap-4 bg-white px-5 py-5">
          <NodeFactList
            node={selectedNode}
            nextAction={learningSession.nextAction}
            nextActionTargetNodeId={learningSession.nextActionTargetNodeId}
          />

          {selectedNode.rationale ? (
            <div className="border-t border-slate-100 pt-4">
              <h4 className="m-0 mb-2 text-xs font-bold text-primary">推荐理由</h4>
              <p className="m-0 text-xs leading-relaxed text-text-muted">{selectedNode.rationale}</p>
            </div>
          ) : null}

          <div className="grid gap-2 border-t border-slate-100 pt-4">
            <Button
              className="justify-self-start"
              disabled={!selectedNode.accessible || openingNodeId !== null}
              onClick={() => onOpenNode(selectedNode)}
            >
              <ArrowRight className="h-4 w-4" aria-hidden="true" />
              {openingNodeId === selectedNode.id ? '正在打开...' : selectedNodeActionLabel(selectedNode)}
            </Button>
            {!selectedNode.accessible ? (
              <p className="m-0 text-xs text-text-muted">该节点尚未解锁，请先完成前置节点。</p>
            ) : null}
          </div>
        </div>
      ) : null}
    </Panel>
  );
}

function NodeFactList({
  node,
  nextAction,
  nextActionTargetNodeId,
}: {
  node: PathNodeView;
  nextAction?: string;
  nextActionTargetNodeId?: string | null;
}) {
  const rows = [
    ['节点状态', statusLabel(node.status)],
    ['可访问性', node.accessible ? '可访问' : '暂未解锁'],
    ['轨道类型', TRACK_LABELS[node.track] ?? node.track],
    ['最佳练习分', node.bestScore === null ? '暂无' : `${node.bestScore} 分`],
    ['下一步动作', nodeNextActionLabel(node, nextAction, nextActionTargetNodeId)],
  ];

  return (
    <div className="grid border-y border-slate-100">
      {rows.map(([label, value], index) => (
        <div
          key={label}
          className={cn(
            'grid grid-cols-[minmax(5.5rem,auto)_minmax(0,1fr)] items-start gap-3 py-2.5 text-xs',
            index < rows.length - 1 && 'border-b border-slate-100',
          )}
        >
          <span className="shrink-0 font-medium text-slate-400">{label}</span>
          <span className="min-w-0 break-words text-right font-semibold leading-snug text-slate-800">{value}</span>
        </div>
      ))}
    </div>
  );
}

function moduleLabel(module: string): string {
  return MODULE_LABELS[module] ?? '相关模块';
}

function findPathNodeElement(canvas: HTMLElement, nodeId: string): HTMLElement | null {
  return Array.from(canvas.querySelectorAll<HTMLElement>('[data-path-node-id]'))
    .find((element) => element.dataset.pathNodeId === nodeId) ?? null;
}

function findWeakAnchorElement(canvas: HTMLElement, weakModuleId: string): HTMLElement | null {
  return Array.from(canvas.querySelectorAll<HTMLElement>('[data-weak-anchor-id]'))
    .find((element) => element.dataset.weakAnchorId === weakModuleId) ?? null;
}

function statusLabel(status: string): string {
  switch (status) {
    case 'locked':
      return '未解锁';
    case 'available':
      return '待学习';
    case 'in_progress':
      return '学习中';
    case 'completed':
      return '已完成';
    case 'skipped':
      return '已跳过';
    default:
      return status;
  }
}

function nodeNextActionLabel(
  node: PathNodeView,
  nextAction?: string,
  nextActionTargetNodeId?: string | null,
): string {
  if (nextAction && node.id === nextActionTargetNodeId) {
    return NEXT_ACTION_LABELS[nextAction] ?? nextAction;
  }

  if (!node.accessible) return '非当前推荐节点：待解锁';
  if (node.status === 'completed') return '非当前推荐节点：已完成复盘';
  if (node.status === 'in_progress') return '非当前推荐节点：可查看当前进度';
  if (node.status === 'skipped') return '非当前推荐节点：可回补查看';
  return '非当前推荐节点：可查看';
}

function nodeCardClass(node: PathNodeView): string {
  if (!node.accessible) return 'border-slate-200 bg-slate-50/80 text-text-muted';
  if (node.status === 'completed') return 'border-teal/25 bg-teal-soft/10';
  if (node.status === 'in_progress') return 'border-primary bg-primary-soft/30';
  if (node.status === 'skipped') return 'border-slate-300 bg-slate-50';
  return 'border-border bg-white';
}

function statusDotClass(status: string): string {
  switch (status) {
    case 'completed':
      return 'bg-teal';
    case 'in_progress':
      return 'bg-primary';
    case 'available':
      return 'bg-amber-500';
    case 'skipped':
      return 'bg-slate-400';
    default:
      return 'bg-slate-300';
  }
}

function statusBadgeVariant(status: string): 'neutral' | 'primary' | 'success' | 'warning' | 'danger' {
  switch (status) {
    case 'completed':
      return 'success';
    case 'in_progress':
      return 'primary';
    case 'available':
      return 'warning';
    case 'locked':
      return 'neutral';
    default:
      return 'neutral';
  }
}

function anchorBadgeVariant(status: string): 'neutral' | 'primary' | 'success' | 'warning' {
  switch (status) {
    case 'active':
      return 'warning';
    case 'upcoming':
      return 'primary';
    case 'reinforced':
      return 'success';
    default:
      return 'neutral';
  }
}

function anchorLeafClass(status: string): string {
  switch (status) {
    case 'active':
      return 'border-amber-300 bg-amber-50 text-amber-700';
    case 'upcoming':
      return 'border-primary/25 bg-primary-soft text-primary';
    case 'reinforced':
      return 'border-teal/20 bg-teal-soft/40 text-teal';
    default:
      return 'border-border text-text-muted';
  }
}

function connectorStroke(connector: PathConnector): string {
  if (connector.kind === 'leaf') {
    switch (connector.status) {
      case 'active':
        return '#d97706';
      case 'reinforced':
        return '#0f766e';
      default:
        return '#2563eb';
    }
  }

  switch (connector.status) {
    case 'completed':
      return 'url(#path-main-completed)';
    case 'in_progress':
    case 'available':
      return 'url(#path-main-active)';
    default:
      return 'url(#path-main-locked)';
  }
}

function connectorFlowStroke(connector: PathConnector): string {
  if (connector.kind === 'leaf') {
    switch (connector.status) {
      case 'active':
        return '#f59e0b';
      case 'reinforced':
        return '#14b8a6';
      default:
        return '#4f46e5';
    }
  }

  switch (connector.status) {
    case 'completed':
      return '#14b8a6';
    case 'in_progress':
    case 'available':
      return '#4f46e5';
    default:
      return '#94a3b8';
  }
}

function nodeIcon(node: PathNodeView) {
  if (!node.accessible) return <Lock className="h-4 w-4 text-slate-400" aria-hidden="true" />;
  if (node.status === 'completed') return <CheckCircle2 className="h-4 w-4 text-teal" aria-hidden="true" />;
  if (node.status === 'in_progress') return <CircleDot className="h-4 w-4 text-primary" aria-hidden="true" />;
  return <GitBranch className="h-4 w-4 text-amber-600" aria-hidden="true" />;
}

function selectedNodeActionLabel(node: PathNodeView): string {
  if (node.status === 'completed') return '回看节点';
  if (node.status === 'in_progress') return '继续当前节点';
  return '进入学习';
}

function anchorActionLabel(status: string): string {
  switch (status) {
    case 'active':
      return '继续当前节点';
    case 'reinforced':
      return '回看关联节点';
    default:
      return '查看关联节点';
  }
}
