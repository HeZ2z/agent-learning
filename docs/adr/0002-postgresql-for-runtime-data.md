# Use PostgreSQL for runtime learning data

v0.1 stores runtime learning data in PostgreSQL, including learning sessions, student profiles, learning paths, learning packs, resource items, diagnostic reports, and feedback. This is heavier than SQLite for an early demo, but it preserves a realistic persistence model for versioned resources, traceable feedback, and future multi-user operation while keeping the structured knowledge base and diagnostic question bank as repository-managed files for now.

Development uses Docker Compose for a local PostgreSQL instance. Deployment and demo environments connect to a cloud PostgreSQL database through environment variables so local development does not depend on cloud credentials.
