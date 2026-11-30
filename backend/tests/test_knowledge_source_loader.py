"""Tests for KnowledgeSourceLoader — knowledge node source YAML loading."""

import os
import tempfile

import pytest
import yaml

from app.services.knowledge_source_loader import (
    KnowledgeSourceLoader,
    build_citation_candidates,
    get_knowledge_source_loader,
    reset_knowledge_source_loader,
)


def _course_fact_dir() -> str:
    return os.path.normpath(
        os.path.join(os.path.dirname(__file__), "..", "course_fact_source")
    )


# ── Basic loading ────────────────────────────────────────────────────

class TestKnowledgeSourceLoaderLoading:
    def test_loader_initialized_via_conftest(self):
        """Loader should be initialized by conftest autouse fixture."""
        loader = get_knowledge_source_loader()
        assert loader is not None
        assert loader.source_count >= 0

    def test_get_source_returns_correct_source(self):
        """get_source should return the correct KnowledgeSourceDefinition."""
        loader = get_knowledge_source_loader()
        source = loader.get_source("KB/tree_binary_tree/preorder_recursive")
        assert source is not None
        assert source.title == "前序遍历递归实现"
        assert source.source_kind == "knowledge_node"
        assert len(source.segments) >= 2

    def test_get_source_returns_none_for_unknown_id(self):
        loader = get_knowledge_source_loader()
        assert loader.get_source("KB/nonexistent/node") is None

    def test_get_segments_for_node(self):
        loader = get_knowledge_source_loader()
        segments = loader.get_segments_for_node("KB/sorting/quick_sort")
        assert len(segments) >= 2
        labels = [s.label for s in segments]
        assert "定义" in labels

    def test_all_sources_returns_all(self):
        loader = get_knowledge_source_loader()
        sources = loader.all_sources()
        source_ids = {s.knowledge_node_id for s in sources}
        # At minimum, the 11 known nodes should be loaded
        assert "KB/tree_binary_tree/preorder_recursive" in source_ids
        assert "KB/linear_list/sequential_list_ops" in source_ids
        assert "KB/sorting/heap_sort" in source_ids


# ── Known sources ────────────────────────────────────────────────────

class TestKnownSources:
    """Verifies all 11 known knowledge nodes are loaded."""

    EXPECTED = {
        "KB/linear_list/sequential_list_ops",
        "KB/linear_list/singly_linked_list_ops",
        "KB/stack_queue/stack_bracket_match",
        "KB/stack_queue/queue_level_order",
        "KB/tree_binary_tree/preorder_recursive",
        "KB/tree_binary_tree/inorder_postorder",
        "KB/tree_binary_tree/threaded_binary_tree",
        "KB/searching/sequential_binary_search",
        "KB/searching/bst_intro",
        "KB/sorting/quick_sort",
        "KB/sorting/heap_sort",
    }

    def test_all_11_nodes_loaded(self):
        loader = get_knowledge_source_loader()
        loaded_ids = {s.knowledge_node_id for s in loader.all_sources()}
        missing = self.EXPECTED - loaded_ids
        assert not missing, f"Missing sources: {missing}"

    def test_every_source_has_at_least_one_segment(self):
        loader = get_knowledge_source_loader()
        for source in loader.all_sources():
            assert len(source.segments) >= 1, \
                f"{source.knowledge_node_id} has 0 segments"

    def test_segment_ids_are_unique(self):
        loader = get_knowledge_source_loader()
        segment_ids = []
        for source in loader.all_sources():
            for seg in source.segments:
                segment_ids.append(seg.segment_id)
        assert len(segment_ids) == len(set(segment_ids)), \
            "Duplicate segment IDs found"


# ── Citation candidates ──────────────────────────────────────────────

