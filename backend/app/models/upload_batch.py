"""Upload batch / file item ORM models for 资料研读富上传.

These tables track batch-level and per-file parsing progress without
requiring real Office/OCR parsers.  Failed/rejected items never create
material records.
"""

from __future__ import annotations

import enum
from datetime import datetime
from uuid import UUID

from sqlalchemy import (
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    func,
)
from sqlalchemy.dialects.postgresql import UUID as PostgreSQLUUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, TimestampMixin, UUIDPrimaryKeyMixin


class UploadBatchStatusEnum(str, enum.Enum):
    """资料研读上传批次状态枚举（与 schema 层同步）。"""
    UPLOADED = "uploaded"
    PROCESSING = "processing"
    COMPLETED = "completed"
    PARTIAL_FAILED = "partial_failed"
    FAILED = "failed"


class UploadFileItemStatusEnum(str, enum.Enum):
    """资料研读上传文件项状态枚举（与 schema 层同步）。"""
    UPLOADED = "uploaded"
    PARSING = "parsing"
    PARSED = "parsed"
    REJECTED = "rejected"
    FAILED = "failed"


class UploadBatch(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """资料研读上传批次表。

    记录一次上传动作的批次状态，包含所有文件项的处理进度。
    批次不作为资料语义边界，只作为上传动作、UI 分组和处理追踪边界。
    """
    __tablename__ = "upload_batches"
    __table_args__ = (
        Index("ix_upload_batches_session_status", "learning_session_id", "status"),
    )

    learning_session_id: Mapped[UUID] = mapped_column(
        PostgreSQLUUID(as_uuid=True),
        ForeignKey("learning_sessions.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    title: Mapped[str | None] = mapped_column(String(255), nullable=True, default=None)
    status: Mapped[str] = mapped_column(
        String(32),
        nullable=False,
        default=UploadBatchStatusEnum.UPLOADED.value,
    )
    completed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True,
    )

    file_items: Mapped[list["UploadFileItem"]] = relationship(
        back_populates="batch",
        cascade="all, delete-orphan",
        order_by="UploadFileItem.created_at",
    )


class UploadFileItem(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """资料研读上传文件项表。

    记录批次内单个文件项的解析状态。成功解析后创建独立资料研读材料；
    失败/拒绝文件项不创建材料（material_id 为 None）。
    """
    __tablename__ = "upload_file_items"
    __table_args__ = (
        Index("ix_upload_file_items_batch_status", "batch_id", "status"),
    )

    batch_id: Mapped[UUID] = mapped_column(
        PostgreSQLUUID(as_uuid=True),
        ForeignKey("upload_batches.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    file_name: Mapped[str] = mapped_column(String(255), nullable=False)
    file_size_bytes: Mapped[int | None] = mapped_column(Integer, nullable=True)
    mime_type: Mapped[str | None] = mapped_column(String(128), nullable=True)
    status: Mapped[str] = mapped_column(
        String(32),
        nullable=False,
        default=UploadFileItemStatusEnum.UPLOADED.value,
    )
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    material_id: Mapped[UUID | None] = mapped_column(
        PostgreSQLUUID(as_uuid=True),
        ForeignKey("materials.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )

    batch: Mapped[UploadBatch] = relationship(back_populates="file_items")
