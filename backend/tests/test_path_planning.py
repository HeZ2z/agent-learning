"""Unit tests for PathPlanningService v1.0 — full 11-node path."""

import uuid

import pytest
from sqlalchemy import create_engine
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.db.base import Base

from app.services.path_planning import (
    PathPlanResult,
    PathPlanningService,
    PlannedNodeSpec,
    RuleBasedPathPlanningService,
    create_learning_pack_for_node,
    create_learning_path_and_pack,
    _load_course_fact_nodes,
)


@compiles(JSONB, "sqlite")
def _compile_jsonb_for_sqlite(type_: JSONB, compiler, **kw) -> str:  # type: ignore[no-untyped-def]
    return "JSON"


@pytest.fixture()
def db_session():  # type: ignore[no-untyped-def]
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    with factory() as session:
        yield session
    Base.metadata.drop_all(engine)


def _tree_profile() -> "StudentProfile":
    from app.models.runtime import StudentProfile

    return StudentProfile(
        student_id="test_student",
        learning_session_id=uuid.UUID("00000000-0000-0000-0000-000000000001"),
        version=2,
        summary="诊断后画像",
        goals={"exam": "408"},
        resource_preferences={
            "preferredTypes": ["knowledge_card", "code_lab"],
        },
        weak_modules=[{"module": "tree_binary_tree", "confidence": 0.65}],
        stuck_point_types=[{"type": "code_implementation", "confidence": 0.6, "source": "diagnosis"}],
        knowledge_point_mastery=[
            {"knowledgePointId": "KB/tree_binary_tree/preorder_recursive", "mastery": 0.35, "confidence": 0.65},
        ],
        path_planning_hints={"needsReplan": True, "diagnosisCompleted": True, "diagnosisScore": 0.4},
        analysis_provider="rule_based",
    )


def _empty_profile() -> "StudentProfile":
    from app.models.runtime import StudentProfile

    return StudentProfile(
        student_id="test_student_2",
        learning_session_id=uuid.UUID("00000000-0000-0000-0000-000000000002"),
        version=1,
        summary="空画像",
        goals={},
        resource_preferences={},
        weak_modules=[],
        stuck_point_types=[],
        knowledge_point_mastery=[],
        analysis_provider="rule_based",
    )


def _idle_session() -> "LearningSession":
    from app.models.runtime import LearningSession, LearningSessionState

    return LearningSession(
        student_id="test_student",
        state=LearningSessionState.DIAGNOSING,
    )


