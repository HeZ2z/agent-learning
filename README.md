# agent-learning

这是一个面向 408 数据结构备考的学习闭环仓库。根目录作为超项目入口，统一承载项目上下文、子模块引用和整体说明。

## 目录结构

- `backend/`：后端服务子模块，包含 FastAPI、SQLAlchemy、Alembic、PostgreSQL 和 pytest 相关代码。
- `frontend/`：前端子模块，预留给 React + Vite + TypeScript 应用。
- `agent-runtime/`：基于 pi 的 Node/TS Agent 运行时 sidecar，要求 Node ≥ 22.19、pnpm 10.30.3。
- `docs/`：设计与架构说明。
- `CONTEXT.md`：项目领域词汇、产品边界和关键术语定义。
- `docs/plan/`：规划和说明文档。

## 子模块

本仓库使用 Git submodule 管理后端、前端和 Agent 运行时三个仓库，子模块地址记录在 `.gitmodules`。

初始化或更新子模块：

```bash
git submodule update --init --recursive
```

查看子模块状态：

```bash
git submodule status --recursive
```

## 开发入口

进入对应子目录后，优先阅读本地 `AGENTS.md` 和 `README.md`。

### 后端

```bash
cd backend
uv sync
uv run pytest
uv run uvicorn app.main:app --reload
```

### 前端

当前前端仓库只有骨架和规划说明，后续实现完成后再补充具体启动命令和验证命令。

### Agent 运行时

基于 pi 的 Node/TS sidecar，要求 Node ≥ 22.19、pnpm 10.30.3。初始化子模块后：

```bash
cd agent-runtime
pnpm install --frozen-lockfile
pnpm lint
pnpm typecheck
pnpm test
pnpm build
```

本地启动：`AGENT_RUNTIME_TOKEN=dev-token pnpm dev`，健康检查：`curl http://127.0.0.1:8080/healthz`。容器化与环境变量说明以 `agent-runtime/README.md` 为准（Dockerfile、`AGENT_RUNTIME_TOKEN` 等）；根仓库暂不提供 runtime 的 compose 编排。

## 约定

- 产品语言以 `CONTEXT.md` 为准，默认使用“备考学习闭环”“学生画像”“学习路径”“学习包”等术语。
- 修改子目录内容前，先阅读该目录下的 `AGENTS.md`。
- 涉及子模块提交后，记得同步父仓库对子模块指针的引用。
