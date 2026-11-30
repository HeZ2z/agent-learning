import { useCallback, useMemo, useState } from "react";
import {
  ReactFlow,
  Handle,
  Background,
  Controls,
  Position,
  useReactFlow,
  ReactFlowProvider,
  type Node,
  type Edge,
  type NodeTypes,
} from "@xyflow/react";
import { RotateCcw } from "lucide-react";
import type {
  KnowledgeStructureContent,
  KnowledgeStructureNode as KSNode,
} from "../lib/types";

/* ── Color tokens per kind ── */
const KIND_STYLES: Record<
  string,
  { bg: string; border: string; badge: string; badgeText: string; text: string }
> = {
  current_node: {
    bg: "#eff6ff",
    border: "#2563eb",
    badge: "#2563eb",
    badgeText: "#ffffff",
    text: "#1e3a5f",
  },
  prerequisite: {
    bg: "#f8fafc",
    border: "#94a3b8",
    badge: "#64748b",
    badgeText: "#ffffff",
    text: "#334155",
  },
  next_node: {
    bg: "#ecfdf5",
    border: "#059669",
    badge: "#059669",
    badgeText: "#ffffff",
    text: "#064e3b",
  },
  related_node: {
    bg: "#f5f3ff",
    border: "#7c3aed",
    badge: "#7c3aed",
    badgeText: "#ffffff",
    text: "#3b0764",
  },
};

const KIND_LABEL: Record<string, string> = {
  current_node: "当前",
  prerequisite: "前置",
  next_node: "后续",
  related_node: "相关",
};

/* ── Custom React Flow node ── */

function KnowledgeGraphNode({
  data,
}: {
  data: Record<string, unknown>;
}) {
  const kind = data.kind as string;
  const label = data.label as string;
  const mod = data.module as string;
  const isCurrent = data.isCurrent as boolean;
  const isHovered = data._isHovered as boolean;
  const isExplainDisabled = data._isExplainDisabled as boolean;
  const onNodeClick = data._onNodeClick as ((node: { id: string; kind: string; label: string }) => void) | undefined;
  const isInteractive = Boolean(onNodeClick);
  const s = KIND_STYLES[kind] ?? KIND_STYLES.related_node;

  const handleStyle: React.CSSProperties = {
    width: 8,
    height: 8,
    background: s.border,
    border: "2px solid #ffffff",
    borderRadius: "50%",
    opacity: 0.7,
  };

  return (
    <div
      style={{
        background: s.bg,
        border: `${isCurrent ? "2.5" : "1.5"}px solid ${s.border}`,
        borderRadius: "10px",
        padding: "8px 12px",
        minWidth: 140,
        maxWidth: 180,
        boxShadow: isHovered
          ? `0 0 0 3px ${s.border}33, 0 8px 24px ${s.border}22`
          : isCurrent
            ? "0 0 0 3px rgba(37,99,235,0.12), 0 4px 12px rgba(37,99,235,0.10)"
            : "0 1px 4px rgba(0,0,0,0.06)",
        transition: "box-shadow 0.2s ease, border-color 0.2s ease, transform 0.2s ease",
        position: "relative",
        transform: isHovered ? "translateY(-2px)" : "none",
        cursor: isInteractive ? (isExplainDisabled ? "not-allowed" : "pointer") : "default",
        opacity: isExplainDisabled ? 0.72 : 1,
      }}
      onClick={() => {
        if (onNodeClick && !isExplainDisabled) {
          onNodeClick({ id: data.id as string, kind, label });
        }
      }}
      role={isInteractive ? "button" : undefined}
      tabIndex={isInteractive && !isExplainDisabled ? 0 : undefined}
      onKeyDown={(e) => {
        if (onNodeClick && !isExplainDisabled && (e.key === "Enter" || e.key === " ")) {
          e.preventDefault();
          onNodeClick({ id: data.id as string, kind, label });
        }
      }}
      aria-disabled={isInteractive && isExplainDisabled ? true : undefined}
      aria-label={`知识节点：${label}`}
    >
      {/* Left handle — incoming edges (target) */}
      <Handle
        type="target"
        position={Position.Left}
        id="left"
        style={handleStyle}
      />
      {/* Right handle — outgoing edges (source) */}
      <Handle
        type="source"
        position={Position.Right}
        id="right"
        style={handleStyle}
      />
      {/* Kind badge */}
      <span
        style={{
          display: "inline-block",
          fontSize: "9px",
          fontWeight: 700,
          lineHeight: "14px",
          padding: "0 6px",
          borderRadius: "4px",
          background: s.badge,
          color: s.badgeText,
          letterSpacing: "0.03em",
          marginBottom: "4px",
        }}
      >
        {KIND_LABEL[kind] ?? "相关"}
      </span>
      {/* Label */}
      <div
        style={{
          fontSize: "12px",
          fontWeight: 700,
          lineHeight: "1.3",
          color: s.text,
          fontFamily: "var(--font-sans)",
          wordBreak: "break-word",
          overflow: "hidden",
          textOverflow: "ellipsis",
          display: "-webkit-box",
          WebkitLineClamp: 2,
          WebkitBoxOrient: "vertical",
        }}
        title={label}
      >
        {label}
      </div>
      {/* Module — only show if different from label context */}
      {mod && mod !== label ? (
        <div
          style={{
            fontSize: "10px",
            color: "#64748b",
            marginTop: "2px",
            fontFamily: "var(--font-mono)",
            overflow: "hidden",
            textOverflow: "ellipsis",
            whiteSpace: "nowrap",
          }}
        >
          {mod}
        </div>
      ) : null}
    </div>
  );
}

