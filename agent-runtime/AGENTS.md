# AGENTS.md

本文件约束 `agent-learning-agent-runtime` 仓库内的开发行为。更上层的产品上下文与领域词汇见 agent-learning 主仓库的 `CONTEXT.md`；本服务只承接 Agent Runtime sidecar 职责，不重述产品。

## 服务边界

- FastAPI 后端是领域事实与 `AgentRun` / `AgentTask` 状态的唯一权威；本服务不持有业务数据库。
- 本服务负责 pi agent loop、工具调度、provider、取消与 canonical 事件流。
- 进程内 run registry 不具备跨重启恢复能力；不要假设多副本共享状态。
- 当前 bootstrap 阶段使用 `fauxProvider()`。测试和本地开发禁止依赖真实 LLM key 或外部网络。

## 常用命令

```bash
pnpm install --frozen-lockfile
pnpm lint
pnpm typecheck
pnpm test
pnpm build
pnpm dev
```

提交 PR 前必须让 `pnpm lint && pnpm typecheck && pnpm test && pnpm build` 全部通过。

## 仓库约定

- **Conventional Commits**：`feat:` / `fix:` / `chore:` / `test:` / `ci:` / `docs:` / `refactor:`，必要时带 scope，例如 `feat(api): ...`。
- **一个 issue 一个分支一个 PR**：分支使用 `chore/...`、`feat/...`、`fix/...`；不要直接 push `main`，不要自行合并 PR。
- PR 描述使用中文，包含变更摘要、`Closes #<issue>`、验证命令与结果、风险/回滚、后续 issue。
- 改动保持小、可回滚，聚焦当前 issue；不做与 issue 无关的重构或依赖升级。

## 代码约定

- TypeScript strict + ESM；相对 import 必须带 `.js` 扩展名。
- 优先使用 Node 首方模块；不轻易引入 Web 框架或运行时依赖。
- 依赖版本必须精确锁定（`.npmrc` 已设置 `save-exact=true`），提交 `pnpm-lock.yaml`；新增依赖需在 PR 中说明理由。
- 新的行为必须有测试；HTTP 路由至少覆盖鉴权、成功路径与关键错误路径。
- 测试使用 pi `fauxProvider()`，不发起真实网络请求，不读取真实 API key。
- API 契约以 `README.md` 为准；改接口时同步更新 README 与测试。
- 安全：token 只从 `AGENT_RUNTIME_TOKEN` 读取；healthz 不鉴权；日志与错误响应不得包含 token、Authorization 头或请求体。

## 验证清单

- `pnpm lint`：ESLint flat config。
- `pnpm typecheck`：`tsc --noEmit`，包含 `src/` 与 `test/`。
- `pnpm test`：Vitest，faux provider 集成测试。
- `pnpm build`：输出到 `dist/`，构建产物不提交。
- 如改动 Docker 相关文件，额外确认镜像可构建且以非 root 运行。
