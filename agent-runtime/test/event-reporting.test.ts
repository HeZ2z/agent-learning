import {
  createServer,
  type IncomingHttpHeaders,
  type IncomingMessage,
  type Server,
  type ServerResponse,
} from "node:http";
import { afterEach, describe, expect, it, vi } from "vitest";
import {
  createBackendEventReporter,
  type BackendEventReporter,
} from "../src/events/reporter.js";
import { createLogger } from "../src/logger.js";
import type { RunEvent } from "../src/runs/events.js";
import type { RunSpec } from "../src/runs/spec.js";
import {
  buildRunSpec,
  createTestAgent,
  delay,
  postRun,
  startTestServer,
  waitForRunStatus,
  type TestServer,
} from "./helpers.js";

interface MockIngestRequest {
  method: string;
  path: string;
  headers: IncomingHttpHeaders;
  body: unknown;
  responseStatus: number;
}

interface MockIngestServerOptions {
  /** Returns the HTTP status for the request at `requestIndex` (0-based). */
  respond?: (requestIndex: number) => number;
}

interface MockIngestServer {
  baseUrl: string;
  requests: MockIngestRequest[];
  waitForRequests: (count: number, timeoutMs?: number) => Promise<void>;
  close: () => Promise<void>;
}

interface IngestBody {
  events: RunEvent[];
}

/**
 * Minimal `node:http` sink for the backend ingest endpoint. Tests never reach a
 * real backend; every request is recorded before the mock responds.
 */
async function startMockIngestServer(
  options: MockIngestServerOptions = {},
): Promise<MockIngestServer> {
  const requests: MockIngestRequest[] = [];

  const server: Server = createServer((request, response) => {
    void handle(request, response).catch(() => {
      if (!response.headersSent && !response.destroyed) {
        response.writeHead(500, { "Content-Type": "application/json" });
      }
      if (!response.writableEnded && !response.destroyed) {
        response.end(JSON.stringify({ detail: "mock ingest failed" }));
      }
    });
  });

  async function handle(request: IncomingMessage, response: ServerResponse): Promise<void> {
    const chunks: Buffer[] = [];
    for await (const chunk of request) {
      chunks.push(typeof chunk === "string" ? Buffer.from(chunk) : chunk);
    }
    const rawBody = Buffer.concat(chunks).toString("utf8");
    const record: MockIngestRequest = {
      method: request.method ?? "",
      path: new URL(request.url ?? "/", "http://localhost").pathname,
      headers: request.headers,
      body: rawBody === "" ? undefined : (JSON.parse(rawBody) as unknown),
      responseStatus: 0,
    };
    record.responseStatus = options.respond?.(requests.length) ?? 200;
    requests.push(record);
    respondJson(
      response,
      record.responseStatus,
      record.responseStatus >= 200 && record.responseStatus < 300
        ? { accepted: 1, skipped: 0 }
        : { detail: "mock ingest failure" },
    );
  }

  await new Promise<void>((resolve, reject) => {
    const onError = (error: Error): void => {
      server.off("listening", onListening);
      reject(error);
    };
    const onListening = (): void => {
      server.off("error", onError);
      resolve();
    };
    server.once("error", onError);
    server.once("listening", onListening);
    server.listen(0, "127.0.0.1");
  });

  const address = server.address();
  if (address === null || typeof address === "string") {
    throw new Error("mock ingest server did not bind to a TCP port");
  }

  return {
    baseUrl: `http://127.0.0.1:${address.port}`,
    requests,
    waitForRequests: async (count, timeoutMs = 5_000): Promise<void> => {
      const deadline = Date.now() + timeoutMs;
      while (Date.now() < deadline) {
        if (requests.length >= count) {
          return;
        }
        await delay(5);
      }
      throw new Error(
        `mock ingest server received ${requests.length} request(s); expected ${count}`,
      );
    },
    close: (): Promise<void> =>
      new Promise((resolve, reject) => {
        if (!server.listening) {
          resolve();
          return;
        }
        server.close((error) => {
          if (error) {
            reject(error);
            return;
          }
          resolve();
        });
        server.closeAllConnections();
      }),
  };
}

function respondJson(response: ServerResponse, status: number, body: unknown): void {
  if (response.writableEnded || response.destroyed) {
    return;
  }
  const payload = JSON.stringify(body);
  response.writeHead(status, {
    "Content-Type": "application/json; charset=utf-8",
    "Content-Length": Buffer.byteLength(payload),
  });
  response.end(payload);
}

function ingestEvents(requests: readonly MockIngestRequest[]): RunEvent[] {
  const events: RunEvent[] = [];
  for (const request of requests) {
    const body = request.body as IngestBody;
    expect(body.events).toHaveLength(1);
    events.push(...body.events);
  }
  return events;
}

function buildEvent(
  seq: number,
  eventType: "run_started" | "run_completed",
  status: "running" | "completed",
): RunEvent {
  return {
    eventType,
    runId: "reporter-unit",
    seq,
    visibility: "student",
    status,
    message: eventType,
    payload: {},
    createdAt: "2026-10-19T13:00:00.000Z",
  };
}

function withToolBridge(spec: RunSpec, mock: MockIngestServer, runToken: string): RunSpec {
  return {
    ...spec,
    toolBridge: { baseUrl: mock.baseUrl, runToken },
  };
}

describe("backend canonical event reporting", () => {
  let server: TestServer | undefined;
  let mock: MockIngestServer | undefined;

  afterEach(async () => {
    await server?.close();
    await mock?.close();
    server = undefined;
    mock = undefined;
  });

  it("delivers run_started and run_completed in seq order with run-scoped headers", async () => {
    const runToken = "secret-run-token-normal";
    const logLines: string[] = [];
    mock = await startMockIngestServer();
    server = await startTestServer({
      logger: createLogger("debug", (line) => logLines.push(line)),
    });

    const spec = withToolBridge(
      buildRunSpec({
        runId: "report-normal",
        input: { prompt: "report normal path" },
      }),
      mock,
      runToken,
    );
    expect((await postRun(server, spec)).status).toBe(202);

    await waitForRunStatus(server, spec.runId, ["completed"]);
    await mock.waitForRequests(2);

    expect(mock.requests).toHaveLength(2);
    for (const request of mock.requests) {
      expect(request.method).toBe("POST");
      expect(request.path).toBe(
        `/internal/agent-runs/${encodeURIComponent(spec.runId)}/events`,
      );
      expect(request.headers["x-agent-run-id"]).toBe(spec.runId);
      expect(request.headers["x-agent-run-token"]).toBe(runToken);
      expect(request.headers["content-type"]).toBe("application/json");
      expect(Object.keys(request.body as Record<string, unknown>)).toEqual(["events"]);
    }

    const events = ingestEvents(mock.requests);
    expect(events.map((event) => event.eventType)).toEqual([
      "run_started",
      "run_completed",
    ]);
    expect(events.map((event) => event.seq)).toEqual([1, 2]);
    expect(events.map((event) => event.status)).toEqual(["running", "completed"]);
    expect(events.every((event) => event.runId === spec.runId)).toBe(true);
    expect(events[1]?.payload).toMatchObject({ stopReason: "stop" });

    const logs = logLines.join("\n");
    expect(logs).not.toContain(runToken);
    expect(logs).not.toContain("X-Agent-Run-Token");
    expect(logs).not.toContain("Authorization");
  });

  it("retries failed deliveries and still delivers every event in order", async () => {
    mock = await startMockIngestServer({
      respond: (requestIndex) => (requestIndex < 2 ? 500 : 200),
    });
    server = await startTestServer();
    const spec = withToolBridge(
      buildRunSpec({ runId: "report-retry", input: { prompt: "report retry path" } }),
      mock,
      "secret-run-token-retry",
    );

    await postRun(server, spec);
    await waitForRunStatus(server, spec.runId, ["completed"]);
    await mock.waitForRequests(4);

    expect(mock.requests).toHaveLength(4);
    expect(mock.requests.slice(0, 2).map((request) => request.responseStatus)).toEqual([
      500,
      500,
    ]);
    const delivered = ingestEvents(
      mock.requests.filter((request) => request.responseStatus === 200),
    );
    expect(delivered.map((event) => event.eventType)).toEqual([
      "run_started",
      "run_completed",
    ]);
    expect(delivered.map((event) => event.seq)).toEqual([1, 2]);
  });

  it("keeps the run terminal and never throws when ingest always fails", async () => {
    const runToken = "secret-run-token-failing";
    const logLines: string[] = [];
    const logger = createLogger("debug", (line) => logLines.push(line));
    let createdReporter: BackendEventReporter | undefined;

    mock = await startMockIngestServer({ respond: () => 500 });
    server = await startTestServer({
      logger,
      runManager: {
        eventReporterFactory: (runSpec) => {
          const bridge = runSpec.toolBridge;
          if (!bridge) {
            return undefined;
          }
          createdReporter = createBackendEventReporter({
            baseUrl: bridge.baseUrl,
            runId: runSpec.runId,
            runToken: bridge.runToken,
            logger,
            retryDelaysMs: [1, 1, 1],
          });
          return createdReporter;
        },
      },
    });
    const spec = withToolBridge(
      buildRunSpec({
        runId: "report-always-fails",
        input: { prompt: "always-failing-ingest-output" },
      }),
      mock,
      runToken,
    );

    await postRun(server, spec);
    await waitForRunStatus(server, spec.runId, ["completed"]);
    // Two events, four attempts each (initial + three retries).
    await mock.waitForRequests(8);

    expect(mock.requests).toHaveLength(8);
    expect(mock.requests.every((request) => request.responseStatus === 500)).toBe(true);

    const reporter = createdReporter;
    expect(reporter).toBeDefined();
    if (!reporter) {
      throw new Error("event reporter was not created");
    }
    await expect(reporter.flush()).resolves.toBeUndefined();

    const logs = logLines.join("\n");
    expect(logs).toContain("backend run event delivery failed");
    expect(logs).not.toContain(runToken);
    expect(logs).not.toContain("always-failing-ingest-output");
  });

  it("does not report runs without a tool bridge", async () => {
    mock = await startMockIngestServer();
    server = await startTestServer();
    const spec = buildRunSpec({
      runId: "report-disabled",
      input: { prompt: "no tool bridge" },
    });

    await postRun(server, spec);
    await waitForRunStatus(server, spec.runId, ["completed"]);
    await delay(50);

    expect(mock.requests).toHaveLength(0);
  });

  it("delivers the terminal run_failed event", async () => {
    mock = await startMockIngestServer();
    server = await startTestServer({
      createAgent: (spec) => {
        const agent = createTestAgent(spec);
        vi.spyOn(agent, "prompt").mockRejectedValue(
          new Error("injected reporting failure"),
        );
        return agent;
      },
    });
    const spec = withToolBridge(
      buildRunSpec({ runId: "report-failed", input: { prompt: "failing run" } }),
      mock,
      "secret-run-token-failed",
    );

    await postRun(server, spec);
    await waitForRunStatus(server, spec.runId, ["failed"]);
    await mock.waitForRequests(2);

    const events = ingestEvents(mock.requests);
    expect(events.map((event) => event.eventType)).toEqual(["run_started", "run_failed"]);
    expect(events.map((event) => event.seq)).toEqual([1, 2]);
    expect(events[1]?.payload).toMatchObject({ code: "execution_error" });
  });

  it("flush waits for queued events and accepts reports after flush", async () => {
    mock = await startMockIngestServer();
    const reporter = createBackendEventReporter({
      baseUrl: mock.baseUrl,
      runId: "reporter-unit",
      runToken: "secret-run-token-unit",
      retryDelaysMs: [1],
    });

    reporter.report(buildEvent(1, "run_started", "running"));
    await reporter.flush();
    expect(mock.requests).toHaveLength(1);

    reporter.report(buildEvent(2, "run_completed", "completed"));
    await reporter.flush();
    expect(mock.requests).toHaveLength(2);

    expect(ingestEvents(mock.requests).map((event) => event.seq)).toEqual([1, 2]);
  });
});
