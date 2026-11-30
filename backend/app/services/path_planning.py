"""Path planning service boundary.

Defines the Protocol that separates learning path decisions from path
persistence, and a rule-based implementation for v1.0 that generates
the full 11-node learning path across all five main-path modules.

Node definitions are read from CourseFactLoader (single source of truth);
the hardcoded _ALL_11_NODES list has been removed.
"""

from dataclasses import dataclass
from heapq import heappush, heappop
from typing import Protocol

from sqlalchemy.orm import Session

from app.models.runtime import (
    LearningPack,
    LearningPackStatus,
    LearningPath,
    LearningPathNode,
    LearningPathNodeStatus,
    ResourceItem,
    ResourceType,
    StudentProfile,
    LearningSession,
)


@dataclass(frozen=True)
class PlannedNodeSpec:
    node_id: str
    position: int
    node_type: str  # "remedial" | "reinforcement" | "extension"
    module: str
    title: str
    knowledge_node_refs: list[str]
    rationale: str


@dataclass(frozen=True)
class PathPlanResult:
    rationale: str
    nodes: list[PlannedNodeSpec]


class PathPlanningService(Protocol):
    provider_name: str

    def plan(
        self,
        *,
        profile: StudentProfile,
        learning_session: LearningSession,
    ) -> PathPlanResult:
        ...


# ── Internal helpers ─────────────────────────────────────────────────

def _load_course_fact_nodes() -> list[dict]:
    """Load all 11 node definitions from the CourseFactLoader.

    Returns a list of dicts suitable for path-planning sorting.
    Each dict has: node_id, node_type, module, title,
    knowledge_node_refs, rationale, prerequisite_indices (index-based).
    """
    from app.services.course_fact_loader import get_course_fact_loader

    loader = get_course_fact_loader()
    fact_nodes = loader.all_nodes()

    # Build node_id → index mapping for prerequisite resolution
    id_to_idx: dict[str, int] = {}
    idx = 0
    for fn in fact_nodes:
        id_to_idx[fn.node_id] = idx
        idx += 1

    result: list[dict] = []
    for fn in fact_nodes:
        prereq_indices: list[int] = []
        for pid in fn.prerequisite_node_ids:
            pi = id_to_idx.get(pid)
            if pi is not None:
                prereq_indices.append(pi)

        result.append({
            "node_id": fn.node_id,
            "node_type": fn.node_type,
            "module": fn.module,
            "title": fn.title,
            "knowledge_node_refs": list(fn.knowledge_node_refs),
            "rationale": f"{fn.title}是{fn.module}模块的核心知识点。",
            "prerequisite_indices": prereq_indices,
        })

    return result


def _extract_weak_modules(profile: StudentProfile) -> set[str]:
    """Extract weak module names from the profile."""
    weak: set[str] = set()
    for wm in (profile.weak_modules or []):
        mod = wm.get("module", "") if isinstance(wm, dict) else str(wm)
        if mod:
            weak.add(mod)
    return weak


# ── Rule-based implementation (v1.0 full 11-node set) ───────────────

