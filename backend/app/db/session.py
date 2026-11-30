"""数据库会话管理：引擎、会话工厂与 FastAPI 依赖注入。"""

from collections.abc import Generator

from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import settings

# 全局引擎，pool_pre_ping=True 防止连接池中的 stale 连接
engine = create_engine(settings.database_url, pool_pre_ping=True)

# 会话工厂：autoflush=False 避免过早刷新，expire_on_commit=False 避免惰性加载过期
session_factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)


def get_db_session() -> Generator[Session, None, None]:
    """FastAPI Depends 函数，为每个请求提供独立的数据库会话。

    使用 with 语句在请求结束时自动回收连接回池。
    """
    with session_factory() as session:
        yield session
