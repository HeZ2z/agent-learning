# Use Python backend with SQLAlchemy and Alembic

v0.1 uses a Python backend because the core product risk is in orchestration, structured LLM integration, retrieval, and fast iteration rather than heavy enterprise middleware. Within that stack, SQLAlchemy is used to model runtime learning data with enough control for versioned learning packs, ownership boundaries, and explicit relationships, while Alembic is used to manage PostgreSQL schema changes reproducibly across local Docker development and cloud deployment.
