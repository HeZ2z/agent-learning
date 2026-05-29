# v0.1 Learning Workspace API

## Goal

Provide a resource-oriented API for the learning page workbench:

- left panel: knowledge cards
- center panel: guided conversation
- right panel: current resources and resource-generation summary

The API keeps the existing `learning-sessions` resource as the canonical session projection and adds a page-oriented workspace subresource for the notebook-like experience.

## Design Principles

- Use nouns for resources.
- Keep write actions as `POST` to subresources that represent events or state transitions.
- Keep `GET` responses as read-only projections.
- Do not let the frontend infer workflow gates that the backend can derive.
- Preserve the current `learning-sessions` API as the source of truth for session state.

## Resource Model

### Canonical session

`GET /api/v1/learning-sessions/{sessionId}` remains the canonical session projection.

It continues to expose:

- `sessionId`
- `studentId`
- `state`
- `currentProfileId`
- `currentLearningPathId`
- `currentLearningPack`
- `nextAction`
- `profilingProvider`

This endpoint should stay compact. It is not the place for chat transcripts.

### Workspace projection

`GET /api/v1/learning-sessions/{sessionId}/workspace` is the page-specific read model for the learning page.

It should expose:

- current node summary
- knowledge cards for the left panel
- conversation thread for the center panel
- current resource shelf for the right panel
- derived action flags such as `canCompleteLearning` and `canSubmitNodeFeedback`
- `availablePractices`
- `nextAction`

## Endpoints

### 1. Read session

```text
GET /api/v1/learning-sessions/{sessionId}
```

Purpose:

- fetch the canonical session state
- keep the start page and path page on the same contract

### 2. Read workspace

```text
GET /api/v1/learning-sessions/{sessionId}/workspace
```

Response shape:

```json
{
  "session": {
    "sessionId": "uuid",
    "studentId": "string",
    "state": "AWAITING_FEEDBACK",
    "currentProfileId": "uuid",
    "currentLearningPathId": "uuid",
    "currentLearningPack": {
      "learningPackId": "uuid",
      "learningPathNodeId": "uuid",
      "status": "ready",
      "generationSource": "static",
      "fallbackReason": null,
      "resources": []
    },
    "nextAction": "submit_code_lab",
    "profilingProvider": "llm"
  },
  "knowledgePanel": {
    "currentNodeId": "uuid",
    "cards": []
  },
  "conversationPanel": {
    "threadId": "uuid",
    "messages": []
  },
  "resourcePanel": {
    "generationSource": "static",
    "fallbackReason": null,
    "resources": []
  },
  "actionState": {
    "availablePractices": ["quiz", "code_lab"],
    "canCompleteLearning": true,
    "canSubmitNodeFeedback": false,
    "nextAction": "submit_code_lab"
  }
}
```

Notes:

- `knowledgePanel.cards` can be derived from the current learning pack and current node.
- `resourcePanel.resources` is the current learning pack resource list.
- The right panel is read-only in v0.1; no on-demand resource-generation mutation is added yet.

### 3. Send conversation message

```text
POST /api/v1/learning-sessions/{sessionId}/conversation-messages
```

Request:

```json
{
  "message": "请解释一下二叉树前序遍历的递归思路"
}
```

Response:

```json
{
  "conversationTurnId": "uuid",
  "userMessage": {
    "messageId": "uuid",
    "role": "user",
    "message": "请解释一下二叉树前序遍历的递归思路"
  },
  "assistantMessage": {
    "messageId": "uuid",
    "role": "assistant",
    "message": "..."
  },
  "workspace": {}
}
```

Design notes:

- Return both the user message and the assistant reply in the same response so the frontend can render a full turn without a follow-up fetch.
- The `workspace` field may contain the refreshed page projection, including updated `conversationPanel` and `actionState`.
- This is a message-creation endpoint, not a free-chat session endpoint.
- Keep it synchronous in v0.1.
- Avoid a second polling loop for a single conversational turn.

### 4. Confirm learning completion

```text
POST /api/v1/learning-sessions/{sessionId}/learning-completions
```

Request:

```json
{
  "learningPathNodeId": "uuid"
}
```

Response:

```json
{
  "status": "completed",
  "workspace": {}
}
```

Rules:

- The action is explicit and student-triggered.
- It does not rely on model judgment.
- It does not introduce a new persisted session state for `practicing`.
- The backend may derive a read-only workspace phase from this event.
- Return the refreshed workspace projection so the frontend can re-render the next action immediately.

### 5. Existing write endpoints

These remain as-is:

- `POST /api/v1/learning-sessions/{sessionId}/profiling-submissions`
- `POST /api/v1/learning-sessions/{sessionId}/code-lab-submissions`
- `POST /api/v1/learning-sessions/{sessionId}/node-feedback`
- `POST /api/v1/learning-sessions/{sessionId}/resources/{resourceItemId}/complete`

## Gate and Error Rules

- `422 Unprocessable Entity` for invalid request shape.
- `404 Not Found` when the session or child resource does not exist.
- `409 Conflict` when the request targets the wrong session node or violates ownership rules.
- `422 PracticeRequired` when node feedback is submitted without an eligible `code_lab` result.

For node feedback:

- a `code_lab` verdict with `passed=true` or `passed=false` counts
- `validation_failed` does not count
- infrastructure failure does not count
- `practice_quiz` does not count toward the gate

## HATEOAS

`GET /workspace` may include an `actions` object with explicit links for:

- `completeLearning`
- `submitCodeLab`
- `submitNodeFeedback`
- `sendConversationMessage`

The frontend should prefer these derived affordances over reproducing gate logic.

## Non-goals

- No streaming chat in v0.1.
- No separate public resource-generation API for the right panel yet.
- No new persisted `practicing` state enum unless the product later requires it.
- No GraphQL.
