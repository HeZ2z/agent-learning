"""Backflow signal service: candidate management and confirmation.

Handles the structural layer of backflow signals:
- Candidate list from session context
- Idempotent confirm → BackflowSignal record + pending_signals + AgentTrace
- Counter updates in session context
- Threshold-based candidate creation
"""

import logging
from datetime import datetime, timezone
from typing import Any
from uuid import UUID

from sqlalchemy.orm import Session

from app.models.runtime import (
    AgentTrace,
    BackflowSignal,
    LearningSession,
    Material,
)

logger = logging.getLogger(__name__)

# Thresholds for candidate generation
RESOURCE_PREFERENCE_THRESHOLD = 3
SUSPECTED_WEAK_MODULE_THRESHOLD = 3
SUSPECTED_STUCK_POINT_THRESHOLD = 3


class SignalNoLongerAvailableError(LookupError):
    """The requested candidate signal is no longer available."""


def _get_session(db: Session, session_id: UUID) -> LearningSession:
    session = db.get(LearningSession, session_id)
    if session is None:
        raise LookupError("learning session not found")
    return session


def _get_signal_by_id(
    ctx: dict[str, Any], signal_id: str,
) -> dict[str, Any] | None:
    """Find a candidate signal in the session context by its ID."""
    candidates = ctx.get("candidateSignals", [])
    for sig in candidates:
        if sig.get("id") == signal_id:
            return sig
    return None


