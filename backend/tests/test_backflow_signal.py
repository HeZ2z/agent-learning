"""Tests for Backflow Signal service: candidate management and confirmation."""

import uuid
from collections.abc import Iterator
from uuid import uuid4

from typing import Any

import pytest
from sqlalchemy import create_engine
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool


@compiles(JSONB, "sqlite")
def _compile_jsonb_for_sqlite(type_: JSONB, compiler: Any, **kw: Any) -> str:
    return "JSON"

from app.db.base import Base
from app.models.runtime import AgentTrace, BackflowSignal, LearningSession
from app.services.backflow_signal import (
    BackflowSignalService,
    RESOURCE_PREFERENCE_THRESHOLD,
    SUSPECTED_WEAK_MODULE_THRESHOLD,
    SignalNoLongerAvailableError,
)
from app.services.material_library import MaterialLibraryService


@pytest.fixture
def db() -> Iterator[Session]:
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    with factory() as s:
        yield s
    Base.metadata.drop_all(engine)


@pytest.fixture
def service() -> BackflowSignalService:
    return BackflowSignalService()


_TEST_STUDENT = f"test_signal_student_{uuid.uuid4().hex[:8]}"


def _create_session(db: Session) -> LearningSession:
    sess = LearningSession(student_id=_TEST_STUDENT)
    db.add(sess)
    db.commit()
    db.refresh(sess)
    return sess


def _setup_candidates(db: Session, session: LearningSession) -> None:
    """Seed candidate signals in session context."""
    ctx = {
        "candidateSignals": [
            {
                "id": "rp_讲义",
                "signalType": "resource_preference",
                "target": "讲义",
                "confidence": 0.55,
                "evidence": "学生多次请求讲义类型资源",
            },
            {
                "id": "wm_tree_binary_tree",
                "signalType": "suspected_weak_module",
                "target": "tree_binary_tree",
                "confidence": 0.55,
                "evidence": "学生在资料研读中多次涉及二叉树问题",
            },
        ],
    }
    session.material_session_context = ctx
    db.commit()


class TestConfirmSignal:
    def test_confirm_writes_pending_signals_and_trace(
        self, db: Session, service: BackflowSignalService,
    ) -> None:
        """Confirming a signal writes BackflowSignal, pending_signals, and AgentTrace."""
        sess = _create_session(db)
        _setup_candidates(db, sess)

        result = service.confirm(db, sess.id, "rp_讲义")
        assert result["status"] == "confirmed"
        assert result["signalType"] == "resource_preference"

        # Verify BackflowSignal was created
        signals = list(
            db.query(BackflowSignal)
            .filter(BackflowSignal.learning_session_id == sess.id)
            .all()
        )
        assert len(signals) == 1
        assert signals[0].signal_type == "resource_preference"

        # Verify pending_signals was written
        db.refresh(sess)
        pending = sess.pending_signals or {}
        assert "rp_讲义" in pending
        assert pending["rp_讲义"]["consumed"] is False

        # Verify AgentTrace was written
        traces = list(
            db.query(AgentTrace)
            .filter(AgentTrace.learning_session_id == sess.id)
            .all()
        )
        signal_traces = [t for t in traces if t.action == "confirm_signal"]
        assert len(signal_traces) >= 1

    def test_confirm_idempotent(self, db: Session, service: BackflowSignalService) -> None:
        """Re-confirming the same signal returns already_confirmed without duplicates."""
        sess = _create_session(db)
        _setup_candidates(db, sess)

        # First confirm
        result1 = service.confirm(db, sess.id, "rp_讲义")
        assert result1["status"] == "confirmed"

        # Second confirm (idempotent)
        result2 = service.confirm(db, sess.id, "rp_讲义")
        assert result2["status"] == "already_confirmed"

        # Verify only one BackflowSignal and one pending_signals entry
        signals = list(
            db.query(BackflowSignal)
            .filter(BackflowSignal.learning_session_id == sess.id)
            .all()
        )
        assert len(signals) == 1

    def test_confirm_cleared_candidate_returns_error(
        self, db: Session, service: BackflowSignalService,
    ) -> None:
        """Confirming a non-existent candidate raises SignalNoLongerAvailableError."""
        sess = _create_session(db)
        # No candidates set up
        with pytest.raises(SignalNoLongerAvailableError):
            service.confirm(db, sess.id, "nonexistent_signal")

    def test_confirm_sets_material_id_on_signal_and_trace(
        self, db: Session, service: BackflowSignalService,
    ) -> None:
        """Confirming with material_id sets it on BackflowSignal and AgentTrace."""
        sess = _create_session(db)
        _setup_candidates(db, sess)

        # Create a material to get a real material_id
        text = "测试材料内容。" * 200
        mat_svc = MaterialLibraryService()
        material = mat_svc.create_material(db, _TEST_STUDENT, "测试材料", text)
        material_id = material.id

        # Confirm with material_id
        result = service.confirm(db, sess.id, "rp_讲义", material_id=material_id)
        assert result["status"] == "confirmed"

        # Verify BackflowSignal.material_id
        signals = list(
            db.query(BackflowSignal)
            .filter(BackflowSignal.learning_session_id == sess.id)
            .all()
        )
        assert len(signals) == 1
        assert signals[0].material_id == material_id

        # Verify AgentTrace.source_material_id
        traces = list(
            db.query(AgentTrace)
            .filter(AgentTrace.learning_session_id == sess.id)
            .all()
        )
        signal_traces = [t for t in traces if t.action == "confirm_signal"]
        assert len(signal_traces) >= 1
        assert signal_traces[0].source_material_id == material_id


class TestCandidates:
    def test_get_candidates(self, db: Session, service: BackflowSignalService) -> None:
        """get_candidates returns the list of unconfirmed candidates."""
        sess = _create_session(db)
        _setup_candidates(db, sess)

        candidates = service.get_candidates(db, sess.id)
        assert len(candidates) == 2
        types = {c["signalType"] for c in candidates}
        assert "resource_preference" in types
        assert "suspected_weak_module" in types

    def test_get_candidates_empty(self, db: Session, service: BackflowSignalService) -> None:
        """get_candidates returns empty list when no candidates exist."""
        sess = _create_session(db)
        candidates = service.get_candidates(db, sess.id)
        assert candidates == []


class TestThresholds:
    def test_threshold_rules(self, db: Session, service: BackflowSignalService) -> None:
        """Counters that reach threshold generate new candidates."""
        sess = _create_session(db)

        # Build up resource preference counters
        for i in range(RESOURCE_PREFERENCE_THRESHOLD):
            service.update_counters(db, sess.id, "resource_preference", "图解")

        # Check thresholds
        new = service.check_thresholds_and_create_candidates(db, sess.id)
        assert len(new) >= 1
        rp_signals = [s for s in new if s["signalType"] == "resource_preference"]
        assert len(rp_signals) >= 1
        assert rp_signals[0]["target"] == "图解"

    def test_threshold_once(self, db: Session, service: BackflowSignalService) -> None:
        """A candidate is only created once even if thresholds are checked multiple times."""
        sess = _create_session(db)

        for i in range(RESOURCE_PREFERENCE_THRESHOLD):
            service.update_counters(db, sess.id, "resource_preference", "图解")

        # First check creates candidate
        new1 = service.check_thresholds_and_create_candidates(db, sess.id)
        assert len(new1) >= 1

        # Second check should create no new candidates (already exists)
        new2 = service.check_thresholds_and_create_candidates(db, sess.id)
        assert len(new2) == 0
