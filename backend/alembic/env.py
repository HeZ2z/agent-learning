"""Alembic 运行环境配置。

从 app.core.config 读取数据库 URL，支持离线和在线迁移两种模式。
"""
from logging.config import fileConfig

from alembic import context
from sqlalchemy import engine_from_config, pool

from app.core.config import settings
from app.db.base import Base
from app.models import resource_studio, runtime, upload_batch  # noqa: F401,F811  # 确保所有 ORM 模型被导入，供 Alembic 检测

# Alembic 配置对象
config = context.config

# 读取日志配置（从 alembic.ini 的 [loggers] 等段落）
if config.config_file_name is not None:
    fileConfig(config.config_file_name)

# 迁移目标：Base 包含的所有表元数据
target_metadata = Base.metadata


def get_url() -> str:
    """从项目 settings 获取数据库连接 URL。"""
    return settings.database_url


def run_migrations_offline() -> None:
    """离线模式：生成 SQL 脚本而不连接数据库。"""
    context.configure(
        url=get_url(),
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
    )

    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    """在线模式：直接连接数据库执行迁移。"""
    configuration = config.get_section(config.config_ini_section, {})
    configuration["sqlalchemy.url"] = get_url()
    connectable = engine_from_config(
        configuration,
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
    )

    with connectable.connect() as connection:
        context.configure(connection=connection, target_metadata=target_metadata)

        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
