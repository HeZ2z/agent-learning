# Use FastAPI OpenAPI as the API contract source

v0.1 treats the FastAPI/Pydantic OpenAPI schema as the source of truth for frontend-backend API contracts. The frontend consumes or generates TypeScript types from that schema so resource types, learning states, feedback payloads, and structured resource content do not drift between the React application and the Python backend.
