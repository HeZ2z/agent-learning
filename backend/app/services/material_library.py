"""Material library service: student-scoped material CRUD and text segmentation.

This service handles the structural layer of material study:
- Text validation, normalization, truncation
- Rule-based segmentation (no LLM, no embeddings)
- Material CRUD (create, list, get, delete)
- Cross-table cleanup on delete (active sessions, agent traces, backflow signals)
"""

import logging
import re
from typing import Any
from uuid import UUID

from sqlalchemy import func as sa_func, select
from sqlalchemy.orm import Session

from app.models.runtime import (
    AgentTrace,
    BackflowSignal,
    LearningSession,
    Material,
    MaterialSegment,
)

logger = logging.getLogger(__name__)

# --- Constants ---
MIN_TEXT_LENGTH = 500
MAX_TEXT_LENGTH = 50_000
MAX_MATERIALS_PER_STUDENT = 50
TARGET_SEGMENT_MIN = 800
TARGET_SEGMENT_MAX = 1200
MIN_STANDALONE_SEGMENT = 300
MAX_SEGMENT_LENGTH = 2000


class MaterialNotFoundError(LookupError):
    """Material with the given ID does not exist."""


class MaterialNotOwnedError(LookupError):
    """Material does not belong to the requesting student."""


class MaterialTextTooShortError(ValueError):
    """Text is below the minimum character threshold."""


class MaterialLimitExceededError(ValueError):
    """Student has reached the maximum number of materials."""


def _infer_title(text: str) -> str:
    """Infer a title from the first line of text."""
    first_line = text.split("\n")[0].strip()
    return first_line[:100] if first_line else "无标题材料"


def _sanitize_evidence(_summary: str) -> str:
    """Replace evidence summary with a generic deleted-source message."""
    return "来源材料已被删除"


def _normalize_text(text: str) -> str:
    """Normalize input text: strip leading/trailing whitespace, normalize newlines."""
    text = text.strip()
    text = re.sub(r"\r\n", "\n", text)
    text = re.sub(r"\r", "\n", text)
    return text


def segment_text(text: str) -> list[dict[str, Any]]:
    """Rule-based text segmentation.

    Steps:
    1. Split by empty lines (double newlines).
    2. Merge short segments up to TARGET_SEGMENT_MAX.
    3. Leave standalones >= MIN_STANDALONE_SEGMENT.
    4. Split segments longer than MAX_SEGMENT_LENGTH at sentence boundaries.

    Returns a list of dicts with keys: text, char_start, char_end, segment_index.
    """
    # Step 1: split by empty lines
    raw_segments = re.split(r"\n\s*\n", text)
    raw_segments = [s.strip() for s in raw_segments if s.strip()]

    if not raw_segments:
        return []

    # Step 2 & 3: merge short segments
    merged: list[str] = []
    buffer = ""
    for seg in raw_segments:
        if not buffer:
            buffer = seg
            continue
        # If buffer is short enough and would still be under max when merged
        if len(buffer) < TARGET_SEGMENT_MIN or len(buffer) + len(seg) + 1 <= TARGET_SEGMENT_MAX:
            buffer = buffer + "\n\n" + seg
        else:
            # Buffer is big enough; flush it
            if len(buffer) >= MIN_STANDALONE_SEGMENT:
                merged.append(buffer)
            else:
                # Too short to stand alone; try appending to previous
                if merged:
                    merged[-1] = merged[-1] + "\n\n" + buffer
                else:
                    merged.append(buffer)
            buffer = seg

    # Flush remaining buffer
    if buffer:
        if merged and len(buffer) < MIN_STANDALONE_SEGMENT:
            merged[-1] = merged[-1] + "\n\n" + buffer
        else:
            merged.append(buffer)

    # Step 4: split long segments
    final_segments: list[str] = []
    for seg in merged:
        if len(seg) <= MAX_SEGMENT_LENGTH:
            final_segments.append(seg)
        else:
            final_segments.extend(_split_long_segment(seg))

    # Build result with char positions
    result: list[dict[str, Any]] = []
    char_offset = 0
    for idx, seg in enumerate(final_segments):
        start = text.find(seg, char_offset)
        if start == -1:
            start = char_offset
        end = start + len(seg)
        result.append({
            "text": seg,
            "char_start": start,
            "char_end": end,
            "segment_index": idx,
        })
        char_offset = end

    return result