const nodeTypes: NodeTypes = { knowledgeNode: KnowledgeGraphNode };

/* ── Layout helper ── */

interface LayoutResult {
  nodes: Node[];
  edges: Edge[];
  width: number;
  height: number;
}

function computeLayout(
  ksNodes: KSNode[],
  ksEdges: { id: string; source: string; target: string; relation: string; label?: string }[],
  focusNodeId: string,
): LayoutResult {
  const NODE_W = 170;
  const NODE_H = 72;
  const COL_GAP = 100;
  const ROW_GAP = 24;
  const PAD_X = 40;
  const PAD_Y = 32;

  const currentNode = ksNodes.find((n) => n.kind === "current_node");
  const prerequisites = ksNodes.filter((n) => n.kind === "prerequisite");
  const related = ksNodes.filter(
    (n) => n.kind === "next_node" || n.kind === "related_node",
  );

  const cols = [prerequisites, currentNode ? [currentNode] : [], related];
  const maxRows = Math.max(...cols.map((c) => c.length), 1);

  const width = PAD_X * 2 + cols.length * NODE_W + Math.max(0, cols.length - 1) * COL_GAP;
  const height = PAD_Y * 2 + maxRows * NODE_H + Math.max(0, maxRows - 1) * ROW_GAP;

  const positions = new Map<string, { x: number; y: number }>();
  cols.forEach((col, colIdx) => {
    const colX = PAD_X + colIdx * (NODE_W + COL_GAP);
    const colStartY =
      PAD_Y + ((maxRows - col.length) * (NODE_H + ROW_GAP)) / 2;
    col.forEach((node, rowIdx) => {
      positions.set(node.id, {
        x: colX,
        y: colStartY + rowIdx * (NODE_H + ROW_GAP),
      });
    });
  });

  const flowNodes: Node[] = ksNodes.map((n) => {
    const pos = positions.get(n.id) ?? { x: 0, y: 0 };
    return {
      id: n.id,
      type: "knowledgeNode",
      position: pos,
      data: {
        id: n.id,
        kind: n.kind,
        label: n.label,
        module: n.module,
        isCurrent: n.id === focusNodeId || n.kind === "current_node",
      },
      draggable: false,
      selectable: false,
    };
  });

  const flowEdges: Edge[] = ksEdges.map((e) => ({
    id: e.id,
    source: e.source,
    sourceHandle: "right",
    target: e.target,
    targetHandle: "left",
    label: e.label || e.relation,
    type: "smoothstep",
    style: { stroke: "#cbd5e1", strokeWidth: 1.5 },
    labelStyle: {
      fontSize: 9,
      fontFamily: "var(--font-sans)",
      fill: "#64748b",
    },
    labelBgStyle: {
      fill: "#ffffff",
      fillOpacity: 0.85,
    },
    labelBgPadding: [4, 2] as [number, number],
    labelBgBorderRadius: 3,
    animated: false,
  }));

  return { nodes: flowNodes, edges: flowEdges, width, height };
}

