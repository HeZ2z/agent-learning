# AGENTS.md

## 适用范围

本目录包含 React + Vite + TypeScript 前端应用，使用 `pnpm` 管理依赖与脚本。

## 产品边界

- 构建 408 备考学习闭环的学习向导界面，不要做成通用仪表盘或营销站点。
- 前端状态应反映后端工作流状态；不要在浏览器中另造独立业务状态机。
- 将后端 API 结构视为明确契约。后端暴露 OpenAPI 后，优先使用生成或共享的 OpenAPI 派生类型。

## 目录结构

- `src/app/` 放应用入口、路由壳、providers 和顶层布局。
- `src/pages/` 放页面级视图。
- `src/components/` 放可复用展示组件。
- `src/features/` 放按领域拆分的功能切片。
- `src/lib/` 放 API 客户端、共享类型和工具函数。
- `public/` 放静态资源。

## 实现规则

- 应用代码使用 TypeScript。
- 功能代码按学习闭环概念分组，例如起始、诊断、学习会话、路径、学习包、反馈和 code lab。
- API 传输代码与 UI 组件之间保持清晰边界。
- 没有明确必要时，不要引入 UI 库或状态管理库。
- 视觉设计遵循 `CONTEXT.md` 的产品语气：聚焦学习、面向备考、由状态驱动。

## 验证

- 声称完成前运行项目的检查命令：`pnpm lint`、`pnpm typecheck`、`pnpm test` 和 `pnpm build`。
- 如果某项检查无法运行，说明原因和剩余风险。
