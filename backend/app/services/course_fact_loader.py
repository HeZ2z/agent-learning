"""Course fact loader — reads node.yaml from course fact source at startup.

Loads, validates, and holds course fact node definitions keyed by node_id and
module for runtime lookup by path planning, resource generation, and diagnosis.
"""

from __future__ import annotations

import glob
import os
from enum import Enum
from typing import Any

from pydantic import BaseModel, Field


# ── Typed anchor types ──────────────────────────────────────────────

class CourseResourceType(str, Enum):
    CODE_LAB = "code_lab"
    CODE_CASE = "code_case"


class ResourceTemplateAnchor(BaseModel):
    resource_type: CourseResourceType
    template_path: str


# ── Data models ──────────────────────────────────────────────────────

class CourseFactNode(BaseModel):
    """A single course fact node definition loaded from node.yaml."""

    node_id: str = Field(alias="nodeId")
    module: str
    title: str
    node_type: str = Field(alias="nodeType")
    knowledge_node_refs: list[str] = Field(alias="knowledgeNodeRefs")
    prerequisite_node_ids: list[str] = Field(alias="prerequisiteNodeIds")
    resource_template_refs: list[str] = Field(alias="resourceTemplateRefs")
    practice_config_ref: str = Field(alias="practiceConfigRef")
    template_anchor: ResourceTemplateAnchor | None = None

    model_config = {"populate_by_name": True}


VALID_MODULES = frozenset({
    "linear_list",
    "stack_queue",
    "tree_binary_tree",
    "searching",
    "sorting",
})

VALID_NODE_TYPES = frozenset({"remedial", "reinforcement", "extension"})


# ── Loader ───────────────────────────────────────────────────────────

