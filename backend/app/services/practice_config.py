"""Practice config loader — reads practice.yaml from course fact source at startup.

Loads, validates, and holds practice configurations keyed by knowledge_node_id
for runtime lookup during practice submissions.
"""

from __future__ import annotations

import glob
import os
from typing import Any

from pydantic import BaseModel, Field

VALID_ITEM_TYPES = frozenset({"practice_quiz", "code_case", "code_lab"})


class PracticeItemQuestion(BaseModel):
    """A single question within a practice_quiz item."""

    question_id: str = Field(alias="questionId")
    prompt: str
    options: list[dict[str, str]] | None = None
    correct_answer: str | None = Field(None, alias="correctAnswer")

    model_config = {"populate_by_name": True}


class PracticeExample(BaseModel):
    """A single example case declared in practice.yaml for a code lab item."""

    name: str
    input: str  # free-form string, the question wrapper interprets
    expected: str  # free-form string, canonical output for display
    explanation: str | None = None  # pedagogical explanation

    model_config = {"populate_by_name": True}


class PracticeItem(BaseModel):
    """A single practice item (quiz, code_case, or code_lab) in a node config."""

    id: str
    type: str
    max_score: int = Field(alias="maxScore")
    questions: list[PracticeItemQuestion] | None = None  # for practice_quiz
    stub: str | None = None  # for code_case
    spec: dict[str, Any] | None = None  # for code_lab

    # New code_lab fields (all optional, backward-compatible)
    prompt: str | None = None  # question prompt / 题干
    description: str | None = None  # detailed description / 题目描述
    language_options: list[str] | None = None  # supported languages
    starter_code: str | None = None  # pre-filled starter code
    examples: list[PracticeExample] | None = None  # example cases
    constraints: list[str] | None = None  # problem constraints

    model_config = {"populate_by_name": True}


class PracticeConfig(BaseModel):
    """Practice configuration for one knowledge node."""

    knowledge_node_id: str = Field(alias="knowledgeNodeId")
    practice_items: list[PracticeItem] = Field(alias="practiceItems")

    model_config = {"populate_by_name": True}


class PracticeConfigLoader:
    """Loads and validates practice configs from course_fact_source YAML files.

    Scans ``course_fact_source/nodes/**/practice.yaml``, validates each file,
    and holds all configs for runtime lookup.
    """

    def __init__(self, course_fact_dir: str) -> None:
        """Load all practice configs from the given course fact source directory.

        Raises RuntimeError if any validation fails (crash the process on startup).
        """
        self._configs: dict[str, PracticeConfig] = {}
        self._load_all(course_fact_dir)

    # ── Public API ──────────────────────────────────────────────────

    def get_config(self, knowledge_node_id: str) -> PracticeConfig | None:
        """Look up a practice config by its exact knowledge_node_id."""
        return self._configs.get(knowledge_node_id)

    def find_config_by_refs(self, knowledge_node_refs: list[str]) -> PracticeConfig | None:
        """Find a practice config matching one of the given knowledge node refs."""
        for ref in knowledge_node_refs:
            config = self._configs.get(ref)
            if config is not None:
                return config
        return None

    @property
    def all_configs(self) -> dict[str, PracticeConfig]:
        return dict(self._configs)

    # ── Internal loading ────────────────────────────────────────────

    def _load_all(self, course_fact_dir: str) -> None:
        nodes_dir = os.path.join(course_fact_dir, "nodes")
        if not os.path.isdir(nodes_dir):
            return  # No configs to load (graceful for tests without course data)

        yaml_paths = sorted(
            glob.glob(os.path.join(nodes_dir, "**", "practice.yaml"), recursive=True)
        )
        errors: list[str] = []

        for yaml_path in yaml_paths:
            try:
                self._load_one(yaml_path, nodes_dir, errors)
            except Exception as exc:
                errors.append(f"{yaml_path}: unexpected error: {exc}")

        if errors:
            raise RuntimeError(
                "Practice config validation failed:\n"
                + "\n".join(f"  - {e}" for e in errors)
            )

    def _load_one(self, yaml_path: str, nodes_dir: str, errors: list[str]) -> None:
        import yaml

        with open(yaml_path, encoding="utf-8") as f:
            data = yaml.safe_load(f)

        if not isinstance(data, dict):
            errors.append(f"{yaml_path}: empty or invalid YAML")
            return

        config = PracticeConfig(**data)

        # 1. Validate knowledge_node_id matches directory path
        rel_path = os.path.relpath(os.path.dirname(yaml_path), nodes_dir)
        rel_path = rel_path.replace("\\", "/")
        if config.knowledge_node_id != rel_path:
            errors.append(
                f"{yaml_path}: knowledge_node_id '{config.knowledge_node_id}' "
                f"does not match directory path '{rel_path}'"
            )

        # 2. Validate sum(max_score) == 100
        total = sum(item.max_score for item in config.practice_items)
        if total != 100:
            errors.append(
                f"{yaml_path}: sum of max_score ({total}) != 100"
            )

        # 3. Validate no duplicate item IDs
        item_ids = [item.id for item in config.practice_items]
        if len(item_ids) != len(set(item_ids)):
            errors.append(f"{yaml_path}: duplicate practice_item IDs found: "
                          f"{[iid for iid in item_ids if item_ids.count(iid) > 1]}")

        # 4. Validate no unknown types
        for item in config.practice_items:
            if item.type not in VALID_ITEM_TYPES:
                errors.append(
                    f"{yaml_path}: unknown practice_item type '{item.type}'"
                )

        if errors:
            return  # Errors already appended

        self._configs[config.knowledge_node_id] = config


# ── Module-level singleton ──────────────────────────────────────────

_loader: PracticeConfigLoader | None = None


def get_practice_config_loader() -> PracticeConfigLoader:
    """Return the initialized singleton PracticeConfigLoader.

    Raises RuntimeError if ``init_practice_config_loader()`` hasn't been called yet.
    """
    if _loader is None:
        raise RuntimeError(
            "PracticeConfigLoader not initialized — "
            "call init_practice_config_loader() during application startup"
        )
    return _loader


def init_practice_config_loader(course_fact_dir: str) -> PracticeConfigLoader:
    """Initialize the practice config loader singleton.

    Intended to be called during FastAPI lifespan startup.  Crashes the process
    (via RuntimeError) if any practice.yaml fails validation.
    """
    global _loader
    _loader = PracticeConfigLoader(course_fact_dir)
    return _loader


def reset_practice_config_loader() -> None:
    """Reset the singleton (primarily for test teardown)."""
    global _loader
    _loader = None
