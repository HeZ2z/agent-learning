# Frontend

`pnpm + Vite + React + TypeScript` 前端工程，承载 408 数据结构备考学习系统的用户界面。

## 页面与路由（hash 路由）

| 路由                       | 页面                 | 说明                                               |
| -------------------------- | -------------------- | -------------------------------------------------- |
| `#/`                       | StartPage            | 轻量身份入口：姓名 + 可选 PIN                      |
| `#/path`                   | PathPage             | 承载建档向导 / 诊断 / 路径地图                     |
| `#/path/{nodeId}`          | PathNodeLearningPage | 节点学习工作区（学习包 + 对话 + 练习入口）         |
| `#/path/{nodeId}/practice` | PathNodePracticePage | 节点练习页（提交 + 分数明细）                      |
| `#/user`                   | UserProfilePage      | 用户设置：PIN 管理与退出                           |
| `#/material-study`         | MaterialStudyPage    | 资料研读：上传材料、摘要、问答、局部资源、回流信号 |

顶层导航只保留路径页 / 用户页 / 资料研读页。起始页只在无身份时出现。

## 当前范围

- **Hash 路由**：6 个路由，`parseHashRoute()` 定义在 `src/app/routes.ts`
- **状态管理**：单 `LearningSessionView` 在 `App.tsx` 中通过 `useState` 持有，通过 `onSessionUpdated` 回调下传。`nextAction` 驱动页面切换
- **API 调用**：调用后端全部公开端点（identity、learning-sessions、materials、material-session、practice、workspace）
- **资料研读与学习页中央区共享**：
  - `ChatPanelShell` / `ChatBubble` / `ChatComposer` 由 `ConversationPanel` 和 `MaterialQuestionPanel` 共同导入
  - 引用交互采用 NotebookLM 式：scroll + 高亮（当前材料），切换材料 + scroll + 高亮（非当前材料）
- 无 React Query / 全局状态库

## 命令

```bash
pnpm dev         # 启动开发服务器
pnpm lint        # ESLint
pnpm typecheck   # TypeScript 类型检查
pnpm test        # Vitest
pnpm build       # 生产构建
```

当前前端验收以 `typecheck && test && build` 通过为准。

## 项目结构

```
frontend/src/
├── app/
│   ├── routes.ts              # Route 类型 + parseHashRoute()
│   ├── useHashRoute.ts        # useHashRoute() hook
│   └── App.tsx                # renderRoute() 映射页面组件
├── pages/                     # 页面组件
│   ├── StartPage.tsx           # 主路由入口
│   ├── PathPage.tsx            # 主路由：路径页
│   ├── PathNodeLearningPage.tsx  # 主路由：节点学习
│   ├── PathNodePracticePage.tsx  # 主路由：节点练习
│   ├── UserProfilePage.tsx     # 主路由：用户设置
│   ├── MaterialStudyPage.tsx   # 主路由：资料研读
│   ├── ProfilingPage.tsx       # PathPage 内部使用
│   ├── DiagnosisPage.tsx       # PathPage 内部使用
│   ├── LearnPage.tsx           # 历史兼容（旧单节点学习页）
│   └── LearnPracticePage.tsx   # 历史兼容（旧单节点练习页）
├── components/
│   ├── chat/                  # 共享聊天组件
│   │   ├── ChatPanelShell.tsx
│   │   ├── ChatBubble.tsx
│   │   ├── ChatComposer.tsx
│   │   ├── InlineCitations.tsx
│   │   └── useCitation.ts
│   ├── ConversationPanel.tsx  # 学习页对话区
│   ├── MaterialQuestionPanel.tsx  # 资料研读 QA 区（共享相同 chat 组件）
│   ├── MaterialWorkspace.tsx
│   ├── MaterialLibraryPanel.tsx
│   ├── MaterialSummaryPanel.tsx
│   ├── MaterialContentPanel.tsx
│   ├── BackflowSignalPanel.tsx
│   └── ...
├── lib/
│   ├── types.ts               # API 请求/响应类型
│   └── api/                   # API 客户端
└── features/
    ├── identity/
    └── start/
```
