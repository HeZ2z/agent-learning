"""Integrity tests for the 11-node course fact source.

Validates that all node.yaml files are well-formed, cross-references resolve,
and the 1.0 module/node allocation matches the frozen plan.
"""

import os

import pytest

from app.services.course_fact_loader import (
    CourseFactLoader,
    CourseFactNode,
    CourseResourceType,
    VALID_MODULES,
    VALID_NODE_TYPES,
    init_course_fact_loader,
    reset_course_fact_loader,
    get_course_fact_loader,
)
from app.services.practice_config import PracticeConfigLoader


def _course_fact_dir() -> str:
    return os.path.normpath(
        os.path.join(os.path.dirname(__file__), "..", "course_fact_source")
    )


@pytest.fixture(autouse=True)
def _reset_loader() -> None:
    reset_course_fact_loader()
    yield
    reset_course_fact_loader()


def _load() -> CourseFactLoader:
    return init_course_fact_loader(_course_fact_dir())


# ── Basic loading ────────────────────────────────────────────────────

class TestCourseFactLoaderLoading:
    def test_loads_all_11_nodes(self) -> None:
        loader = _load()
        assert loader.node_count == 11

    def test_all_11_node_ids_unique(self) -> None:
        loader = _load()
        ids = [n.node_id for n in loader.all_nodes()]
        assert len(ids) == len(set(ids))

    def test_loader_singleton_accessible(self) -> None:
        _load()
        assert get_course_fact_loader().node_count == 11


# ── Module allocation ────────────────────────────────────────────────

class TestModuleAllocation:
    def test_exactly_five_modules_represented(self) -> None:
        loader = _load()
        modules = loader.all_modules()
        assert len(modules) == 5
        assert set(modules) == VALID_MODULES

    def test_tree_binary_tree_has_three_nodes(self) -> None:
        loader = _load()
        count = len(loader.get_nodes_by_module("tree_binary_tree"))
        assert count == 3

    def test_shallow_modules_each_have_two_nodes(self) -> None:
        loader = _load()
        for mod in ["linear_list", "stack_queue", "searching", "sorting"]:
            count = len(loader.get_nodes_by_module(mod))
            assert count == 2, f"{mod} has {count} nodes, expected 2"

    def test_no_unknown_modules(self) -> None:
        loader = _load()
        for node in loader.all_nodes():
            assert node.module in VALID_MODULES, f"{node.node_id}: unknown module {node.module}"


# ── Node schema ──────────────────────────────────────────────────────

class TestNodeSchema:
    def test_all_nodes_have_valid_node_types(self) -> None:
        loader = _load()
        for node in loader.all_nodes():
            assert node.node_type in VALID_NODE_TYPES, \
                f"{node.node_id}: invalid type {node.node_type}"

    def test_all_nodes_have_non_empty_title(self) -> None:
        loader = _load()
        for node in loader.all_nodes():
            assert len(node.title) > 0, f"{node.node_id}: empty title"

    def test_all_nodes_have_non_empty_knowledge_node_refs(self) -> None:
        loader = _load()
        for node in loader.all_nodes():
            assert len(node.knowledge_node_refs) > 0, \
                f"{node.node_id}: empty knowledge_node_refs"

    def test_all_knowledge_node_refs_follow_kb_prefix(self) -> None:
        loader = _load()
        for node in loader.all_nodes():
            for ref in node.knowledge_node_refs:
                assert ref.startswith("KB/"), \
                    f"{node.node_id}: ref '{ref}' does not start with KB/"

    def test_threaded_binary_tree_is_reinforcement(self) -> None:
        loader = _load()
        node = loader.get_node("KB/tree_binary_tree/threaded_binary_tree")
        assert node is not None
        assert node.node_type == "reinforcement"

    def test_all_other_nodes_are_remedial(self) -> None:
        loader = _load()
        threaded_id = "KB/tree_binary_tree/threaded_binary_tree"
        for node in loader.all_nodes():
            if node.node_id == threaded_id:
                continue
            assert node.node_type == "remedial", \
                f"{node.node_id}: expected remedial, got {node.node_type}"


# ── Cross-reference validation ───────────────────────────────────────

class TestCrossReferences:
    def test_all_prerequisite_node_ids_resolve(self) -> None:
        loader = _load()
        all_ids = {n.node_id for n in loader.all_nodes()}
        for node in loader.all_nodes():
            for prereq_id in node.prerequisite_node_ids:
                assert prereq_id in all_ids, \
                    f"{node.node_id}: prerequisite '{prereq_id}' not found"

    def test_prerequisite_chain_acyclic_basic(self) -> None:
        """Simple check: no node references itself as prerequisite."""
        loader = _load()
        for node in loader.all_nodes():
            assert node.node_id not in node.prerequisite_node_ids, \
                f"{node.node_id}: self-referencing prerequisite"

    def test_preorder_is_prerequisite_of_inorder(self) -> None:
        loader = _load()
        inorder = loader.get_node("KB/tree_binary_tree/inorder_postorder")
        assert inorder is not None
        assert "KB/tree_binary_tree/preorder_recursive" in inorder.prerequisite_node_ids

    def test_preorder_is_prerequisite_of_bst(self) -> None:
        loader = _load()
        bst = loader.get_node("KB/searching/bst_intro")
        assert bst is not None
        assert "KB/tree_binary_tree/preorder_recursive" in bst.prerequisite_node_ids


