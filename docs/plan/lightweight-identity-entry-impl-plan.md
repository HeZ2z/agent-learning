# 轻量用户身份入口与续学恢复实施计划

> **状态**: 已完成（2026-06-22 评估）。实现侧有 `POST /identity`（create-vs-restore 自动判定）、`GET /users/{id}/resume-context`、`GET /users/{id}`、`POST/PUT/DELETE /users/{id}/pin`。前端 `StartPage` 姓名 + PIN 入口、`UserProfilePage` PIN 管理均已落地。

## 背景

当前前端起始页仍然依赖固定 `demo-student-408` 创建学习会话，身份入口并不存在真实的 **轻量用户身份** seam：

- [frontend/src/pages/StartPage.tsx](/abs/path/D:/Users/56385/Codes/Projects/agent-learning/frontend/src/pages/StartPage.tsx:30) 直接使用固定演示学生。
- [frontend/src/app/App.tsx](/abs/path/D:/Users/56385/Codes/Projects/agent-learning/frontend/src/app/App.tsx:74) 以“是否已有 `learningSession`”决定是否跳到路径页，没有账号层上下文。
- [frontend/src/pages/UserProfilePage.tsx](/abs/path/D:/Users/56385/Codes/Projects/agent-learning/frontend/src/pages/UserProfilePage.tsx:1) 仍是占位页。
- 后端当前公开的动作驱动入口仍从 `POST /learning-sessions` 开始，缺少账号层 **用户** 入口与只读续接 seam。

本计划把已确认的 identity 规则收口为一份可实现的后端 API 清单和前端状态机，作为后续编码依据。事实源如下：

- [CONTEXT.md](../../CONTEXT.md)
- [docs/adr/0018-account-user-shared-id-student.md](../adr/0018-account-user-shared-id-student.md)
- [docs/adr/0019-path-page-owns-prepath-states.md](../adr/0019-path-page-owns-prepath-states.md)
- [docs/adr/0020-lightweight-identity-entry.md](../adr/0020-lightweight-identity-entry.md)

## 目标

1. 引入账号层 **用户** 的真实创建/恢复入口，不再使用固定演示学生。
2. 提供一个深的 identity seam：调用方只声明“我是谁”，后端返回“接下来去哪里”。
3. 保持 **路径页** 作为唯一长期学习入口；起始页只在无当前身份上下文时出现。
4. 让 **用户 Profile 页** 成为薄设置页，只承载 PIN 管理和退出当前用户。
5. 让启动恢复、刷新恢复、切换用户、身份失效都有统一且可测试的收口行为。

## 非目标

- 不引入 JWT、OAuth、邮箱验证、找回 PIN、权限后台。
- 不支持多用户本地切换。
- 不支持用户改名、删除用户、合并用户。
- 不把 **用户 Profile 页** 扩展为学习画像页、学习会话列表页或资料研读材料管理页。
- 不在 identity seam 内返回完整 **学习会话** 投影或完整路径地图。

## 已确认的领域结论

### 账号层与学习层

- **用户** 是账号层入口，**学生** 是学习层容器；二者 1:1 且共享同一公开 ID。
- 前端本地只保存 `{ userId, userName }`，不保存 `studentId`，即使当前值相同。
- UI 文案对学生尽量使用“个人资料”“恢复设置”“继续学习”等自然表达，不直接暴露 `User` / `Student` 术语。

### 轻量用户身份

- 起始页使用单表单单提交动作完成“创建或恢复”判定。
- 姓名是 **轻量用户身份** 的公开标识，1.0 要求全局唯一。
- 不允许重名用户，不允许自动改名，不允许 `张三(2)` 一类兜底名称。
- **用户 PIN** 可选，必须是 4-6 位纯数字；后端只保存哈希。
- 已设置 PIN 的 **用户** 恢复时必须提供正确 PIN；空 PIN、错误 PIN，或对无 PIN 用户错误地按“有 PIN 模式”恢复，都属于身份恢复冲突。

### 学习会话与恢复落点

