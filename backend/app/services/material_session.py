"""Material session service: learning-session-scoped material study workspace.

Provides activate, close, and view operations for the material study session.
Manages session-level transient state (candidate signals, counters, local resource).
"""

import logging
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.runtime import (
    LearningSession,
    Material,
    MaterialQuestionAnswer,
    MaterialSegment,
)
from app.services.material_library import (
    MaterialLibraryService,
    MaterialNotFoundError,
    MaterialNotOwnedError,
)

logger = logging.getLogger(__name__)

# Maximum number of recent QA turns returned in session view
QA_WINDOW_SIZE = 10


class MaterialSessionConflictError(Exception):
    """Raised when the requested action conflicts with current material session state."""


def _get_session(db: Session, session_id: UUID) -> LearningSession:
    session = db.get(LearningSession, session_id)
    if session is None:
        raise LookupError("learning session not found")
    return session


def _get_material_or_raise(db: Session, material_id: UUID) -> Material:
    material = db.get(Material, material_id)
    if material is None:
        raise MaterialNotFoundError(f"material {material_id} not found")
    return material


def _clear_session_temp(session: LearningSession) -> None:
    """Clear transient material session state."""
    session.material_session_context = {}


def _get_recent_qa(
    db: Session, material_id: UUID, limit: int = QA_WINDOW_SIZE
) -> list[dict[str, Any]]:
    """Return the most recent QA records for a material.

    Includes answered and non-answered visible outcomes so the central
    dialog can refresh and show question_too_broad / insufficient_source
    instead of appearing to drop the interaction.
    """
    qa_records = list(
        db.scalars(
            select(MaterialQuestionAnswer)
            .where(MaterialQuestionAnswer.material_id == material_id)
            .order_by(MaterialQuestionAnswer.created_at.desc())
            .limit(limit)
        ).all()
    )
    # Return in chronological order
    qa_records.reverse()
    return [
        {
            "questionId": str(qa.id),
            "question": qa.question,
            "answer": qa.answer,
            "answerStatus": qa.answer_status,
            "answerProvider": qa.answer_provider,
            "sourceRefs": list(qa.source_refs),
        }
        for qa in qa_records
    ]


def _get_total_qa_count(db: Session, material_id: UUID) -> int:
    """Return total QA round count for a material."""
    from sqlalchemy import func as sa_func

    count = db.scalar(
        select(sa_func.count())
        .select_from(MaterialQuestionAnswer)
        .where(MaterialQuestionAnswer.material_id == material_id)
    )
    return count or 0


def _get_material_view(material: Material) -> dict[str, Any]:
    """Build the material metadata projection for the session view.

    Includes summary fields inside the activeMaterial object.
    """
    return {
        "materialId": str(material.id),
        "title": material.title,
        "charCount": material.char_count,
        "truncated": material.truncated,
        "segmentCount": material.segment_count,
        "summary": material.summary if material.summary else None,
        "summaryStatus": material.summary_status,
        "summaryProvider": material.summary_provider,
        "createdAt": material.created_at.isoformat() if material.created_at else None,
    }


class MaterialSessionService:
    """Learning-session-scoped material study workspace."""

    def __init__(self) -> None:
        self._library_service = MaterialLibraryService()

    def activate(
        self,
        db: Session,
        session_id: UUID,
        material_id: UUID,
    ) -> dict[str, Any]:
        """Activate a material in the given learning session.

        Verifies material ownership: material.student_id must match
        learning_session.student_id. If a different material is already active,
        clears temp state first (implicit close).
        Returns the material session view with segments and QA window.
        """
        session = _get_session(db, session_id)
        material = _get_material_or_raise(db, material_id)

        if material.student_id != session.student_id:
            raise MaterialNotOwnedError(
                "material does not belong to this student"
            )

        # Implicit close if switching materials
        if session.active_material_id is not None and session.active_material_id != material_id:
            _clear_session_temp(session)

        # Set active material
        session.active_material_id = material_id
        db.commit()

        # Return view with segments
        return self._build_active_view(db, session, include_segments=True)

    def close(self, db: Session, session_id: UUID) -> dict[str, Any]:
        """Close the current material session.

        Clears temp state but retains summary, confirmed signals, and traces.
        """
        session = _get_session(db, session_id)

        session.active_material_id = None
        _clear_session_temp(session)
        db.commit()

        return self._build_no_active_view()

    def get_view(self, db: Session, session_id: UUID) -> dict[str, Any]:
        """Return the current material session view."""
        session = _get_session(db, session_id)

        if session.active_material_id is None:
            return self._build_no_active_view()

        material = db.get(Material, session.active_material_id)
        if material is None:
            # Active material was deleted
            session.active_material_id = None
            _clear_session_temp(session)
            db.commit()
            return self._build_no_active_view()

        return self._build_active_view(db, session)

    def _build_active_view(
        self,
        db: Session,
        session: LearningSession,
        include_segments: bool = False,
    ) -> dict[str, Any]:
        """Build an active material session view."""
        assert session.active_material_id is not None
        material = db.get(Material, session.active_material_id)
        if material is None:
            return self._build_no_active_view()

        ctx = session.material_session_context or {}
        candidate_signals = ctx.get("candidateSignals", [])
        # Only include segments in activate response
        segments: list[dict[str, Any]] = []
        if include_segments:
            seg_records = list(
                db.scalars(
                    select(MaterialSegment)
                    .where(MaterialSegment.material_id == session.active_material_id)
                    .order_by(MaterialSegment.segment_index)
                ).all()
            )
            segments = [
                {
                    "segmentIndex": seg.segment_index,
                    "text": seg.text,
                    "charStart": seg.char_start,
                    "charEnd": seg.char_end,
                }
                for seg in seg_records
            ]

        qa_records = _get_recent_qa(db, material.id)
        total_qa = _get_total_qa_count(db, material.id)

        local_resource = ctx.get("localResource")

        view: dict[str, Any] = {
            "status": "active",
            "activeMaterial": _get_material_view(material),
            "candidateSignalCount": len(candidate_signals),
            "qaWindow": {
                "total": total_qa,
                "recent": qa_records,
            },
        }

        if include_segments:
            view["segments"] = segments

        if local_resource is not None:
            view["localResource"] = local_resource

        return view

    def _build_no_active_view(self) -> dict[str, Any]:
        """Build a 'no active material' session view."""
        return {
            "status": "no_active_material",
            "activeMaterial": None,
            "candidateSignalCount": 0,
            "qaWindow": {
                "total": 0,
                "recent": [],
            },
        }