class RuleBasedPathPlanningService:
    provider_name = "rule_based"

    def plan(
        self,
        *,
        profile: StudentProfile,
        learning_session: LearningSession,
    ) -> PathPlanResult:
        """Generate the full 11-node path with priority-driven topological sort.

        Uses Kahn's algorithm with a priority queue:
        - Nodes from weak_modules get priority 0 (promoted)
        - Other nodes get priority 1 (natural order)
        - Within the same priority band, lower default index comes first.

        This naturally promotes weak-module nodes as far forward as their
        prerequisites allow, without ever violating the dependency chain.
        """
        all_nodes = _load_course_fact_nodes()
        n = len(all_nodes)
        weak_modules = _extract_weak_modules(profile)

        # Build adjacency: prereqs[i] = nodes that i depends on
        # dependents[i] = nodes that depend on i
        prereqs: list[set[int]] = [set() for _ in range(n)]
        dependents: list[set[int]] = [set() for _ in range(n)]
        for i, node in enumerate(all_nodes):
            for pi in node["prerequisite_indices"]:
                if 0 <= pi < n:
                    prereqs[i].add(pi)
                    dependents[pi].add(i)

        # Kahn's algorithm with priority queue
        # Priority: (is_non_weak, default_index)
        #   is_non_weak = 0 for weak modules (higher priority → popped first)
        #   is_non_weak = 1 for non-weak
        in_degree = [len(prereqs[i]) for i in range(n)]
        heap: list[tuple[int, int, int]] = []  # (is_non_weak, default_index, node_index)

        for i in range(n):
            if in_degree[i] == 0:
                is_non_weak = 0 if all_nodes[i]["module"] in weak_modules else 1
                heappush(heap, (is_non_weak, i, i))

        sorted_order: list[int] = []
        while heap:
            _, _, idx = heappop(heap)
            sorted_order.append(idx)
            for dep in dependents[idx]:
                in_degree[dep] -= 1
                if in_degree[dep] == 0:
                    is_non_weak = 0 if all_nodes[dep]["module"] in weak_modules else 1
                    heappush(heap, (is_non_weak, dep, dep))

        # If there are remaining nodes (should not happen with our DAG),
        # append them in default order.
        if len(sorted_order) < n:
            for i in range(n):
                if i not in sorted_order:
                    sorted_order.append(i)

        final_nodes = [all_nodes[i] for i in sorted_order]

        # Verify invariant: no node appears before its prerequisites
        pos = {i: p for p, i in enumerate(sorted_order)}
        for i, node in enumerate(all_nodes):
            for pi in node["prerequisite_indices"]:
                assert pos[pi] < pos[i], (
                    f"Topological sort invariant broken: "
                    f"node {i} ({node['title']}) before prerequisite {pi}"
                )

        if weak_modules:
            rationale_parts = [
                f"诊断发现薄弱模块：{', '.join(sorted(weak_modules))}。",
                "薄弱模块节点在前置依赖允许范围内优先推荐。",
            ]
        else:
            rationale_parts = [
                "未发现显著薄弱模块，按课程依赖顺序排列。",
            ]

        first = final_nodes[0]
        rationale_parts.append(
            f"首推节点为「{first['title']}」（{first['module']}），"
            f"后续节点按前置依赖和课程进度依次解锁。"
        )

        nodes = [
            PlannedNodeSpec(
                node_id=n["node_id"],
                position=i + 1,
                node_type=n["node_type"],
                module=n["module"],
                title=n["title"],
                knowledge_node_refs=list(n["knowledge_node_refs"]),
                rationale=n["rationale"],
            )
            for i, n in enumerate(final_nodes)
        ]

        return PathPlanResult(
            rationale="".join(rationale_parts),
            nodes=nodes,
        )


# ── Persistence helpers ─────────────────────────────────────────────

def create_learning_path_and_pack(
    db: Session,
    *,
    learning_session: LearningSession,
    profile: StudentProfile,
    plan_result: PathPlanResult,
    resource_generation: "ResourceGenerationService",
) -> tuple[LearningPath, LearningPack]:
    """Persist the full N-node LearningPath and generate a pack for the first node.

    All nodes from plan_result are persisted. Only the first (recommended) node
    gets an immediate LearningPack. Subsequent packs are generated on node advance.
    """
    if not plan_result.nodes:
        raise LookupError("path plan must contain at least one node")

    path = LearningPath(
        learning_session_id=learning_session.id,
        profile_id=profile.id,
        version=1,
        rationale=plan_result.rationale,
    )
    db.add(path)
    db.flush()

    # Persist all nodes
    nodes: list[LearningPathNode] = []
    for spec in plan_result.nodes:
        node = LearningPathNode(
            learning_path_id=path.id,
            position=spec.position,
            node_type=spec.node_type,
            module=spec.module,
            title=spec.title,
            knowledge_node_refs=list(spec.knowledge_node_refs),
            rationale=spec.rationale,
            course_fact_node_id=spec.node_id,
        )
        db.add(node)
        nodes.append(node)
    db.flush()

    for index, node in enumerate(nodes):
        node.status = (
            LearningPathNodeStatus.AVAILABLE.value
            if index == 0
            else LearningPathNodeStatus.LOCKED.value
        )

    first_node = nodes[0]
    pack = create_learning_pack_for_node(
        db,
        learning_session=learning_session,
        profile=profile,
        node=first_node,
        resource_generation=resource_generation,
    )
    return path, pack