/* ── Zoom Toolbar ── */

function ZoomToolbar({ mode }: { mode: "inline" | "fullscreen" }) {
  const { zoomIn, zoomOut, fitView } = useReactFlow();

  if (mode !== "fullscreen") return null;

  return (
    <div
      className="absolute bottom-4 right-4 z-10 flex flex-col gap-1.5 rounded-lg border border-slate-200 bg-white/95 p-1.5 shadow-lg backdrop-blur-sm"
      role="toolbar"
      aria-label="图谱缩放工具"
    >
      <button
        className="flex h-8 w-8 items-center justify-center rounded-md text-slate-600 hover:bg-slate-100 hover:text-slate-900 transition-colors"
        onClick={() => void zoomIn()}
        aria-label="放大"
        type="button"
      >
        <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
          <circle cx="11" cy="11" r="8" />
          <line x1="21" y1="21" x2="16.65" y2="16.65" />
          <line x1="11" y1="8" x2="11" y2="14" />
          <line x1="8" y1="11" x2="14" y2="11" />
        </svg>
      </button>
      <button
        className="flex h-8 w-8 items-center justify-center rounded-md text-slate-600 hover:bg-slate-100 hover:text-slate-900 transition-colors"
        onClick={() => void zoomOut()}
        aria-label="缩小"
        type="button"
      >
        <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
          <circle cx="11" cy="11" r="8" />
          <line x1="21" y1="21" x2="16.65" y2="16.65" />
          <line x1="8" y1="11" x2="14" y2="11" />
        </svg>
      </button>
      <button
        className="flex h-8 w-8 items-center justify-center rounded-md text-slate-600 hover:bg-slate-100 hover:text-slate-900 transition-colors"
        onClick={() => void fitView({ padding: 0.15, maxZoom: 1.2 })}
        aria-label="复位"
        type="button"
      >
        <RotateCcw size={16} />
      </button>
    </div>
  );
}

/* ── Edge highlighting helper ── */

function getConnectedEdges(
  hoveredNodeId: string | null,
  edges: Edge[],
): Set<string> {
  if (!hoveredNodeId) return new Set();
  const connected = new Set<string>();
  for (const edge of edges) {
    if (edge.source === hoveredNodeId || edge.target === hoveredNodeId) {
      connected.add(edge.id);
    }
  }
  return connected;
}

/* ── Empty state ── */

function EmptyGraphState() {
  return (
    <div className="flex flex-col items-center justify-center h-full text-center text-slate-500 text-xs p-6">
      <div className="mb-2 text-slate-300">
        <svg width="32" height="32" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round">
          <circle cx="12" cy="12" r="10" />
          <path d="M12 8v4" />
          <path d="M12 16h.01" />
        </svg>
      </div>
      <p className="m-0 font-semibold">当前学习节点暂无可展示的知识结构</p>
    </div>
  );
}

/* ── Too many nodes hint ── */

function TooManyNodesHint({ count }: { count: number }) {
  return (
    <div className="absolute top-2 left-1/2 -translate-x-1/2 z-10 rounded-full bg-amber-50 border border-amber-200 px-3 py-1 text-[10px] font-semibold text-amber-700 shadow-sm">
      节点较多（{count} 个），建议全屏查看
    </div>
  );
}

/* ── Inner graph component (needs ReactFlowProvider) ── */