- 一个 **用户** 在 1.0 只有一条当前活跃 **学习会话**。
- 恢复 **轻量用户身份** 后总是回到这条会话，不做会话列表。
- `POST /identity` 不创建 **学习会话**。
- 当 `resumeContext.hasSession = false` 时，由 **路径页** 直接渲染建档前置态。
- 第一条 **学习会话** 只能由路径页里的显式开始动作创建。

### 用户 Profile 页

- **用户 Profile 页** 是薄设置页。
- 只读展示：`id`、`name`、`hasPin`。
- 动作：设置 PIN、修改 PIN、清除 PIN、退出当前用户。
- 不展示：**学生画像**、**学习会话** 列表、资料研读材料管理。

## 架构收口

### 深 Module 与浅 Module

当前“起始页 + 学习会话创建”是个浅 module：前端知道固定演示学生 ID，知道要立即创建学习会话，知道成功后必须跳 `#/path`。删除它不会让复杂度回到一个地方，只会把复杂度扩散。

本计划要把复杂度收回一个深 module：**轻量用户身份入口**。

它的 **interface** 应该只暴露两条 seam：

```text
POST /api/v1/identity
GET  /api/v1/users/{userId}/resume-context
```

调用方 leverage：

- 不再自行判断“创建还是恢复”。
- 不再拼接“当前用户 -> 当前学习会话 -> 下一步动作”三段读取。
- 不再持有“一个浏览器可能同时有多个本地身份”的前端分支。

维护者 locality：

- 身份恢复规则集中在账号层 module。
- 启动恢复和本地失效逻辑只写一套。
- Profile 页与起始页共享同一套错误机器码，不再各自猜测 message。

### 推荐的模块 seam

后端建议新增或收口以下 module：

- `backend/app/api/routes/identity.py`
  账号层 identity 入口与 resume-context 读端点。
- `backend/app/api/routes/users.py`
  账号层用户投影与 PIN 管理端点。
- `backend/app/services/identity.py`
  建立或恢复 **轻量用户身份** 的 orchestrator module。
- `backend/app/services/user_profile.py`
  `{ id, name, hasPin }` 账号层投影 module。
- `backend/app/services/user_pin.py`
  `set_pin` / `change_pin` / `clear_pin` 三个动作 module。

前端建议新增或收口以下 module：

- `frontend/src/lib/currentUser.ts`
  本地 `{ userId, userName }` 持久化与失效清理。
- `frontend/src/lib/api/identity.ts`
  `POST /identity` 与 `GET /users/{id}/resume-context` adapter。
- `frontend/src/lib/api/users.ts`
  `GET /users/{id}` 与 PIN 管理 adapter。
- `frontend/src/features/identity/`
  起始页表单状态、错误子码映射、启动恢复流程。

## 后端 API 清单

### 1. 建立或恢复轻量用户身份

```text
POST /api/v1/identity
```

#### 请求体

```json
{
  "name": "张三",
  "pin": "123456"
}
```

约束：

- `name` 必填，非空字符串，最大长度 128。
- `pin` 可选；若提供，必须为 4-6 位纯数字字符串。

#### 判定规则

1. 同名不存在 -> 创建新 **用户** 与同 ID **学生**。
2. 同名存在且该用户无 PIN，且本次未填 PIN -> 恢复。
3. 同名存在且该用户有 PIN，本次未填 PIN -> `409 PIN_REQUIRED`。
4. 同名存在且该用户有 PIN，本次填错 PIN -> `409 PIN_MISMATCH`。
5. 同名存在且该用户无 PIN，但本次填写 PIN -> `409 PIN_NOT_EXPECTED`。

#### 成功响应

```json
{
  "user": {
    "id": "7e7f4c2e-2a9f-4fb7-98f0-a928f0e9d0b3",
    "name": "张三"
  },
  "resumeContext": {
    "hasSession": true,
    "sessionId": "eb8c9fd2-8029-457e-9081-782032ec3f89",
    "nextAction": "open_next_node",
    "nextActionTargetNodeId": "6dd90c48-c8b6-4780-81dd-c06092e52d22"
  }
}
```