def create_learning_pack_for_node(
    db: Session,
    *,
    learning_session: LearningSession,
    profile: StudentProfile,
    node: LearningPathNode,
    resource_generation: "ResourceGenerationService",
) -> LearningPack:
    """Create a ready learning pack for a single path node.

    Precondition validation (anchor lookup, resource type mapping) happens
    BEFORE any DB writes, so a precondition failure never leaves half-baked
    rows in the current transaction.
    """
    # ── 1. Validate course_fact_node_id and lookup anchor FIRST ──────────
    from app.services.course_fact_loader import get_course_fact_loader, CourseResourceType

    loader = get_course_fact_loader()
    if node.course_fact_node_id is None:
        raise RuntimeError(
            f"LearningPathNode {node.id} has no course_fact_node_id; "
            f"cannot determine resource type"
        )
    fact_node = loader.get_node(node.course_fact_node_id)
    if fact_node is None:
        raise RuntimeError(
            f"CourseFactNode '{node.course_fact_node_id}' not found in loader"
        )
    anchor = fact_node.template_anchor
    if anchor is None:
        raise RuntimeError(
            f"CourseFactNode '{node.course_fact_node_id}' has no template_anchor; "
            f"learning pack generation requires a strong structured code resource"
        )

    _COURSE_TO_RUNTIME = {
        CourseResourceType.CODE_LAB: ResourceType.CODE_LAB,
        CourseResourceType.CODE_CASE: ResourceType.CODE_CASE,
    }
    resource_type = _COURSE_TO_RUNTIME[anchor.resource_type]

    # ── 2. Generate note/card/quiz ──────────────────────────────────────
    weak_modules = [
        wm.get("module", "") if isinstance(wm, dict) else str(wm)
        for wm in (profile.weak_modules or [])
    ]
    stuck_types = [
        st.get("type", "") if isinstance(st, dict) else str(st)
        for st in (profile.stuck_point_types or [])
    ]

    result = resource_generation.generate_initial_pack(
        profile_summary=profile.summary or "",
        weak_modules=weak_modules,
        stuck_point_types=stuck_types,
        learning_node_title=node.title,
        module=node.module,
        knowledge_node_refs=list(node.knowledge_node_refs),
        source_refs=list(node.knowledge_node_refs),
    )

    # ── 3. Create LearningPack ──────────────────────────────────────────
    pack = LearningPack(
        learning_session_id=learning_session.id,
        learning_path_node_id=node.id,
        version=1,
        status=LearningPackStatus.READY,
        generation_source=result.generation_source,
        fallback_reason=result.fallback_reason,
    )
    db.add(pack)
    db.flush()

    # ── 4. Add note/card/quiz resources ─────────────────────────────────
    for position, resource in enumerate(result.resources, start=1):
        content = dict(resource.content)
        content["summary"] = resource.summary
        db.add(
            ResourceItem(
                learning_pack_id=pack.id,
                position=position,
                type=resource.type,
                title=resource.title,
                content=content,
                source_refs=list(resource.source_refs),
            )
        )

    # ── 5. Add strong structured code resource (anchor already validated) ─
    if resource_type == ResourceType.CODE_LAB:
        title = f"{node.title}函数补全"
        content = {
            "prompt": f"完成 {node.title} 相关的代码实现。",
            "functionSignature": "def solution() -> None:",
        }
    else:  # CODE_CASE
        title = f"{node.title}代码案例"
        content = {
            "prompt": f"阅读并理解 {node.title} 的相关代码。",
        }

    source_refs = [anchor.template_path] + list(node.knowledge_node_refs)

    db.add(
        ResourceItem(
            learning_pack_id=pack.id,
            position=len(result.resources) + 1,
            type=resource_type,
            title=title,
            content=content,
            source_refs=source_refs,
        )
    )
    db.flush()

    return pack