class CourseFactLoader:
    """Loads and validates course fact node definitions from YAML files.

    Scans ``course_fact_source/nodes/**/node.yaml``, validates each file,
    and holds all node definitions for runtime lookup.
    """

    def __init__(
        self,
        course_fact_dir: str,
        practice_config_loader: Any | None = None,
    ) -> None:
        self._nodes: dict[str, CourseFactNode] = {}  # keyed by node_id
        self._by_module: dict[str, list[CourseFactNode]] = {}
        self._practice_config_loader: Any = practice_config_loader
        self._load_all(course_fact_dir)

    # ── Public API ──────────────────────────────────────────────────

    def get_node(self, node_id: str) -> CourseFactNode | None:
        """Look up a course fact node by its node_id."""
        return self._nodes.get(node_id)

    def get_nodes_by_module(self, module: str) -> list[CourseFactNode]:
        """Return all nodes for a given module, in file-system order."""
        return list(self._by_module.get(module, []))

    def all_nodes(self) -> list[CourseFactNode]:
        """Return all loaded nodes in file-system order."""
        return list(self._nodes.values())

    def all_modules(self) -> list[str]:
        """Return the sorted list of modules that have at least one node."""
        return sorted(self._by_module.keys())

    @property
    def node_count(self) -> int:
        return len(self._nodes)

    # ── Internal loading ────────────────────────────────────────────

    def _load_all(self, course_fact_dir: str) -> None:
        nodes_dir = os.path.join(course_fact_dir, "nodes")
        if not os.path.isdir(nodes_dir):
            return

        yaml_paths = sorted(
            glob.glob(os.path.join(nodes_dir, "**", "node.yaml"), recursive=True)
        )
        errors: list[str] = []

        for yaml_path in yaml_paths:
            try:
                self._load_one(yaml_path, nodes_dir, errors)
            except Exception as exc:
                errors.append(f"{yaml_path}: unexpected error: {exc}")

        if errors:
            raise RuntimeError(
                "Course fact validation failed:\n"
                + "\n".join(f"  - {e}" for e in errors)
            )

        # ── Cross-node validation pass ────────────────────────────────
        self._validate_cross_references(errors)

        if errors:
            raise RuntimeError(
                "Course fact cross-reference validation failed:\n"
                + "\n".join(f"  - {e}" for e in errors)
            )

        # ── Template anchor build & validation pass ────────────────────
        self._build_and_validate_template_anchors(errors)

        if errors:
            raise RuntimeError(
                "Template anchor validation failed:\n"
                + "\n".join(f"  - {e}" for e in errors)
            )

        # ── Practice config consistency pass ──────────────────────────
        if self._practice_config_loader is not None:
            self._validate_practice_consistency(errors)

            if errors:
                raise RuntimeError(
                    "Practice config consistency validation failed:\n"
                    + "\n".join(f"  - {e}" for e in errors)
                )

    def _load_one(self, yaml_path: str, nodes_dir: str, errors: list[str]) -> None:
        import yaml

        with open(yaml_path, encoding="utf-8") as f:
            data = yaml.safe_load(f)

        if not isinstance(data, dict):
            errors.append(f"{yaml_path}: empty or invalid YAML")
            return

        node = CourseFactNode(**data)
        node_dir = os.path.relpath(os.path.dirname(yaml_path), nodes_dir).replace("\\", "/")

        # 1. Validate node_id matches directory path (module/node_key)
        if node.node_id != node_dir:
            errors.append(
                f"{yaml_path}: node_id '{node.node_id}' "
                f"does not match directory path '{node_dir}'"
            )

        # 2. Validate module is in the allowed set
        if node.module not in VALID_MODULES:
            errors.append(
                f"{yaml_path}: unknown module '{node.module}'; "
                f"must be one of {sorted(VALID_MODULES)}"
            )

        # 3. Validate node_type is valid
        if node.node_type not in VALID_NODE_TYPES:
            errors.append(
                f"{yaml_path}: unknown node_type '{node.node_type}'; "
                f"must be one of {sorted(VALID_NODE_TYPES)}"
            )

        # 4. Validate prerequisite_node_ids reference existing nodes
        # (deferred: cross-node validation happens after all nodes are loaded)

        if errors:
            return

        self._nodes[node.node_id] = node
        self._by_module.setdefault(node.module, []).append(node)

    def _validate_cross_references(self, errors: list[str]) -> None:
        """Second-pass validation: check that all references resolve.

        - prerequisite_node_ids must point to existing node_ids
        - knowledge_node_refs must be non-empty and follow KB/ prefix convention
        - resource_template_refs and practice_config_ref are deferred
          (they cross-reference the file system or PracticeConfigLoader)
        """
        for node_id, node in self._nodes.items():
            # prerequisite_node_ids → must exist
            for prereq_id in node.prerequisite_node_ids:
                if prereq_id not in self._nodes:
                    errors.append(
                        f"node '{node_id}': prerequisite '{prereq_id}' not found"
                    )

            # knowledge_node_refs → must be non-empty and start with KB/
            if not node.knowledge_node_refs:
                errors.append(
                    f"node '{node_id}': knowledge_node_refs must not be empty"
                )
            for ref in node.knowledge_node_refs:
                if not ref.startswith("KB/"):
                    errors.append(
                        f"node '{node_id}': knowledge_node_ref '{ref}' "
                        f"must start with 'KB/'"
                    )

            # resource_template_refs: deferred — validated at resource generation time
            # practice_config_ref: validated implicitly by PracticeConfigLoader

    def _build_and_validate_template_anchors(self, errors: list[str]) -> None:
        """Third-pass: build typed ResourceTemplateAnchor from resource_template_refs.

        Whitelist prefixes:
          - static/code_lab/...  → CourseResourceType.CODE_LAB
          - static/code_case/... → CourseResourceType.CODE_CASE

        Other prefixes (personalized_note, knowledge_card, practice_quiz, etc.)
        do NOT produce strong structured code resources and are skipped.

        - 0 matching refs                  → template_anchor = None
        - 1 matching ref                   → template_anchor = ResourceTemplateAnchor(...)
        - 2+ matching refs                 → validation error
        """
        whitelist = ("static/code_lab/", "static/code_case/")

        for node_id, node in self._nodes.items():
            matching = [
                ref for ref in node.resource_template_refs
                if ref.startswith(whitelist)
            ]

            if len(matching) > 1:
                errors.append(
                    f"node '{node_id}': found {len(matching)} strong structured "
                    f"code resource refs ({matching}); at most one allowed"
                )
                continue

            if len(matching) == 0:
                node.template_anchor = None
                # Path nodes in the current dataset must have an anchor
                errors.append(
                    f"node '{node_id}': must have at least one "
                    f"static/code_lab/ or static/code_case/ ref in "
                    f"resource_template_refs"
                )
                continue

            ref = matching[0]
            if ref.startswith("static/code_lab/"):
                resource_type = CourseResourceType.CODE_LAB
            else:
                resource_type = CourseResourceType.CODE_CASE

            node.template_anchor = ResourceTemplateAnchor(
                resource_type=resource_type,
                template_path=ref,
            )

    def _validate_practice_consistency(self, errors: list[str]) -> None:
        """Validate that each node's template_anchor type matches its practice config.

        For each node with template_anchor is not None:
          - Look up the practice config using knowledge_node_refs[0]
          - The config must exist
          - Count code_lab + code_case items in the config → must be exactly 1
          - The type must match the anchor's resource_type
        """
        for node_id, node in self._nodes.items():
            if node.template_anchor is None:
                continue

            if not node.knowledge_node_refs:
                errors.append(
                    f"node '{node_id}': knowledge_node_refs is empty, "
                    f"cannot look up practice config"
                )
                continue

            config = self._practice_config_loader.get_config(
                node.knowledge_node_refs[0]
            )
            if config is None:
                errors.append(
                    f"node '{node_id}': no practice config found for "
                    f"knowledge_node_ref '{node.knowledge_node_refs[0]}'"
                )
                continue

            code_items = [
                item for item in config.practice_items
                if item.type in ("code_lab", "code_case")
            ]
            if len(code_items) != 1:
                errors.append(
                    f"node '{node_id}': practice config has "
                    f"{len(code_items)} code_lab/code_case items, expected exactly 1"
                )
                continue

            item_type = code_items[0].type
            anchor_type = node.template_anchor.resource_type.value
            if item_type != anchor_type:
                errors.append(
                    f"node '{node_id}': practice config item type "
                    f"'{item_type}' does not match template anchor type "
                    f"'{anchor_type}'"
                )


# ── Module-level singleton ──────────────────────────────────────────

_loader: CourseFactLoader | None = None


def get_course_fact_loader() -> CourseFactLoader:
    """Return the initialized singleton CourseFactLoader.

    Raises RuntimeError if ``init_course_fact_loader()`` hasn't been called yet.
    """
    if _loader is None:
        raise RuntimeError(
            "CourseFactLoader not initialized — "
            "call init_course_fact_loader() during application startup"
        )
    return _loader


def init_course_fact_loader(
    course_fact_dir: str,
    practice_config_loader: Any | None = None,
) -> CourseFactLoader:
    """Initialize the course fact loader singleton.

    Intended to be called during FastAPI lifespan startup.  Crashes the process
    (via RuntimeError) if any node.yaml fails validation.

    When *practice_config_loader* is provided, practice config consistency is
    validated during loading (each node's anchor type must match its practice
    config item type).
    """
    global _loader
    _loader = CourseFactLoader(course_fact_dir, practice_config_loader=practice_config_loader)
    return _loader


def reset_course_fact_loader() -> None:
    """Reset the singleton (primarily for test teardown)."""
    global _loader
    _loader = None
