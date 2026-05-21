# Preserve a minimal frontend skeleton without mocked learning flow

v0.1 needs a real React + Vite + TypeScript frontend shell, but it should not fabricate learning data or business fixtures before the backend contracts are ready. The frontend therefore keeps only manual hash routing with plain anchors, a real health client against `/api/v1` with `VITE_API_BASE_URL` override support, and empty states for the learning and path pages.

This keeps the learning loop honest: the start page can verify backend reachability, while the learning page and path page clearly signal that 动作驱动 API and 学习路径 API are not open yet. It also avoids inventing local enums or browser-side state machines that would drift from the FastAPI/OpenAPI contract.

Constraint: frontend must stay aligned with the action-driven API boundary
Constraint: no routing library in the minimal scaffold
Constraint: no backend edits in this change
Rejected: mock learning fixtures in the browser | would hide missing API work and drift from the contract
Rejected: react-router-dom for the scaffold | package is intentionally absent and the three hash routes do not need a dependency
Rejected: defer frontend toolchain until backend implementation | the project explicitly wants the frontend scaffold in place first
Confidence: high
Scope-risk: narrow
Directive: future learning UI should consume backend-derived contracts, not local demo enums
Tested: frontend scaffold tests cover health base URL resolution, health request composition, health failure handling, current-page navigation markers, unknown hash fallback, and hash-route page rendering
Not-tested: real backend integration against a running FastAPI instance