class BackflowSignalService:
    """Candidate signal management for material study."""

    def get_candidates(
        self, db: Session, session_id: UUID,
    ) -> list[dict[str, Any]]:
        """List unconfirmed candidate signals from the session context.

        Transforms internal candidate fields to frontend-expected format:
        - id -> signalId
        - evidence -> reasonText
        - Adds confirmable: True
        """
        session = _get_session(db, session_id)
        ctx = session.material_session_context or {}
        raw = ctx.get("candidateSignals", [])
        return [
            {
                "signalId": str(c["id"]),
                "signalType": c["signalType"],
                "target": c["target"],
                "reasonText": c.get("evidence", ""),
                "confirmable": True,
            }
            for c in raw
        ]

    def confirm(
        self,
        db: Session,
        session_id: UUID,
        signal_id: str,
        material_id: UUID | None = None,
    ) -> dict[str, Any]:
        """Confirm a candidate signal.

        Idempotent: if the signal was already confirmed (found in pending_signals),
        returns the existing record without writing again.

        Raises SignalNoLongerAvailableError if the candidate is not found.
        """
        session = _get_session(db, session_id)
        ctx = dict(session.material_session_context or {})

        pending = dict(session.pending_signals or {})

        # Idempotency check: if already in pending_signals, return existing
        if signal_id in pending:
            existing = pending[signal_id]
            return {
                "signalId": existing.get("signalId", signal_id),
                "signalType": existing.get("signalType", ""),
                "target": existing.get("target", ""),
                "status": "already_confirmed",
            }

        # Find the candidate
        candidate = _get_signal_by_id(ctx, signal_id)
        if candidate is None:
            raise SignalNoLongerAvailableError(
                f"candidate signal {signal_id} is no longer available"
            )

        # Remove from candidate list
        candidates = ctx.get("candidateSignals", [])
        ctx["candidateSignals"] = [c for c in candidates if c.get("id") != signal_id]
        session.material_session_context = ctx

        # Get material for trace
        signal_type = candidate.get("signalType", "")
        target = candidate.get("target", "")

        # Write BackflowSignal record
        now = datetime.now(timezone.utc)
        backflow = BackflowSignal(
            learning_session_id=session_id,
            material_id=material_id,
            signal_type=signal_type,
            target=target,
            confidence=candidate.get("confidence", 0.5),
            evidence_summary=candidate.get("evidence", ""),
            source_refs=candidate.get("sourceRefs", []),
            confirmed_at=now,
        )
        db.add(backflow)
        db.flush()  # Get the ID

        # Write pending_signals entry (snapshot for consumption)
        pending[signal_id] = {
            "signalId": signal_id,
            "backflowSignalId": str(backflow.id),
            "signalType": signal_type,
            "target": target,
            "confidence": candidate.get("confidence", 0.5),
            "evidence": candidate.get("evidence", ""),
            "confirmedAt": now.isoformat(),
            "consumed": False,
        }
        session.pending_signals = pending

        # Write AgentTrace
        trace = AgentTrace(
            learning_session_id=session_id,
            agent="backflow_signal_service",
            action="confirm_signal",
            evidence_summary=candidate.get("evidence", ""),
            output_summary=f"Confirmed signal: {signal_type} -> {target}",
            adopted=True,
            source_material_id=material_id,
        )
        db.add(trace)

        db.commit()
        return {
            "signalId": signal_id,
            "backflowSignalId": str(backflow.id),
            "signalType": signal_type,
            "target": target,
            "status": "confirmed",
        }

    def update_counters(
        self,
        db: Session,
        session_id: UUID,
        signal_type: str,
        target: str,
    ) -> None:
        """Increment counters in material_session_context.

        Supported counter names:
        - resourcePreferenceCounters
        - suspectedWeakModuleCounters
        - suspectedStuckPointCounters
        """
        session = _get_session(db, session_id)
        ctx = dict(session.material_session_context or {})

        counter_key = _counter_key_for_signal_type(signal_type)
        if counter_key is None:
            logger.warning("Unknown signal type for counter: %s", signal_type)
            return

        counters = dict(ctx.get(counter_key, {}))
        counters[target] = counters.get(target, 0) + 1
        ctx[counter_key] = counters
        session.material_session_context = ctx
        db.commit()

    def check_thresholds_and_create_candidates(
        self,
        db: Session,
        session_id: UUID,
    ) -> list[dict[str, Any]]:
        """Apply threshold rules and create candidates.

        Returns the list of newly created candidates.
        """
        session = _get_session(db, session_id)
        ctx = dict(session.material_session_context or {})

        candidates = list(ctx.get("candidateSignals", []))
        existing_ids = {c.get("id") for c in candidates if c.get("id")}
        new_candidates: list[dict[str, Any]] = []

        # Check resource preference thresholds
        pref_counters = ctx.get("resourcePreferenceCounters", {})
        for target, count in pref_counters.items():
            if count >= RESOURCE_PREFERENCE_THRESHOLD:
                sig_id = f"rp_{target}"
                if sig_id not in existing_ids:
                    new_candidates.append({
                        "id": sig_id,
                        "signalType": "resource_preference",
                        "target": target,
                        "confidence": min(0.5 + count * 0.05, 0.8),
                        "evidence": f"学生多次请求{target}类型资源（{count}次）",
                        "count": count,
                    })

        # Check suspected weak module thresholds
        mod_counters = ctx.get("suspectedWeakModuleCounters", {})
        for target, count in mod_counters.items():
            if count >= SUSPECTED_WEAK_MODULE_THRESHOLD:
                sig_id = f"wm_{target}"
                if sig_id not in existing_ids:
                    new_candidates.append({
                        "id": sig_id,
                        "signalType": "suspected_weak_module",
                        "target": target,
                        "confidence": min(0.4 + count * 0.05, 0.7),
                        "evidence": f"学生在资料研读中多次涉及{target}模块相关问题（{count}次）",
                        "count": count,
                    })

        # Check suspected stuck point thresholds
        stuck_counters = ctx.get("suspectedStuckPointCounters", {})
        for target, count in stuck_counters.items():
            if count >= SUSPECTED_STUCK_POINT_THRESHOLD:
                sig_id = f"sp_{target}"
                if sig_id not in existing_ids:
                    new_candidates.append({
                        "id": sig_id,
                        "signalType": "suspected_stuck_point",
                        "target": target,
                        "confidence": min(0.4 + count * 0.05, 0.7),
                        "evidence": f"学生在资料研读中多次表现出{target}卡点（{count}次）",
                        "count": count,
                    })

        if new_candidates:
            candidates.extend(new_candidates)
            ctx["candidateSignals"] = candidates
            session.material_session_context = ctx
            db.commit()

        return new_candidates


def _counter_key_for_signal_type(signal_type: str) -> str | None:
    """Map signal type to its session context counter key."""
    mapping = {
        "resource_preference": "resourcePreferenceCounters",
        "suspected_weak_module": "suspectedWeakModuleCounters",
        "suspected_stuck_point": "suspectedStuckPointCounters",
    }
    return mapping.get(signal_type)
