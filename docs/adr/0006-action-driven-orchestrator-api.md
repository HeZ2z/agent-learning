# Use action-driven APIs for the main learning flow

v0.1 exposes the main learning flow through action-driven APIs rather than free CRUD over profiles, paths, packs, or session state. This keeps the Orchestrator as the single owner of legal state transitions, prevents the frontend from re-implementing workflow logic, and makes the guided learning flow easier to test and explain.