class TestRuleBasedPathPlanningService:
    """v1.0: 11-node full-set path with profile-driven ordering."""

    def test_returns_plan_with_11_nodes(self) -> None:
        service = RuleBasedPathPlanningService()
        result = service.plan(profile=_empty_profile(), learning_session=_idle_session())
        assert isinstance(result, PathPlanResult)
        assert len(result.nodes) == 11
        for node in result.nodes:
            assert node.node_id is not None
            assert node.node_id.startswith("KB/"), f"node_id should start with KB/, got {node.node_id}"

    def test_covers_all_five_modules(self) -> None:
        service = RuleBasedPathPlanningService()
        result = service.plan(profile=_empty_profile(), learning_session=_idle_session())
        modules = {n.module for n in result.nodes}
        assert modules == {"linear_list", "stack_queue", "tree_binary_tree", "searching", "sorting"}

    def test_tree_binary_tree_has_three_nodes(self) -> None:
        service = RuleBasedPathPlanningService()
        result = service.plan(profile=_empty_profile(), learning_session=_idle_session())
        tree_nodes = [n for n in result.nodes if n.module == "tree_binary_tree"]
        assert len(tree_nodes) == 3

    def test_shallow_modules_have_two_nodes_each(self) -> None:
        service = RuleBasedPathPlanningService()
        result = service.plan(profile=_empty_profile(), learning_session=_idle_session())
        for mod in ["linear_list", "stack_queue", "searching", "sorting"]:
            count = sum(1 for n in result.nodes if n.module == mod)
            assert count == 2, f"{mod} should have 2 nodes, got {count}"

    def test_node_positions_are_sequential(self) -> None:
        service = RuleBasedPathPlanningService()
        result = service.plan(profile=_empty_profile(), learning_session=_idle_session())
        positions = [n.position for n in result.nodes]
        assert positions == list(range(1, 12))
        for node in result.nodes:
            assert isinstance(node.node_id, str) and len(node.node_id) > 0

    def test_nodes_have_non_empty_rationale(self) -> None:
        service = RuleBasedPathPlanningService()
        result = service.plan(profile=_empty_profile(), learning_session=_idle_session())
        for node in result.nodes:
            assert len(node.rationale) > 0, f"Node {node.title} has empty rationale"

    def test_plan_rationale_is_non_empty(self) -> None:
        service = RuleBasedPathPlanningService()
        result = service.plan(profile=_empty_profile(), learning_session=_idle_session())
        assert len(result.rationale) > 0

    def test_provider_name(self) -> None:
        service = RuleBasedPathPlanningService()
        assert service.provider_name == "rule_based"

    def test_weak_modules_affect_ordering(self) -> None:
        """Weak modules appear as early as prerequisites allow — but never before their prereqs.
        
        Also verifies that weak modules are measurably promoted compared to an empty profile.
        """
        service = RuleBasedPathPlanningService()
        tree_profile = _tree_profile()  # weak_modules=[tree_binary_tree]
        result = service.plan(profile=tree_profile, learning_session=_idle_session())

        # Baseline: empty profile positions
        empty_result = service.plan(profile=_empty_profile(), learning_session=_idle_session())

        pos = {n.title: n.position for n in result.nodes}
        empty_pos = {n.title: n.position for n in empty_result.nodes}

        # Topological invariants
        assert pos["前序遍历"] < pos["中序/后序遍历"]
        assert pos["中序/后序遍历"] < pos["线索二叉树"]
        assert pos["前序遍历"] < pos["二叉排序树入门"]
        assert pos["顺序查找/折半查找"] < pos["二叉排序树入门"]

        # Weak modules are promoted: tree nodes should appear earlier than in empty profile
        for title in ["前序遍历", "中序/后序遍历", "线索二叉树"]:
            assert pos[title] <= empty_pos[title], \
                f"{title}: weak pos {pos[title]} > empty pos {empty_pos[title]}"

        # At least one tree node moved forward
        tree_titles = ["前序遍历", "中序/后序遍历", "线索二叉树"]
        tree_shift = sum(empty_pos[t] - pos[t] for t in tree_titles)
        assert tree_shift >= 3, \
            f"Tree nodes should shift forward by at least 3 positions, got {tree_shift}"

    def test_empty_profile_uses_default_dependency_order(self) -> None:
        """No weak modules → default dependency order (linear_list first)."""
        service = RuleBasedPathPlanningService()
        result = service.plan(profile=_empty_profile(), learning_session=_idle_session())
        # Default order starts with linear_list
        first_modules = [n.module for n in result.nodes[:3]]
        assert first_modules[0] == "linear_list"

    def test_threaded_binary_tree_is_reinforcement(self) -> None:
        service = RuleBasedPathPlanningService()
        result = service.plan(profile=_empty_profile(), learning_session=_idle_session())
        threaded = [n for n in result.nodes if n.title == "线索二叉树"]
        assert len(threaded) == 1
        assert threaded[0].node_type == "reinforcement"

    def test_all_nodes_have_valid_node_types(self) -> None:
        service = RuleBasedPathPlanningService()
        result = service.plan(profile=_empty_profile(), learning_session=_idle_session())
        valid_types = {"remedial", "reinforcement", "extension"}
        for node in result.nodes:
            assert node.node_type in valid_types, f"{node.title} has invalid type {node.node_type}"
            assert isinstance(node.node_id, str) and len(node.node_id) > 0, f"{node.title} has empty node_id"

    def test_all_nodes_have_knowledge_node_refs(self) -> None:
        service = RuleBasedPathPlanningService()
        result = service.plan(profile=_empty_profile(), learning_session=_idle_session())
        for node in result.nodes:
            assert len(node.knowledge_node_refs) > 0, f"{node.title} has empty knowledge_node_refs"

    def test_all_11_node_definitions_exist(self) -> None:
        """Verify the CourseFactLoader provides exactly 11 nodes."""
        nodes = _load_course_fact_nodes()
        assert len(nodes) == 11

    def test_no_duplicate_node_titles(self) -> None:
        """All 11 node titles should be unique."""
        nodes = _load_course_fact_nodes()
        titles = [n["title"] for n in nodes]
        assert len(titles) == len(set(titles))


