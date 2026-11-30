"""Materials API: student-scoped material library CRUD endpoints."""

import logging
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.error_codes import ErrorCode
from app.db.session import get_db_session
from app.models.runtime import Material, Student
from app.services.material_library import (
    MaterialLibraryService,
    MaterialLimitExceededError,
    MaterialNotFoundError,
    MaterialNotOwnedError,
    MaterialTextTooShortError,
)

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/students/{student_id}/materials", tags=["materials"])


class CreateMaterialRequest(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    title: str = Field(default="", max_length=255)
    content: str = Field(min_length=1)
    input_mode: str = Field(default="text", alias="inputMode")


class MaterialMetadataResponse(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    material_id: str = Field(alias="materialId")
    title: str
    char_count: int = Field(alias="charCount")
    truncated: bool
    segment_count: int = Field(alias="segmentCount")
    summary_status: str = Field(alias="summaryStatus")
    summary_provider: str | None = Field(None, alias="summaryProvider")
    created_at: str | None = Field(None, alias="createdAt")


class MaterialCreateResponse(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    material_id: str = Field(alias="materialId")
    title: str
    char_count: int = Field(alias="charCount")
    truncated: bool
    segment_count: int = Field(alias="segmentCount")
    summary_status: str = Field(alias="summaryStatus")
    created_at: str | None = Field(None, alias="createdAt")


_COMMON_ERROR_RESPONSES: dict[int, dict[str, object]] = {
    404: {"description": "Material not found"},
    409: {"description": "Material limit exceeded"},
    422: {"description": "Validation failed"},
}


def _material_to_metadata(m: Material) -> dict[str, object]:
    return {
        "materialId": str(m.id),
        "title": m.title,
        "charCount": m.char_count,
        "truncated": m.truncated,
        "segmentCount": m.segment_count,
        "summaryStatus": m.summary_status,
        "summaryProvider": m.summary_provider,
        "createdAt": m.created_at.isoformat() if m.created_at else None,
    }


def _get_library_service() -> MaterialLibraryService:
    return MaterialLibraryService()


def _require_student(db: Session, student_id: str) -> None:
    """Raise 404 if no student exists for the shared public ID."""
    try:
        student_uuid = UUID(student_id)
    except ValueError:
        student_uuid = None

    student = db.get(Student, student_uuid) if student_uuid is not None else None
    if student is None:
        raise HTTPException(
            status_code=404,
            detail={
                "error": ErrorCode.USER_NOT_FOUND,
                "message": f"student {student_id} not found",
            },
        )


@router.post("", status_code=status.HTTP_201_CREATED, responses=_COMMON_ERROR_RESPONSES)
def create_material(
    student_id: str,
    payload: CreateMaterialRequest,
    db: Session = Depends(get_db_session),
    service: MaterialLibraryService = Depends(_get_library_service),
) -> dict[str, object]:
    """Create a new material from text content.

    Structure layer runs synchronously: normalization, truncation, segmentation.
    Content layer (summary) is async — triggered separately.
    """

    # Validate input mode before student check so structural errors
    # are caught first (PDF/rejected, invalid mode, etc.)
    if payload.input_mode not in ("text", "pdf"):
        raise HTTPException(
            status_code=422,
            detail={
                "error": ErrorCode.REQUEST_VALIDATION_FAILED,
                "message": "inputMode must be 'text' or 'pdf'",
                "details": {"field": "inputMode", "value": payload.input_mode},
            },
        )

    if payload.input_mode == "pdf":
        raise HTTPException(
            status_code=422,
            detail={
                "error": ErrorCode.MATERIAL_TEXT_EXTRACTION_FAILED,
                "message": "PDF support is not available in 1.0. Please use text input instead.",
                "details": {"inputMode": "pdf", "reason": "pdf_not_supported"},
            },
        )

    _require_student(db, student_id)

    try:
        material = service.create_material(
            db,
            student_id=student_id,
            title=payload.title,
            content=payload.content,
            input_mode=payload.input_mode,
        )
    except MaterialTextTooShortError as exc:
        raise HTTPException(
            status_code=422,
            detail={
                "error": ErrorCode.MATERIAL_TEXT_TOO_SHORT,
                "message": str(exc),
                "details": {"minChars": 500},
            },
        ) from exc
    except MaterialLimitExceededError as exc:
        raise HTTPException(
            status_code=409,
            detail={
                "error": ErrorCode.MATERIAL_LIMIT_EXCEEDED,
                "message": str(exc),
                "details": {"maxMaterials": 50},
            },
        ) from exc

    return {
        "materialId": str(material.id),
        "title": material.title,
        "charCount": material.char_count,
        "truncated": material.truncated,
        "segmentCount": material.segment_count,
        "summaryStatus": material.summary_status,
        "createdAt": material.created_at.isoformat() if material.created_at else None,
    }


@router.get("", responses=_COMMON_ERROR_RESPONSES)
def list_materials(
    student_id: str,
    db: Session = Depends(get_db_session),
    service: MaterialLibraryService = Depends(_get_library_service),
) -> dict[str, list[dict[str, object]]]:
    """List all materials for a student. Returns metadata only, no full text."""
    materials = service.list_materials(db, student_id)
    return {"materials": [_material_to_metadata(m) for m in materials]}


@router.get("/{material_id}", responses=_COMMON_ERROR_RESPONSES)
def get_material(
    student_id: str,
    material_id: UUID,
    db: Session = Depends(get_db_session),
    service: MaterialLibraryService = Depends(_get_library_service),
) -> dict[str, object]:
    """Get material metadata. Does NOT include full text or segments."""
    material = service.get_material(db, material_id)
    if material is None:
        raise HTTPException(
            status_code=404,
            detail={
                "error": ErrorCode.MATERIAL_NOT_FOUND,
                "message": f"material {material_id} not found",
            },
        )
    if material.student_id != student_id:
        raise HTTPException(
            status_code=404,
            detail={
                "error": ErrorCode.MATERIAL_NOT_FOUND,
                "message": "material not found",
            },
        )
    return _material_to_metadata(material)


@router.delete("/{material_id}", status_code=status.HTTP_204_NO_CONTENT, responses=_COMMON_ERROR_RESPONSES)
def delete_material(
    student_id: str,
    material_id: UUID,
    db: Session = Depends(get_db_session),
    service: MaterialLibraryService = Depends(_get_library_service),
) -> None:
    """Hard-delete a material and clean up all session references.

    Ownership check: verifies the material belongs to the requesting student.
    """
    material = db.get(Material, material_id)
    if material is None:
        raise HTTPException(
            status_code=404,
            detail={
                "error": ErrorCode.MATERIAL_NOT_FOUND,
                "message": f"material {material_id} not found",
            },
        )
    if material.student_id != student_id:
        raise HTTPException(
            status_code=403,
            detail={
                "error": ErrorCode.MATERIAL_NOT_OWNED_BY_STUDENT,
                "message": "material does not belong to this student",
            },
        )
    try:
        service.delete_material(db, material_id)
    except MaterialNotFoundError as exc:
        raise HTTPException(
            status_code=404,
            detail={
                "error": ErrorCode.MATERIAL_NOT_FOUND,
                "message": str(exc),
            },
        ) from exc