`resumeContext` 严格限制为四个字段：

- `hasSession: boolean`
- `sessionId: string | null`
- `nextAction: string | null`
- `nextActionTargetNodeId: string | null`

当 `hasSession = false` 时，后三个字段必须都是 `null`。

#### 错误

- `422 REQUEST_VALIDATION_FAILED`
- `409 PIN_REQUIRED`
- `409 PIN_MISMATCH`
- `409 PIN_NOT_EXPECTED`

### 2. 启动恢复 / 刷新恢复

```text
GET /api/v1/users/{userId}/resume-context
Header: X-Current-User-Id: {userId}
```

#### 成功响应

与 `POST /identity` 保持完全同形状：

```json
{
  "user": {
    "id": "7e7f4c2e-2a9f-4fb7-98f0-a928f0e9d0b3",
    "name": "张三"
  },
  "resumeContext": {
    "hasSession": false,
    "sessionId": null,
    "nextAction": null,
    "nextActionTargetNodeId": null
  }
}
```

#### 错误

- `404 USER_NOT_FOUND`
- `403 USER_IDENTITY_MISMATCH`

### 3. 读取用户 Profile 投影

```text
GET /api/v1/users/{userId}
Header: X-Current-User-Id: {userId}
```

#### 成功响应

```json
{
  "id": "7e7f4c2e-2a9f-4fb7-98f0-a928f0e9d0b3",
  "name": "张三",
  "hasPin": true
}
```

#### 错误

- `404 USER_NOT_FOUND`
- `403 USER_IDENTITY_MISMATCH`

### 4. 设置 PIN（当前无 PIN）

```text
POST /api/v1/users/{userId}/pin
Header: X-Current-User-Id: {userId}
```

#### 请求体

```json
{
  "newPin": "123456"
}
```

#### 成功响应

成功后直接返回更新后的账号层投影：

```json
{
  "id": "7e7f4c2e-2a9f-4fb7-98f0-a928f0e9d0b3",
  "name": "张三",
  "hasPin": true
}
```

#### 错误

- `422 REQUEST_VALIDATION_FAILED`
- `403 USER_IDENTITY_MISMATCH`
- `409 PIN_ALREADY_SET`

### 5. 修改 PIN（当前有 PIN）

```text
PUT /api/v1/users/{userId}/pin
Header: X-Current-User-Id: {userId}
```

#### 请求体

```json
{
  "currentPin": "123456",
  "newPin": "654321"
}
```

#### 成功响应

```json
{
  "id": "7e7f4c2e-2a9f-4fb7-98f0-a928f0e9d0b3",
  "name": "张三",
  "hasPin": true
}
```

#### 错误

- `422 REQUEST_VALIDATION_FAILED`
- `403 USER_IDENTITY_MISMATCH`
- `409 PIN_NOT_SET`
- `409 PIN_MISMATCH`

### 6. 清除 PIN（当前有 PIN）

```text
DELETE /api/v1/users/{userId}/pin
Header: X-Current-User-Id: {userId}
```

#### 请求体

```json
{
  "currentPin": "654321"
}
```

备注：

- 1.0 演示环境允许 `DELETE` 携带请求体，前端 fetch 与 FastAPI 都可处理。
- 若后续接入更复杂的反向代理或网关，可能需要把该动作调整为 `POST /api/v1/users/{userId}/pin/clear`，以避免 `DELETE with body` 的互操作风险。

#### 成功响应

```json
{
  "id": "7e7f4c2e-2a9f-4fb7-98f0-a928f0e9d0b3",
  "name": "张三",
  "hasPin": false
}
```

#### 错误

- `422 REQUEST_VALIDATION_FAILED`
- `403 USER_IDENTITY_MISMATCH`
- `409 PIN_NOT_SET`
- `409 PIN_MISMATCH`

### 7. 现有学习会话端点的衔接约束

保留现有 seam：

```text
POST /api/v1/learning-sessions
GET  /api/v1/learning-sessions/{sessionId}
```

但角色变化如下：