def _split_long_segment(text: str) -> list[str]:
    """Split a long text segment at sentence boundaries."""
    parts: list[str] = []
    remaining = text
    while len(remaining) > MAX_SEGMENT_LENGTH:
        chunk = remaining[:MAX_SEGMENT_LENGTH]
        split_at = -1
        for sep in ["。", "！", "？", ".\n", "!\n", "?\n", "；", ";"]:
            pos = chunk.rfind(sep)
            if pos > len(chunk) * 0.5:
                split_at = pos + len(sep)
                break
        if split_at == -1:
            pos = chunk.rfind("\n")
            if pos > 0:
                split_at = pos
        if split_at == -1:
            split_at = MAX_SEGMENT_LENGTH

        part = remaining[:split_at].strip()
        if part:
            parts.append(part)
        remaining = remaining[split_at:].strip()

    if remaining:
        parts.append(remaining)
    return parts


class MaterialLibraryService:
    """Student-scoped material library operations."""

    def create_material(
        self,
        db: Session,
        student_id: str,
        title: str,
        content: str,
        input_mode: str = "text",
    ) -> Material:
        """Create a new material from text content.

        Validates, normalizes, truncates, segments, and persists.
        Raises MaterialTextTooShortError, MaterialLimitExceededError on validation failure.
        """
        text = _normalize_text(content)

        if len(text) < MIN_TEXT_LENGTH:
            raise MaterialTextTooShortError(
                f"text too short: {len(text)} chars (min {MIN_TEXT_LENGTH})"
            )

        truncated = False
        if len(text) > MAX_TEXT_LENGTH:
            text = text[:MAX_TEXT_LENGTH]
            truncated = True

        # Check limit
        count = db.scalar(
            select(sa_func.count())
            .select_from(Material)
            .where(Material.student_id == student_id)
        )
        if count is not None and count >= MAX_MATERIALS_PER_STUDENT:
            raise MaterialLimitExceededError(
                f"student has {count} materials (max {MAX_MATERIALS_PER_STUDENT})"
            )

        # Segment
        segments = segment_text(text)
        if not segments:
            raise MaterialTextTooShortError("text contains no segmentable content")

        # Create material
        material = Material(
            student_id=student_id,
            title=title or _infer_title(text),
            char_count=len(text),
            truncated=truncated,
            segment_count=len(segments),
            summary_status="not_generated",
        )
        db.add(material)
        db.flush()

        # Create segments
        for seg in segments:
            db.add(
                MaterialSegment(
                    material_id=material.id,
                    segment_index=seg["segment_index"],
                    text=seg["text"],
                    char_start=seg["char_start"],
                    char_end=seg["char_end"],
                )
            )

        db.commit()
        db.refresh(material)
        return material

    def list_materials(self, db: Session, student_id: str) -> list[Material]:
        """Return metadata-only list of materials for a student."""
        return list(
            db.scalars(
                select(Material)
                .where(Material.student_id == student_id)
                .order_by(Material.created_at.desc())
            ).all()
        )

    def get_material(self, db: Session, material_id: UUID) -> Material | None:
        """Return material metadata. Does NOT include full text or segments."""
        return db.get(Material, material_id)

    def delete_material(self, db: Session, material_id: UUID) -> None:
        """Hard-delete a material and clean up all references.

        - Deletes the material (cascades to segments and QA).
        - Clears active_material_id on any learning session that has it.
        - Sanitizes related AgentTrace entries.
        - Sanitizes related BackflowSignal entries.
        """
        material = db.get(Material, material_id)
        if material is None:
            raise MaterialNotFoundError(f"material {material_id} not found")

        # 1. Clear active_material_id on sessions that reference this material
        sessions = list(
            db.scalars(
                select(LearningSession).where(
                    LearningSession.active_material_id == material_id,
                )
            ).all()
        )
        for session in sessions:
            session.active_material_id = None
            session.material_session_context = {}

        # 2. Sanitize AgentTrace entries referencing this material
        traces = list(
            db.scalars(
                select(AgentTrace).where(
                    AgentTrace.source_material_id == material_id,
                )
            ).all()
        )
        for trace in traces:
            trace.source_material_id = None
            trace.source_material_deleted = True
            trace.evidence_summary = _sanitize_evidence(trace.evidence_summary)

        # 3. Sanitize BackflowSignal entries referencing this material
        signals = list(
            db.scalars(
                select(BackflowSignal).where(
                    BackflowSignal.material_id == material_id,
                )
            ).all()
        )
        for signal in signals:
            signal.material_id = None
            signal.source_material_deleted = True
            signal.evidence_summary = _sanitize_evidence(signal.evidence_summary)
            signal.source_refs = []

        # 4. Hard delete the material (cascades to segments, QA)
        db.delete(material)
        db.commit()