class TestCitationCandidates:
    def test_builds_candidates_for_valid_refs(self):
        loader = get_knowledge_source_loader()
        refs = ["KB/tree_binary_tree/preorder_recursive"]
        candidates = build_citation_candidates(loader, refs)
        assert len(candidates) >= 2  # At least 2 segments
        # Check structure
        c0 = candidates[0]
        assert c0.source_type == "knowledge_node"
        assert c0.source_ref == "KB/tree_binary_tree/preorder_recursive"
        assert c0.citation_id.startswith("cit_")
        assert c0.locator_kind == "segment"
        assert c0.locator_segment_id.startswith(
            "KB/tree_binary_tree/preorder_recursive#segment:"
        )

    def test_skips_unresolved_refs(self):
        loader = get_knowledge_source_loader()
        refs = ["KB/nonexistent/ref", "KB/tree_binary_tree/preorder_recursive"]
        candidates = build_citation_candidates(loader, refs)
        # Should only include candidates from preorder_recursive
        for c in candidates:
            assert c.source_ref == "KB/tree_binary_tree/preorder_recursive"

    def test_empty_refs_returns_empty(self):
        loader = get_knowledge_source_loader()
        candidates = build_citation_candidates(loader, [])
        assert candidates == []

    def test_citation_ids_are_sequential(self):
        loader = get_knowledge_source_loader()
        refs = ["KB/sorting/quick_sort"]
        candidates = build_citation_candidates(loader, refs)
        for i, c in enumerate(candidates):
            assert c.citation_id == f"cit_{i + 1}"

    def test_respects_max_candidates(self):
        loader = get_knowledge_source_loader()
        refs = [
            "KB/sorting/quick_sort",
            "KB/sorting/heap_sort",
            "KB/searching/bst_intro",
        ]
        candidates = build_citation_candidates(loader, refs, max_candidates=3)
        assert len(candidates) <= 3


# ── Edge cases ───────────────────────────────────────────────────────

class TestLoaderEdgeCases:
    def test_graceful_when_directory_missing(self):
        """Loader should not crash when knowledge_nodes dir doesn't exist."""
        from app.services.knowledge_source_loader import KnowledgeSourceLoader
        loader = KnowledgeSourceLoader("/nonexistent/path")
        assert loader.source_count == 0

    def test_validation_fails_on_empty_text(self):
        """Segment with empty text should cause RuntimeError."""
        from app.services.knowledge_source_loader import (
            KnowledgeSourceLoader,
            reset_knowledge_source_loader,
        )
        reset_knowledge_source_loader()
        with tempfile.TemporaryDirectory() as tmpdir:
            os.makedirs(os.path.join(tmpdir, "knowledge_nodes", "test"))
            bad_yaml = os.path.join(
                tmpdir, "knowledge_nodes", "test", "bad.yaml"
            )
            with open(bad_yaml, "w") as f:
                yaml.dump({
                    "knowledgeNodeId": "KB/test/empty",
                    "title": "Empty Segment Test",
                    "sourceKind": "knowledge_node",
                    "segments": [
                        {
                            "segmentId": "KB/test/empty#segment:bad",
                            "label": "Bad",
                            "text": "",
                        }
                    ],
                }, f)
            with pytest.raises(RuntimeError):
                KnowledgeSourceLoader(tmpdir)

    def test_validation_fails_on_duplicate_segment_ids(self):
        """Duplicate segmentId across files should cause RuntimeError."""
        from app.services.knowledge_source_loader import (
            KnowledgeSourceLoader,
            reset_knowledge_source_loader,
        )
        reset_knowledge_source_loader()
        with tempfile.TemporaryDirectory() as tmpdir:
            os.makedirs(
                os.path.join(tmpdir, "knowledge_nodes", "test", "a")
            )
            os.makedirs(
                os.path.join(tmpdir, "knowledge_nodes", "test", "b")
            )
            dup_id = "KB/test/dup#segment:same"
            for path_suffix, node_id in [
                ("a", "KB/test/a"),
                ("b", "KB/test/b"),
            ]:
                with open(
                    os.path.join(
                        tmpdir,
                        "knowledge_nodes",
                        "test",
                        path_suffix,
                        "node.yaml",
                    ),
                    "w",
                ) as f:
                    yaml.dump({
                        "knowledgeNodeId": node_id,
                        "title": f"Node {path_suffix}",
                        "sourceKind": "knowledge_node",
                        "segments": [
                            {
                                "segmentId": dup_id,
                                "label": "Duplicate",
                                "text": "some text",
                            }
                        ],
                    }, f)
            with pytest.raises(RuntimeError):
                KnowledgeSourceLoader(tmpdir)