- 不再从起始页直接调用 `POST /learning-sessions`。
- 只在 **路径页** 的“开始建档/开始备考学习闭环”显式动作里调用。
- 创建会话请求的 `studentId` 来自当前 `userId` 对应的共享公开 ID，而不是固定演示学生。
- 需要新增“同一用户已有当前活跃学习会话时禁止再建”的冲突规则。

应用层改造要求：

- [backend/app/services/learning_sessions.py](/abs/path/D:/Users/56385/Codes/Projects/agent-learning/backend/app/services/learning_sessions.py:88) 中的 `_create_session` 当前是无条件创建。
- 为满足“一个 **用户** 只维护一条当前活跃 **学习会话**”的规则，`_create_session` 必须先查当前 `student_id` 是否已存在学习会话。
- 若已存在，则返回 `409 + ACTIVE_LEARNING_SESSION_ALREADY_EXISTS`，而不是再创建第二条活跃会话。
- 该规则先以应用层校验落地，不要求立即引入新的数据库唯一列；历史会话的保留与“当前活跃”判定在 1.0 中先由应用层控制。

建议新增错误码：

- `USER_NOT_FOUND`
- `USER_IDENTITY_MISMATCH`
- `PIN_REQUIRED`
- `PIN_MISMATCH`
- `PIN_NOT_EXPECTED`
- `PIN_ALREADY_SET`
- `PIN_NOT_SET`
- `ACTIVE_LEARNING_SESSION_ALREADY_EXISTS`

## 数据约束与迁移前提

本计划涉及的 identity 规则与当前 runtime model 存在两处需要显式对齐的地方，编码前必须先确认：

### 1. 用户姓名唯一性

当前 [backend/app/models/runtime.py](/abs/path/D:/Users/56385/Codes/Projects/agent-learning/backend/app/models/runtime.py:199) 中 `users` 表约束为：

```python
UniqueConstraint("name", "pin_digest", name="uq_users_name_pin_digest")
```

但本计划已确定：

- 姓名是 **轻量用户身份** 的公开标识
- 1.0 不允许重名用户

因此实现前必须二选一并写进迁移方案：

1. 将数据库约束改为 `name` 全局唯一，并为现有数据做兼容检查。
2. 暂时保留旧约束，但在应用层强制 `name` 唯一，并明确这只是过渡状态。

推荐答案：直接把数据库约束收口到 `name` 全局唯一，避免“应用层说不允许重名，数据库层仍允许”的浅 seam。

### 2. 可选 PIN 的持久化表示

当前 [backend/app/models/runtime.py](/abs/path/D:/Users/56385/Codes/Projects/agent-learning/backend/app/models/runtime.py:203) 中 `User.pin_digest` 为 `nullable=False`。

但本计划已确定：

- **用户 PIN** 可选
- `hasPin` 只是“当前是否存在 PIN 哈希”的派生事实

实现前必须明确“无 PIN 用户”如何落库：

1. 保持 `pin_digest` 非空，使用空字符串或稳定哨兵值表达“无 PIN”。
2. 将 `pin_digest` 改为 `nullable=True`，用 `NULL` 表达“无 PIN”。

推荐答案：若希望 domain fact 更直接，使用 `nullable=True` 更自然；若想减少迁移幅度，也可保留非空列并用稳定空值表达“无 PIN”。无论选哪种，都必须在代码、校验与 `hasPin` 派生规则中保持一致。

### 3. 本次计划对迁移的最低要求

- 若采用“`name` 全局唯一”或“`pin_digest nullable=True`”，则必须新增 Alembic 迁移。
- 若决定暂时维持现有 schema，仅先做应用层守卫，也必须在实施阶段加入一节“为何暂不迁移”的说明，避免未来实现者误以为计划漏了迁移。
- 无论最终是否新增迁移，都应先做一次数据前提检查：确认 `users` 与 `students` 的 1:1 对应没有破坏，确认不存在违背新规则的历史数据。

## 前端状态机

### 本地身份上下文

本地只维护一条当前身份上下文：

```ts
type CurrentUser = {
  userId: string;
  userName: string;
};
```

