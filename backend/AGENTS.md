# AGENTS.md

## 适用范围

本目录包含 408 备考学习闭环演示项目的后端服务。技术栈包括 `uv`、FastAPI、SQLAlchemy、Alembic、PostgreSQL、Pydantic Settings 和
pytest。

## 常用命令

- 安装或同步依赖：`uv sync`
- 运行测试：`uv run pytest`
- 不连接数据库，仅生成迁移 SQL：`uv run alembic upgrade head --sql`
- 对本地数据库执行迁移：`uv run alembic upgrade head`
- 本地启动 API：`uv run uvicorn app.main:app --reload`
- 启动本地依赖（PostgreSQL/Redis/pi runtime）：`docker compose -f docker/docker-compose.yml up -d postgres redis agent-runtime`
- 本地默认后端为 `pi`（dispatch 与 LLM 均走 runtime）；显式回滚到 `python`/`openai` 的步骤见 `README.md`。

## 代码约定

- API 路由放在 `app/api/routes/` 下，并通过 `app/api/router.py` 注册。
- 配置集中放在 `app/core/config.py`；不要在路由处理器或模型中临时读取环境变量。
- 数据库 engine 和 session 设置放在 `app/db/`。
- ORM 模型放在 `app/models/`；当 Alembic 或测试需要时，通过包级 `__init__.py` 暴露模型导入。
- 优先使用代码库已有的 SQLAlchemy 2.x 显式类型化 ORM 写法。
- 不要在 FastAPI 进程内执行不可信的学生代码；判题必须走产品文档描述的隔离执行路径。

## 数据库迁移

- 修改 schema 时必须添加 Alembic 迁移。
- 迁移应当确定、可审查。
- 新增或修改迁移后，用 `uv run alembic upgrade head --sql` 验证迁移渲染结果。

## 测试

- 修改模型、配置、数据库或路由行为时，补充或更新 pytest 覆盖。
- 仅涉及后端的改动，优先使用直接的单元测试或集成测试，不要默认写宽泛端到端测试。
- 声称完成前运行 `uv run pytest`。
