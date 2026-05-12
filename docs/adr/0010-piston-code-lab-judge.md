# Use Piston behind FastAPI for code_lab judging

v0.1 uses Piston as the sandboxed code execution engine for code_lab submissions, running behind Docker security controls. FastAPI remains the public backend API surface for submissions, polling, result persistence, and error-mode attribution.

We do not introduce Flask for polling because the project backend is already FastAPI. Keeping the polling and orchestration layer in FastAPI avoids a second Python web stack while still isolating untrusted code execution inside Piston.