约束：

- 只存 `userId` / `userName`
- 不存 PIN
- 不存 `studentId`
- 不做多用户列表

合法状态只有三种：

1. `null`
2. `{ userId, userName }` 且远端可续接
3. `{ userId, userName }` 但远端失效 -> 自动清空 -> 退回 `null`

### 应用启动状态机

```text
app_boot
  -> no_current_user
     -> render_start_page

  -> has_current_user
     -> render_boot_loading
     -> GET /users/{id}/resume-context
        -> 200 -> store currentUser(normalized) -> route #/path
        -> 404 USER_NOT_FOUND -> clear currentUser -> route #/start
        -> 403 USER_IDENTITY_MISMATCH -> clear currentUser -> route #/start
```

要求：

- 有本地身份上下文时，不先闪起始页。
- 启动恢复期间使用轻量加载态。
- 成功后直接落 `#/path`。

### 起始页状态机

```text
idle
  -> submit(name, pin?)
     -> posting_identity
        -> 200 -> persist { userId, userName } -> route #/path
        -> 422 -> stay_form + inline_error
        -> 409 PIN_REQUIRED -> keep_name + focus_pin + inline_error
        -> 409 PIN_MISMATCH -> keep_name + focus_pin + inline_error
        -> 409 PIN_NOT_EXPECTED -> keep_name + clear_or_ignore_pin_prompt
```

交互约束：

- 默认主路径是“只输姓名直接回车提交”。
- 不做姓名是否存在、是否有 PIN 的预探测。
- `409` 一律在表单内处理，不跳错误页，不清空姓名。
- 起始页成功后立即进入 `#/path`，不显示成功中间态。

### 路径页状态机

```text
route_#/path
  -> no_learning_session
     -> render_pre_path_state
     -> start_learning_loop
        -> POST /learning-sessions
        -> GET /learning-sessions/{id}

  -> has_learning_session
     -> GET /learning-sessions/{id}
        -> nextAction = submit_profiling -> render ProfilingWizard
        -> nextAction = submit_diagnosis -> render DiagnosisPage
        -> else -> render path map
```

路径页与 identity seam 的关系：

- `resumeContext` 只负责告诉路径页“有没有当前会话，以及目标在哪里”。
- 完整学习投影仍由 `GET /learning-sessions/{id}` 获取。
- 路径页不从起始页继承完整 `LearningSessionView`。

### 用户 Profile 页状态机

```text
route_#/user
  -> GET /users/{id}
     -> 200 -> render account projection
     -> 404/403 -> clear currentUser -> route #/start

  -> set_pin
     -> POST /users/{id}/pin
     -> 200 -> update local user profile state
     -> 422/409 -> inline_error

  -> change_pin
     -> PUT /users/{id}/pin
     -> 200 -> update local user profile state
     -> 422/409 -> inline_error

  -> clear_pin
     -> confirm_risk
     -> DELETE /users/{id}/pin
     -> 200 -> update local user profile state
     -> 422/409 -> inline_error

  -> sign_out
     -> clear currentUser + clear learning state + route #/start
```

交互约束：

- 所有 PIN 错误都在区块内做内联提示。
- 修改或清除 PIN 成功后，不打断当前身份上下文，不跳回起始页。
- 清除 PIN 前必须验证当前 PIN，并做强确认提示。

## 类型与前端 adapter 计划

### 推荐新增类型

`frontend/src/lib/types.ts`

```ts
export interface CurrentUser {
  userId: string;
  userName: string;
}

export interface UserProfileView {
  id: string;
  name: string;
  hasPin: boolean;
}

export interface ResumeContext {
  hasSession: boolean;
  sessionId: string | null;
  nextAction: NextAction | null;
  nextActionTargetNodeId: string | null;
}

export interface IdentityResponse {
  user: {
    id: string;
    name: string;
  };
  resumeContext: ResumeContext;
}
```

### 推荐新增 adapter

`frontend/src/lib/api/identity.ts`

- `postIdentity(input)`
- `getResumeContext(userId, currentUserId)`