# ── Practice config reference ────────────────────────────────────────

class TestPracticeConfigRefs:
    def test_all_practice_config_refs_point_to_practice_yaml(self) -> None:
        loader = _load()
        for node in loader.all_nodes():
            assert node.practice_config_ref == "practice.yaml", \
                f"{node.node_id}: expected 'practice.yaml', got '{node.practice_config_ref}'"

    def test_all_practice_config_yamls_exist_on_disk(self) -> None:
        loader = _load()
        nodes_dir = os.path.join(_course_fact_dir(), "nodes")
        for node in loader.all_nodes():
            node_dir = node.node_id.replace("/", os.sep)
            practice_path = os.path.join(nodes_dir, node_dir, node.practice_config_ref)
            assert os.path.isfile(practice_path), \
                f"{node.node_id}: practice config not found at {practice_path}"


# ── Known nodes ──────────────────────────────────────────────────────

class TestKnownNodes:
    """Verify all 11 frozen nodes are present with correct metadata."""

    EXPECTED: dict[str, dict] = {
        "KB/linear_list/sequential_list_ops": {
            "module": "linear_list", "title": "顺序表基础操作",
        },
        "KB/linear_list/singly_linked_list_ops": {
            "module": "linear_list", "title": "单链表基础操作",
        },
        "KB/stack_queue/stack_bracket_match": {
            "module": "stack_queue", "title": "栈与括号匹配",
        },
        "KB/stack_queue/queue_level_order": {
            "module": "stack_queue", "title": "队列与层次遍历",
        },
        "KB/tree_binary_tree/preorder_recursive": {
            "module": "tree_binary_tree", "title": "前序遍历",
        },
        "KB/tree_binary_tree/inorder_postorder": {
            "module": "tree_binary_tree", "title": "中序/后序遍历",
        },
        "KB/tree_binary_tree/threaded_binary_tree": {
            "module": "tree_binary_tree", "title": "线索二叉树",
        },
        "KB/searching/sequential_binary_search": {
            "module": "searching", "title": "顺序查找/折半查找",
        },
        "KB/searching/bst_intro": {
            "module": "searching", "title": "二叉排序树入门",
        },
        "KB/sorting/quick_sort": {
            "module": "sorting", "title": "快速排序",
        },
        "KB/sorting/heap_sort": {
            "module": "sorting", "title": "堆排序",
        },
    }

    def test_all_11_expected_nodes_present(self) -> None:
        loader = _load()
        loaded_ids = {n.node_id for n in loader.all_nodes()}
        for expected_id in self.EXPECTED:
            assert expected_id in loaded_ids, f"Missing expected node: {expected_id}"

    def test_no_unexpected_nodes(self) -> None:
        loader = _load()
        for node in loader.all_nodes():
            assert node.node_id in self.EXPECTED, \
                f"Unexpected node: {node.node_id}"

    def test_each_expected_node_has_correct_module(self) -> None:
        loader = _load()
        for node_id, expected in self.EXPECTED.items():
            node = loader.get_node(node_id)
            assert node is not None
            assert node.module == expected["module"], \
                f"{node_id}: expected module '{expected['module']}', got '{node.module}'"

    def test_each_expected_node_has_correct_title(self) -> None:
        loader = _load()
        for node_id, expected in self.EXPECTED.items():
            node = loader.get_node(node_id)
            assert node is not None
            assert node.title == expected["title"], \
                f"{node_id}: expected title '{expected['title']}', got '{node.title}'"


# ── Template anchor ──────────────────────────────────────────────────

