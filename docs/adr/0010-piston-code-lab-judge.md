# Use Piston behind FastAPI for code_lab judging

v0.1 uses Piston as the sandboxed code execution engine for code_lab submissions, running behind Docker security controls. FastAPI remains the public backend API surface for submissions, polling, result persistence, and error-mode attribution.

We do not introduce Flask for polling because the project backend is already FastAPI. Keeping the polling and orchestration layer in FastAPI avoids a second Python web stack while still isolating untrusted code execution inside Piston.

For the first fixed v0.1 code lab, FastAPI may call Piston synchronously inside the submission request while preserving the public `202 Accepted` plus polling contract. This avoids adding a worker or queue before the first happy path needs one, but it does not relax the isolation boundary: FastAPI must not execute untrusted student code in-process.

Piston calls must use a bounded HTTP timeout. If Piston times out or is unavailable, the backend marks the async task as `failed` and records judge infrastructure failure details instead of blocking the request indefinitely or exhausting FastAPI workers.

Piston is an internal judge engine, not a public API surface. Local development may bind its port to the loopback interface for debugging, but demo and production environments must keep Piston reachable only from the backend service over an internal network.

Piston images are pinned by digest in local Compose instead of using a floating `latest` tag. This keeps judge behavior reproducible enough for the v0.1 code-lab gate while still allowing explicit image upgrades later.

The v0.1 judge enables only the Python runtime required by controlled code labs. Runtime installation is a deployment prerequisite: the backend selects a configured, already-installed Piston runtime version and must not install runtimes during a submission request. Future code labs may choose from installed runtimes, but they still remain controlled judge tasks rather than a general code runner.

Runtime installation and verification belong to operations tooling or documented deployment commands, not FastAPI startup and not the request path. Health endpoints may report that the configured Piston runtime is missing, but they must not install it; missing runtime should fail fast during deployment verification and surface as judge infrastructure failure if missed.

The repository provides a read-only deployment gate script for this check: it queries Piston `/api/v2/runtimes`, verifies the configured runtime, and exits non-zero on missing runtime or unreachable Piston. It deliberately does not install runtimes; runtime installation remains a manual operations step until the real container behavior is verified.

Health checks are split by responsibility. The root backend health endpoint stays focused on whether the FastAPI public API can serve normal requests and does not call Piston. A separate judge health endpoint reports Piston reachability, configured runtime availability, and read-only diagnostics for deployment acceptance, code-lab gating, and operations alerting.

The judge health endpoint returns HTTP 200 only when code-lab judging is ready. `degraded` and `unavailable` both return HTTP 503 so deployment scripts and feature gates can fail fast without parsing the JSON body; the body still carries detailed diagnostics for operators.

The judge health endpoint does not use application-layer authentication. Access control is expected at the network or orchestration layer so shell gates, CI jobs, and internal probes do not need to manage credentials.

`piston_version` is optional diagnostic data rather than a gate. If the Piston API does not expose a version field, the judge health response may set it to null without downgrading readiness by itself.

The code-lab submission path does not preflight `/health/judge`. This avoids TOCTOU gaps and keeps infrastructure failures unified in the task result as `failed` with `judge_error`, rather than splitting the API into a separate reject path and a submit path.

The submission path also does not auto-retry Piston calls. A transient Piston failure should surface immediately as an infrastructure failure so the task timeline stays predictable and the operational signal remains visible. If the student retries, that is a new submission and a new task.

FastAPI performs lightweight static pre-screening before calling Piston, but that check is not a security boundary. The security boundary for untrusted code remains Piston's container isolation, disabled networking, resource limits, execution timeout, and output cap.

Responsibility is split deliberately: FastAPI owns HTTP timeout, response output cap, and result-payload validation, while the Piston/container deployment owns process execution timeout, CPU and memory limits, network disabling, and filesystem isolation. Concrete resource numbers belong in deployment or infrastructure configuration, not the domain glossary.
