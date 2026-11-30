"""ORM 基类与通用 Mixin：UUID 主键、自动时间戳。"""

from datetime import datetime
from uuid import UUID, uuid4

from sqlalchemy import DateTime, MetaData, func
from sqlalchemy.dialects.postgresql import UUID as PostgreSQLUUID
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

# SQLAlchemy 命名约定，便于 Alembic 自动生成约束名
convention = {
    "ix": "ix_%(column_0_label)s",
    "uq": "uq_%(table_name)s_%(column_0_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
    "pk": "pk_%(table_name)s",
}


class Base(DeclarativeBase):
    """所有 ORM 模型的基类，绑定统一命名约定。"""
    metadata = MetaData(naming_convention=convention)


class UUIDPrimaryKeyMixin:
    """为模型提供 UUID 主键字段 id，默认使用 uuid4() 生成。

    用法：
        class MyModel(UUIDPrimaryKeyMixin, TimestampMixin, Base):
            ...
    """
    id: Mapped[UUID] = mapped_column(
        PostgreSQLUUID(as_uuid=True),
        primary_key=True,
        default=uuid4,
    )


class TimestampMixin:
    """为模型提供 created_at / updated_at 自动时间戳字段。

    created_at：创建时由数据库自动填充。
    updated_at：创建时自动填充，更新时由 SQLAlchemy onupdate 自动刷新。
    """
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )
