# Use structured knowledge as the anchor and RAG as generation context

v0.1 uses a structured knowledge base as the source of truth for module scope, prerequisite relationships, learning path decisions, and primary source references. RAG is allowed only as supplemental context for resource generation from approved materials, because a pure RAG design would make the demo harder to test and explain, while a pure rule-based design would limit the richness of generated learning resources.
