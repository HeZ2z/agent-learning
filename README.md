# agent-learning

面向 408 数据结构备考的个性化学习闭环仓库。当前已整合为单一仓库（Monorepo），统一包含后端服务、前端应用、Agent 运行时 sidecar 与设计文档。

## 目录结构

- `backend/`：后端服务（FastAPI + SQLAlchemy + Alembic + PostgreSQL + Celery/Redis + pytest），使用 `uv` 管理。
- `frontend/`：前端应用（React 19 + Vite + TypeScript + Tailwind CSS + Vitest），使用 `pnpm` 管理。
- `agent-runtime/`：基于 pi 的 Node/TS Agent 运行时 sidecar（要求 Node ≥ 22.19、pnpm 10.30.3）。
- `docs/`：架构决策记录（`docs/adr/`）、设计文档（`docs/design/`）与规划文档（`docs/plan/`）。
- `CONTEXT.md`：项目领域词汇、产品边界和关键术语定义。
- `prd-v0.1-cn.md`：v0.1 产品需求文档。
- `AGENTS.md`：仓库级开发规范与协作约束（各子目录亦配有本地 `AGENTS.md`）。

## 开发入口

进入对应目录后，建议优先阅读该目录下的 `AGENTS.md` 和 `README.md`。

### 后端（`backend/`）

```bash
cd backend
uv sync
cp .env.example .env  # 按需配置环境变量
docker compose -f docker/docker-compose.yml up -d postgres redis agent-runtime
uv run alembic upgrade head
uv run pytest
uv run uvicorn app.main:app --reload
```

更多环境变量、SSE 事件流、Internal Agent API 与 `pi`/`python` 运行时切换说明见 `backend/README.md`。

### 前端（`frontend/`）

```bash
cd frontend
pnpm install --frozen-lockfile
pnpm dev
```

常用检查与构建命令：

```bash
pnpm lint
pnpm typecheck
pnpm test
pnpm build
```

页面路由与状态流转说明见 `frontend/README.md`。

### Agent 运行时（`agent-runtime/`）

要求 Node ≥ 22.19、pnpm 10.30.3：

```bash
cd agent-runtime
pnpm install --frozen-lockfile
pnpm lint
pnpm typecheck
pnpm test
pnpm build
```

本地单独启动：`AGENT_RUNTIME_TOKEN=dev-token pnpm dev`，健康检查：`curl http://127.0.0.1:8080/healthz`。也可通过 `backend/docker/docker-compose.yml` 与后端依赖服务一并编排启动；容器化与环境变量说明见 `agent-runtime/README.md`。

## CI

PR 与 push 到 `main` 会触发三条流水线（定义在 `.github/workflows/`），`main` 分支要求这些检查通过后才能合并：

- `Backend CI`：`pgvector/pgvector:pg18` + `redis:7-alpine` service 容器，`uv sync --frozen` → `alembic upgrade head` → `pytest`。
- `Frontend CI`：`pnpm lint` / `typecheck` / `test` / `build`。
- `Agent Runtime CI`：`pnpm lint` / `typecheck` / `test` / `build`。

依赖更新由 `.github/dependabot.yml` 覆盖：GitHub Actions、后端 `uv`、前端与 runtime 的 `pnpm`。

## 约定

- 产品语言以 `CONTEXT.md` 为准，默认使用“备考学习闭环”“学生画像”“学习路径”“学习包”等术语。
- 修改子目录内容前，先阅读该目录下的 `AGENTS.md`。
- 保持 `backend/`、`frontend/` 与 `agent-runtime/` 之间的 API 契约清晰明确，变更接口时同步更新对应文档与测试。