`frontend/src/lib/api/users.ts`

- `getUserProfile(userId, currentUserId)`
- `setUserPin(userId, currentUserId, newPin)`
- `changeUserPin(userId, currentUserId, currentPin, newPin)`
- `clearUserPin(userId, currentUserId, currentPin)`

### React 状态管理约束

结合 `react-best-practices`，前端实现时遵守：

- 启动恢复只做一条异步主链，不在多个页面重复发起恢复请求。
- `currentUser` 的 localStorage 访问集中在一个 adapter module，避免组件层散读散写。
- 路由跳转和身份副作用分离：事件里完成写本地上下文，再切换 hash。
- 非紧急 UI 切换（例如身份成功后装载路径页）可用 `startTransition` 包裹，避免表单按钮卡顿。
- 不在 `StartPage` / `UserProfilePage` 内定义内联子组件，保持状态与视图层分离。

## 文件落点建议

### 后端

- `backend/app/api/routes/identity.py`
- `backend/app/api/routes/users.py`
- `backend/app/services/identity.py`
- `backend/app/services/user_pin.py`
- `backend/app/services/user_profile.py`
- `backend/app/api/error_codes.py`
- `backend/tests/test_identity_api.py`
- `backend/tests/test_user_pin_api.py`

### 前端

- `frontend/src/lib/currentUser.ts`
- `frontend/src/lib/api/identity.ts`
- `frontend/src/lib/api/users.ts`
- `frontend/src/pages/StartPage.tsx`
- `frontend/src/pages/UserProfilePage.tsx`
- `frontend/src/app/App.tsx`
- `frontend/src/app/App.test.tsx`

## 验证清单

### 后端

- `POST /identity` 五条恢复分支全部有测试。
- `GET /users/{id}/resume-context` 成功、404、403 全覆盖。
- `GET /users/{id}` 与三条 `/pin` 动作全部覆盖 `X-Current-User-Id` 检查。
- 同一 **用户** 二次创建活跃 **学习会话** 返回稳定冲突错误。
- 新增错误码全部进入统一错误响应信封。
- 若调整 `users.name` 唯一约束或 `pin_digest` 可空性，需补 Alembic 迁移并验证迁移 SQL。

### 前端

- 无本地身份上下文时渲染起始页。
- 有本地身份上下文时先走启动恢复加载态，不闪起始页。
- `POST /identity` 成功后立即落 `#/path`。
- `409 PIN_REQUIRED / PIN_MISMATCH / PIN_NOT_EXPECTED` 都做表单内联反馈。
- Profile 页 PIN 设置、修改、清除成功后不重定向，只刷新投影。
- `USER_NOT_FOUND` / `USER_IDENTITY_MISMATCH` 都触发清本地、清内存、回起始页。

## 分阶段建议

### Phase 1：后端 identity seam

1. 新增错误码与 schema
2. 实现 `POST /identity`
3. 实现 `GET /users/{id}` 与 `GET /users/{id}/resume-context`
4. 实现三条 `/users/{id}/pin` 动作
5. 收口当前用户一致性检查 dependency

### Phase 2：前端启动恢复与起始页

1. 增加 `currentUser` 本地 adapter
2. 改造 `App.tsx` 启动恢复链
3. 改造 `StartPage` 为单表单 identity 入口
4. 去掉固定 `demo-student-408`

### Phase 3：路径页与用户页接线

1. 路径页在 `hasSession = false` 时显式创建第一条 **学习会话**
2. 用户页读取账号层投影
3. 用户页接入 PIN 管理与退出当前用户

## 与现有计划的关系

本计划补全并替代以下文档中关于“起始页身份入口”和“用户页占位”的旧约束：

- [docs/plan/path-page-node-workspace-impl-plan.md](./path-page-node-workspace-impl-plan.md)
- [docs/design/learning-session-api-v0.1.md](../design/learning-session-api-v0.1.md)

这两份文档仍然有效，但它们默认“起始页创建学习会话”的部分已经不再是目标实现。后续真正编码前，应把身份入口从学习会话入口彻底拆开。
