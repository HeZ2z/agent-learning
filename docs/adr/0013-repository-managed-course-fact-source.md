# Keep course fact source in repository-managed structured files

1.0 keeps the course fact source in versioned repository files: knowledge nodes, prerequisites, diagnosis questions, path rules, resource templates, and certified material definitions. Runtime learning data stays in PostgreSQL, but course facts are loaded by the backend at startup and used read-only during requests.

**Considered Options**

- Repository-managed YAML/JSON with schema tests.
- PostgreSQL tables or a knowledge-base management backend.

**Decision**

Use repository-managed structured files with integrity tests for required fields, valid knowledge-node references, diagnosis question links, source refs, and path-rule targets.

**Consequences**

Course changes are reviewed and reverted through git, not edited at runtime. The 1.0 team avoids building a CMS/admin surface and keeps path planning plus diagnosis auditable for demo review.