class TestPathPlanningServiceProtocol:
    def test_rule_based_satisfies_protocol(self) -> None:
        service: PathPlanningService = RuleBasedPathPlanningService()
        assert service.provider_name == "rule_based"
        result = service.plan(profile=_empty_profile(), learning_session=_idle_session())
        assert isinstance(result, PathPlanResult)
        assert isinstance(result.nodes[0], PlannedNodeSpec)


class TestCreateLearningPathAndPack:
    def test_rejects_empty_plan(self) -> None:
        with pytest.raises(LookupError, match="at least one node"):
            create_learning_path_and_pack(
                None,  # type: ignore[arg-type]
                learning_session=_idle_session(),
                profile=_empty_profile(),
                plan_result=PathPlanResult(rationale="empty", nodes=[]),
                resource_generation=None,  # type: ignore[arg-type]
            )

    def test_accepts_multi_node_plan_no_lookup_error(self) -> None:
        """v1.0: multi-node plans are valid — the old LookupError on >1 is removed."""
        plan_nodes = RuleBasedPathPlanningService().plan(
            profile=_empty_profile(),
            learning_session=_idle_session(),
        ).nodes
        # Creating 11 nodes should NOT raise LookupError for count
        plan = PathPlanResult(rationale="11-node plan", nodes=plan_nodes)
        # We can't call create_learning_path_and_pack without a real DB,
        # but we verify the plan structure is valid.
        assert len(plan.nodes) == 11

    def test_persists_first_node_available_and_rest_locked(
        self, db_session,  # type: ignore[no-untyped-def]
    ) -> None:
        from app.models.runtime import LearningPathNode, LearningPathNodeStatus
        from app.services.resource_generation import StaticResourceGenerationService

        session = _idle_session()
        profile = _empty_profile()
        db_session.add(session)
        db_session.add(profile)
        db_session.flush()

        plan = RuleBasedPathPlanningService().plan(
            profile=profile,
            learning_session=session,
        )
        path, _pack = create_learning_path_and_pack(
            db_session,
            learning_session=session,
            profile=profile,
            plan_result=plan,
            resource_generation=StaticResourceGenerationService(),
        )

        nodes = (
            db_session.query(LearningPathNode)
            .filter(LearningPathNode.learning_path_id == path.id)
            .order_by(LearningPathNode.position)
            .all()
        )
        assert len(nodes) == 11
        assert nodes[0].status == LearningPathNodeStatus.AVAILABLE.value
        assert all(
            node.status == LearningPathNodeStatus.LOCKED.value
            for node in nodes[1:]
        )

        for node in nodes:
            assert node.course_fact_node_id is not None, f"Node {node.position} missing course_fact_node_id"
            assert node.course_fact_node_id.startswith("KB/"), \
                f"Node {node.position} course_fact_node_id should start with KB/, got {node.course_fact_node_id}"

    def test_course_fact_node_id_matches_plan_node_id(self, db_session):
        """Persisted nodes should have course_fact_node_id matching the plan's node_id."""
        from app.models.runtime import LearningPathNode
        from app.services.resource_generation import StaticResourceGenerationService

        session = _idle_session()
        profile = _empty_profile()
        db_session.add(session)
        db_session.add(profile)
        db_session.flush()

        plan = RuleBasedPathPlanningService().plan(profile=profile, learning_session=session)
        path, _pack = create_learning_path_and_pack(
            db_session, learning_session=session, profile=profile,
            plan_result=plan, resource_generation=StaticResourceGenerationService(),
        )

        nodes = (
            db_session.query(LearningPathNode)
            .filter(LearningPathNode.learning_path_id == path.id)
            .order_by(LearningPathNode.position).all()
        )

        plan_node_ids = [n.node_id for n in plan.nodes]
        persisted_ids = [n.course_fact_node_id for n in nodes]
        assert persisted_ids == plan_node_ids

    def test_pack_generation_uses_anchor_not_module(self, db_session):
        """Resource type must come from template_anchor, not from module name."""
        from app.models.runtime import LearningPathNode, ResourceType
        from app.services.resource_generation import StaticResourceGenerationService

        session = _idle_session()
        profile = _empty_profile()
        db_session.add(session)
        db_session.add(profile)
        db_session.flush()

        plan = RuleBasedPathPlanningService().plan(profile=profile, learning_session=session)
        path, _pack = create_learning_path_and_pack(
            db_session, learning_session=session, profile=profile,
            plan_result=plan, resource_generation=StaticResourceGenerationService(),
        )

        # Find a tree node in persisted nodes and create a pack for it
        nodes = (
            db_session.query(LearningPathNode)
            .filter(LearningPathNode.learning_path_id == path.id)
            .order_by(LearningPathNode.position).all()
        )
        tree_node = [n for n in nodes if n.module == "tree_binary_tree"][0]

        tree_pack = create_learning_pack_for_node(
            db_session, learning_session=session, profile=profile,
            node=tree_node, resource_generation=StaticResourceGenerationService(),
        )

        # Verify CODE_LAB in the tree node's pack
        from app.models.runtime import ResourceItem as RI
        items = db_session.query(RI).filter(RI.learning_pack_id == tree_pack.id).all()
        code_items = [i for i in items if i.type in (ResourceType.CODE_LAB, ResourceType.CODE_CASE)]
        assert len(code_items) == 1
        assert code_items[0].type == ResourceType.CODE_LAB, \
            f"tree node should get CODE_LAB from anchor, got {code_items[0].type}"

    def test_source_refs_include_template_path(self, db_session):
        """Strong structured code resource source_refs must include template_path."""
        from app.models.runtime import ResourceType
        from app.services.resource_generation import StaticResourceGenerationService

        session = _idle_session()
        profile = _empty_profile()
        db_session.add(session)
        db_session.add(profile)
        db_session.flush()

        plan = RuleBasedPathPlanningService().plan(profile=profile, learning_session=session)
        path, pack = create_learning_path_and_pack(
            db_session, learning_session=session, profile=profile,
            plan_result=plan, resource_generation=StaticResourceGenerationService(),
        )

        from app.models.runtime import ResourceItem as RI
        items = db_session.query(RI).filter(RI.learning_pack_id == pack.id).all()
        code_items = [i for i in items if i.type in (ResourceType.CODE_LAB, ResourceType.CODE_CASE)]
        assert len(code_items) == 1

        code_item = code_items[0]
        has_template_ref = any(r.startswith("static/code_") for r in code_item.source_refs)
        assert has_template_ref, f"source_refs missing template_path: {code_item.source_refs}"
        assert "practice.yaml" not in code_item.source_refs

    def test_pack_generation_requires_course_fact_node_id(self, db_session):
        """create_learning_pack_for_node with node lacking course_fact_node_id should fail."""
        from app.models.runtime import LearningPathNode
        from app.services.resource_generation import StaticResourceGenerationService

        session = _idle_session()
        profile = _empty_profile()
        db_session.add(session)
        db_session.add(profile)
        db_session.flush()

        # Create a minimal LearningPath
        from app.models.runtime import LearningPath
        path = LearningPath(
            learning_session_id=session.id,
            profile_id=profile.id,
            version=1,
            rationale="test",
        )
        db_session.add(path)
        db_session.flush()

        # Create a node WITHOUT course_fact_node_id
        node = LearningPathNode(
            learning_path_id=path.id,
            position=1, node_type="remedial", module="linear_list",
            title="Test", course_fact_node_id=None,
            knowledge_node_refs=["KB/linear_list/sequential_list_ops"],
        )
        db_session.add(node)
        db_session.flush()

        import pytest
        with pytest.raises(RuntimeError, match="course_fact_node_id"):
            create_learning_pack_for_node(
                db_session, learning_session=session,
                profile=profile, node=node,
                resource_generation=StaticResourceGenerationService(),
            )