function KnowledgeStructureGraphInner({
  content,
  mode,
  onExplainNode,
  isGenerating,
}: {
  content: KnowledgeStructureContent;
  mode: "inline" | "fullscreen";
  onExplainNode?: (node: { id: string; kind: string; label: string }) => void;
  isGenerating?: boolean;
}) {
  const { nodes: ksNodes, edges: ksEdges, focusNodeId } = content;
  const [hoveredNodeId, setHoveredNodeId] = useState<string | null>(null);

  const layout = useMemo(
    () => computeLayout(ksNodes, ksEdges, focusNodeId),
    [ksNodes, ksEdges, focusNodeId],
  );

  const connectedEdgeIds = useMemo(
    () => getConnectedEdges(hoveredNodeId, layout.edges),
    [hoveredNodeId, layout.edges],
  );

  const handleNodeClick = useCallback(
    (node: { id: string; kind: string; label: string }) => {
      if (isGenerating) return;
      onExplainNode?.(node);
    },
    [onExplainNode, isGenerating],
  );

  // Empty state
  if (!ksNodes || ksNodes.length === 0) {
    return <EmptyGraphState />;
  }

  // Single node — hide edge labels and highlights
  const isSingleNode = ksNodes.length === 1;

  // Too many nodes hint
  const showTooManyHint = ksNodes.length > 15 && mode === "inline";

  // Apply hover-based edge highlighting
  const enrichedEdges = layout.edges.map((edge) => ({
    ...edge,
    style: {
      ...edge.style,
      stroke:
        !isSingleNode && hoveredNodeId && connectedEdgeIds.has(edge.id)
          ? "#2563eb"
          : (edge.style as React.CSSProperties)?.stroke ?? "#cbd5e1",
      strokeWidth:
        !isSingleNode && hoveredNodeId && connectedEdgeIds.has(edge.id)
          ? 2.5
          : 1.5,
      transition: "stroke 0.15s ease, stroke-width 0.15s ease",
    },
  }));

  // Enrich nodes with hover state and click handler
  const enrichedNodes = layout.nodes.map((node) => ({
    ...node,
    data: {
      ...node.data,
      _isHovered: node.id === hoveredNodeId,
      _onNodeClick: onExplainNode ? handleNodeClick : undefined,
      _isExplainDisabled: Boolean(isGenerating),
    },
  }));

  const height = mode === "fullscreen" ? "100%" : Math.max(280, layout.height + 24);

  return (
    <div
      className="knowledge-structure-graph relative"
      style={{ width: "100%", height }}
      onMouseLeave={() => setHoveredNodeId(null)}
    >
      {showTooManyHint && <TooManyNodesHint count={ksNodes.length} />}
      <ReactFlow
        nodes={enrichedNodes}
        edges={enrichedEdges}
        nodeTypes={nodeTypes}
        fitView
        fitViewOptions={{ padding: 0.15, maxZoom: 1.2 }}
        proOptions={{ hideAttribution: true }}
        nodesDraggable={false}
        nodesConnectable={false}
        elementsSelectable={false}
        panOnDrag={mode === "fullscreen"}
        zoomOnScroll={mode === "fullscreen"}
        zoomOnPinch={mode === "fullscreen"}
        zoomOnDoubleClick={mode === "fullscreen"}
        preventScrolling={mode === "fullscreen"}
        minZoom={0.3}
        maxZoom={1.5}
        style={{ background: "transparent" }}
        onNodeMouseEnter={(_event, node) => {
          if (!isSingleNode) setHoveredNodeId(node.id);
        }}
        onNodeMouseLeave={() => {
          setHoveredNodeId(null);
        }}
      >
        <Background
          gap={20}
          size={1}
          color="#e2e8f0"
          style={{ opacity: 0.5 }}
        />
        {mode === "fullscreen" && (
          <Controls
            showInteractive={false}
            className="!hidden"
          />
        )}
      </ReactFlow>
      <ZoomToolbar mode={mode} />
    </div>
  );
}

/* ── Main component with provider ── */

export type KnowledgeStructureGraphMode = "inline" | "fullscreen";

export default function KnowledgeStructureGraph({
  content,
  mode = "inline",
  onExplainNode,
  isGenerating = false,
}: {
  content: KnowledgeStructureContent;
  mode?: KnowledgeStructureGraphMode;
  onExplainNode?: (node: { id: string; kind: string; label: string }) => void;
  isGenerating?: boolean;
}) {
  return (
    <ReactFlowProvider>
      <KnowledgeStructureGraphInner
        content={content}
        mode={mode}
        onExplainNode={onExplainNode}
        isGenerating={isGenerating}
      />
    </ReactFlowProvider>
  );
}