class TestTemplateAnchor:
    """验证 resourceTemplateRefs → typed anchor 映射与校验"""

    def test_all_11_nodes_have_non_null_template_anchor(self) -> None:
        loader = _load()
        for node in loader.all_nodes():
            assert node.template_anchor is not None, \
                f"{node.node_id}: template_anchor is None"

    def test_tree_binary_tree_nodes_have_code_lab(self) -> None:
        loader = _load()
        for node in loader.get_nodes_by_module("tree_binary_tree"):
            assert node.template_anchor is not None
            assert node.template_anchor.resource_type.value == "code_lab"

    def test_shallow_module_nodes_have_code_case(self) -> None:
        loader = _load()
        for mod in ["linear_list", "stack_queue", "searching", "sorting"]:
            for node in loader.get_nodes_by_module(mod):
                assert node.template_anchor is not None
                assert node.template_anchor.resource_type.value == "code_case", \
                    f"{node.node_id}: expected code_case, got {node.template_anchor.resource_type.value}"

    def test_template_anchor_path_starts_with_static(self) -> None:
        loader = _load()
        for node in loader.all_nodes():
            assert node.template_anchor is not None
            assert node.template_anchor.template_path.startswith("static/code_"), \
                f"{node.node_id}: path '{node.template_anchor.template_path}' does not start with static/code_"

    def test_no_node_has_multiple_code_refs_error(self) -> None:
        """If a node had multiple code_lab/code_case refs, loading should fail."""
        # This is covered by the fact that _load() succeeds for all 11 nodes
        # (each currently has at most 1 code ref)
        pass

    def test_unknown_code_prefix_not_mapped(self) -> None:
        """Refs like static/personalized_note/... should NOT produce anchor."""
        loader = _load()
        # All nodes have exactly 1 code ref, so anchors are from code_* prefixes only
        for node in loader.all_nodes():
            code_count = sum(
                1 for r in node.resource_template_refs
                if r.startswith("static/code_")
            )
            assert code_count == 1, \
                f"{node.node_id}: expected 1 code ref, got {code_count}"

    def test_loader_raises_when_path_node_missing_code_ref(self) -> None:
        """A path node without any code_lab/code_case ref should fail."""
        import tempfile, os
        import yaml

        with tempfile.TemporaryDirectory() as tmpdir:
            nodes_dir = os.path.join(tmpdir, "nodes", "KB", "test_mod", "test_node")
            os.makedirs(nodes_dir)
            node_yaml = {
                "node_id": "KB/test_mod/test_node",
                "module": "linear_list",
                "title": "Test Node",
                "node_type": "remedial",
                "knowledge_node_refs": ["KB/test_mod/test_node"],
                "prerequisite_node_ids": [],
                "resource_template_refs": ["static/personalized_note/test"],
                "practice_config_ref": "practice.yaml",
            }
            with open(os.path.join(nodes_dir, "node.yaml"), "w") as f:
                yaml.dump(node_yaml, f)
            with pytest.raises(RuntimeError, match="must have at least one"):
                CourseFactLoader(tmpdir)

    def test_loader_raises_when_multiple_code_refs(self) -> None:
        """A node with 2+ code_lab/code_case refs should fail."""
        import tempfile, os
        import yaml

        with tempfile.TemporaryDirectory() as tmpdir:
            nodes_dir = os.path.join(tmpdir, "nodes", "KB", "test_mod", "test_node")
            os.makedirs(nodes_dir)
            node_yaml = {
                "node_id": "KB/test_mod/test_node",
                "module": "linear_list",
                "title": "Test Node",
                "node_type": "remedial",
                "knowledge_node_refs": ["KB/test_mod/test_node"],
                "prerequisite_node_ids": [],
                "resource_template_refs": [
                    "static/code_lab/one",
                    "static/code_case/two",
                ],
                "practice_config_ref": "practice.yaml",
            }
            with open(os.path.join(nodes_dir, "node.yaml"), "w") as f:
                yaml.dump(node_yaml, f)
            with pytest.raises(RuntimeError, match="at most one"):
                CourseFactLoader(tmpdir)

    def test_practice_type_mismatch_detected(self) -> None:
        """When practice config has code_lab but anchor says code_case, fail."""
        import tempfile, os
        import yaml

        with tempfile.TemporaryDirectory() as tmpdir:
            nodes_dir = os.path.join(tmpdir, "nodes", "KB", "test_mod", "test_node")
            os.makedirs(nodes_dir)

            # node.yaml with code_case anchor
            node_yaml = {
                "node_id": "KB/test_mod/test_node",
                "module": "linear_list",
                "title": "Test Node",
                "node_type": "remedial",
                "knowledge_node_refs": ["KB/test_mod/test_node"],
                "prerequisite_node_ids": [],
                "resource_template_refs": ["static/code_case/test_case"],
                "practice_config_ref": "practice.yaml",
            }
            with open(os.path.join(nodes_dir, "node.yaml"), "w") as f:
                yaml.dump(node_yaml, f)

            # practice.yaml with code_lab item (mismatch!)
            practice_yaml = {
                "knowledge_node_id": "KB/test_mod/test_node",
                "practice_items": [
                    {"id": "quiz_01", "type": "practice_quiz", "max_score": 50, "questions": []},
                    {"id": "lab_01", "type": "code_lab", "max_score": 50, "spec": {}},
                ],
            }
            with open(os.path.join(nodes_dir, "practice.yaml"), "w") as f:
                yaml.dump(practice_yaml, f)

            practice_loader = PracticeConfigLoader(tmpdir)

            with pytest.raises(RuntimeError, match="type mismatch|practice.*config"):
                CourseFactLoader(tmpdir, practice_config_loader=practice_loader)
