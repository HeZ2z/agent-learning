# Collect resource feedback inline with an independent endpoint

1.0 collects resource feedback through a lightweight inline action row at the bottom of each resource card, similar to NotebookLM feedback on generated answers. Resource feedback records usefulness, perceived difficulty, quality issues, and an optional short note for a single resource item.

**Considered Options**

- Keep resource feedback bundled into node feedback.
- Add an independent resource feedback endpoint and inline card UI.

**Decision**

Use `POST /api/v1/learning-sessions/{session_id}/resources/{resource_item_id}/feedback` to record or overwrite feedback for one resource item. The UI must be optional, inline, and non-blocking: resource completion and node feedback cannot depend on submitting resource feedback.

**Consequences**

Resource feedback remains a weak signal about resource quality, difficulty, and fit. It does not directly update the student profile or trigger replanning, while node feedback remains the strong learning-result signal for profile updates.
