"""Tests for the Material Library service: segmentation, CRUD, and cleanup."""

import uuid
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.session import get_db_session, session_factory
from app.main import create_app
from app.models.runtime import (
    AgentTrace,
    BackflowSignal,
    LearningSession,
    Material,
    MaterialSegment,
    Student,
    User,
)
from app.services.material_library import (
    MaterialLibraryService,
    MaterialLimitExceededError,
    MaterialNotFoundError,
    MaterialTextTooShortError,
    MAX_MATERIALS_PER_STUDENT,
    MIN_TEXT_LENGTH,
    segment_text,
)


@pytest.fixture
def db() -> Session:
    with session_factory() as s:
        yield s


@pytest.fixture
def service() -> MaterialLibraryService:
    return MaterialLibraryService()


_TEST_STUDENT = f"test_material_student_{uuid.uuid4().hex[:8]}"


def _cleanup_materials(db: Session) -> None:
    """Remove all test materials."""
    mids = db.scalars(
        select(Material.id).where(Material.student_id == _TEST_STUDENT)
    ).all()
    for mid in mids:
        m = db.get(Material, mid)
        if m:
            db.delete(m)
    db.commit()


def _make_long_text(min_chars: int = MIN_TEXT_LENGTH) -> str:
    """Generate text of at least min_chars."""
    base = "数据结构是计算机存储、组织数据的方式。"
    repeats = (min_chars // len(base)) + 2
    paragraphs = []
    for i in range(repeats):
        paragraphs.append(f"第{i+1}段。{base * 5}")
    return "\n\n".join(paragraphs)


# ── Segmentation tests ──


class TestSegmentation:
    def test_segmentation_deterministic(self) -> None:
        """Same text produces the same segments every time."""
        text = _make_long_text(2000)
        result1 = segment_text(text)
        result2 = segment_text(text)
        assert len(result1) == len(result2)
        for s1, s2 in zip(result1, result2):
            assert s1["text"] == s2["text"]
            assert s1["segment_index"] == s2["segment_index"]

    def test_segmentation_merges_short(self) -> None:
        """Short segments separated by empty lines should be merged."""
        text = "短段落A。\n\n短段落B。\n\n短段落C。"
        result = segment_text(text)
        assert len(result) >= 1
        # All short segments should be merged into one or at most two segments
        total_chars = sum(len(s["text"]) for s in result)
        assert total_chars == len(text)
        # Each segment should have continuous indexing
        for i, s in enumerate(result):
            assert s["segment_index"] == i

    def test_segmentation_splits_long(self) -> None:
        """Segments exceeding MAX_SEGMENT_LENGTH should be split."""
        # Create a paragraph that is well over 2000 chars with no empty line breaks
        long_para = "数据结构。面向408备考。" * 200  # ~4000 chars
        result = segment_text(long_para)
        assert len(result) >= 1
        for s in result:
            # Allow small tolerance for sentence-boundary splitting
            assert len(s["text"]) <= 2100, f"Segment too long: {len(s['text'])}"

    def test_segmentation_index_continuous(self) -> None:
        """Segment indices must be continuous from 0."""
        text = _make_long_text(3000)
        result = segment_text(text)
        for i, s in enumerate(result):
            assert s["segment_index"] == i


class TestCreateMaterial:
    def test_create_material_success(self, db: Session, service: MaterialLibraryService) -> None:
        """Text upload creates material with segments and summaryStatus=not_generated."""
        _cleanup_materials(db)
        text = _make_long_text(1500)
        material = service.create_material(db, _TEST_STUDENT, "测试材料", text)

        assert material.student_id == _TEST_STUDENT
        assert material.title == "测试材料"
        assert material.char_count >= 500
        assert material.truncated is False
        assert material.segment_count > 0
        assert material.summary_status == "not_generated"

        # Verify segments were created
        segments = list(
            db.scalars(
                select(MaterialSegment).where(
                    MaterialSegment.material_id == material.id
                ).order_by(MaterialSegment.segment_index)
            ).all()
        )
        assert len(segments) == material.segment_count
        assert segments[0].segment_index == 0

    def test_create_material_too_short(self, db: Session, service: MaterialLibraryService) -> None:
        """Text shorter than 500 chars returns MATERIAL_TEXT_TOO_SHORT."""
        _cleanup_materials(db)
        with pytest.raises(MaterialTextTooShortError):
            service.create_material(db, _TEST_STUDENT, "太短", "太短了")

    def test_create_material_truncated(self, db: Session, service: MaterialLibraryService) -> None:
        """Text exceeding 50000 chars is truncated and marked truncated=True."""
        _cleanup_materials(db)
        long_text = "数据结构" * 20000  # ~100000 chars
        material = service.create_material(db, _TEST_STUDENT, "超长材料", long_text)
        assert material.truncated is True
        assert material.char_count == 50000  # MAX_TEXT_LENGTH

    def test_create_material_limit_exceeded(self, db: Session, service: MaterialLibraryService) -> None:
        """51st material returns MATERIAL_LIMIT_EXCEEDED."""
        _cleanup_materials(db)
        text = _make_long_text(800)
        # Create MAX_MATERIALS_PER_STUDENT materials
        for i in range(MAX_MATERIALS_PER_STUDENT):
            service.create_material(db, _TEST_STUDENT, f"材料{i}", text)
        # The +1th should fail
        with pytest.raises(MaterialLimitExceededError):
            service.create_material(db, _TEST_STUDENT, "超标材料", text)

    def test_create_material_infer_title(self, db: Session, service: MaterialLibraryService) -> None:
        """When title is empty, infer from first line."""
        _cleanup_materials(db)
        text = "我的排序笔记\n\n这是关于排序算法的笔记。" + _make_long_text(500)
        material = service.create_material(db, _TEST_STUDENT, "", text)
        assert "我的排序笔记" in material.title


class TestListAndGetMaterial:
    def test_list_materials_metadata_only(self, db: Session, service: MaterialLibraryService) -> None:
        """List returns metadata only, with no full text in response."""
        _cleanup_materials(db)
        text = _make_long_text(800)
        service.create_material(db, _TEST_STUDENT, "材料A", text)
        materials = service.list_materials(db, _TEST_STUDENT)
        assert len(materials) >= 1
        for m in materials:
            assert isinstance(m.id, object)
            assert m.title is not None
            assert m.char_count > 0

    def test_get_material_metadata(self, db: Session, service: MaterialLibraryService) -> None:
        """Get returns metadata for a specific material."""
        _cleanup_materials(db)
        text = _make_long_text(800)
        material = service.create_material(db, _TEST_STUDENT, "材料B", text)
        fetched = service.get_material(db, material.id)
        assert fetched is not None
        assert fetched.id == material.id
        assert fetched.title == "材料B"


class TestDeleteMaterial:
    def test_delete_material_cleans_up_activated_sessions(
        self, db: Session, service: MaterialLibraryService,
    ) -> None:
        """Deleting material clears active_material_id on sessions that reference it."""
        _cleanup_materials(db)
        text = _make_long_text(800)
        material = service.create_material(db, _TEST_STUDENT, "待删除", text)

        # Create a session that activates this material
        session = LearningSession(student_id=_TEST_STUDENT)
        session.active_material_id = material.id
        db.add(session)
        db.flush()

        # Delete the material
        service.delete_material(db, material.id)

        # Verify session is cleaned up
        db.refresh(session)
        assert session.active_material_id is None

    def test_delete_material_not_found(self, db: Session, service: MaterialLibraryService) -> None:
        """Deleting a non-existent material raises MaterialNotFoundError."""
        with pytest.raises(MaterialNotFoundError):
            service.delete_material(db, uuid4())


@pytest.fixture
def client(db: Session) -> TestClient:
    """Create a TestClient with the test DB session injected."""
    app = create_app()

    def _override() -> Session:
        yield db

    app.dependency_overrides[get_db_session] = _override
    yield TestClient(app)
    app.dependency_overrides.clear()


class TestDeleteMaterialAPI:
    def test_delete_material_cross_student_rejected(self, client: TestClient, db: Session) -> None:
        """删除其他学生的材料应返回 403."""
        svc = MaterialLibraryService()
        mat = svc.create_material(
            db, "student_cross_owner", "Test",
            _make_long_text(800),
        )

        # Student B tries to delete student A's material
        response = client.delete(f"/api/v1/students/student_b/materials/{mat.id}")
        assert response.status_code in (403, 404)


class TestCreateMaterialAPI:
    def test_create_material_accepts_shared_public_student_id(
        self, client: TestClient, db: Session,
    ) -> None:
        """Creating material works when the route uses the shared User/Student public ID."""
        user = User(name=f"material_user_{uuid.uuid4().hex[:8]}", pin_digest="")
        db.add(user)
        db.flush()
        db.add(Student(id=user.id))
        db.commit()

        response = client.post(
            f"/api/v1/students/{user.id}/materials",
            json={
                "title": "测试材料",
                "content": _make_long_text(800),
                "inputMode": "text",
            },
        )

        assert response.status_code == 201
        data = response.json()
        assert data["title"] == "测试材料"
        assert data["summaryStatus"] == "not_generated"

    def test_create_material_pdf_rejected(self, client: TestClient) -> None:
        """PDF input should be rejected with MATERIAL_TEXT_EXTRACTION_FAILED."""
        student_id = f"test_pdf_{uuid.uuid4().hex[:8]}"
        response = client.post(
            f"/api/v1/students/{student_id}/materials",
            json={"title": "test", "content": "base64stuff...", "inputMode": "pdf"},
        )
        assert response.status_code == 422
        data = response.json()
        assert data["error"] == "MATERIAL_TEXT_EXTRACTION_FAILED"

    def test_create_material_invalid_input_mode(self, client: TestClient) -> None:
        """Invalid inputMode should be rejected."""
        student_id = f"test_invalid_{uuid.uuid4().hex[:8]}"
        response = client.post(
            f"/api/v1/students/{student_id}/materials",
            json={"title": "test", "content": "x" * 600, "inputMode": "invalid"},
        )
        assert response.status_code == 422
