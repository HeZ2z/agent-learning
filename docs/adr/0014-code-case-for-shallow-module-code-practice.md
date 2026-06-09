# Use code_case for shallow-module code practice

1.0 adds `code_case` as the resource type for shallow-module code practice instead of reusing `code_lab` with judging disabled. `code_lab` remains the judged code resource contract: code submission, static pre-screening, Piston judging, verdicts, error-mode tags, and profile evidence.

**Considered Options**

- Reuse `code_lab` for shallow modules and branch behavior by module or `judgingEnabled`.
- Add `code_case` for structured pseudocode, self-check, and completion-only practice.

**Decision**

Use `code_case` for linear list, stack/queue, string, and sorting code cases. The frontend renders by resource type: `code_lab` shows judged submission, while `code_case` shows structured reading, self-check, and completion actions without producing verdicts or error-mode evidence.

**Consequences**

The API contract directly expresses whether a resource has a judging chain. Shallow modules can demonstrate code-oriented learning without weakening the `code_lab` gate used by the tree/binary-tree deep vertical slice.
