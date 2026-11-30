import { Agent, type AgentTool } from "@earendil-works/pi-agent-core";
import {
  createModels,
  fauxAssistantMessage,
  fauxProvider,
  fauxToolCall,
  type FauxResponseStep,
  type JsonObject,
} from "@earendil-works/pi-ai";
import type { BackendEventReporter } from "../src/events/reporter.js";
import { createRuntimeServer, type RuntimeServer } from "../src/http/server.js";
import { createLogger, type Logger } from "../src/logger.js";
import { createDefaultActionRegistry, type ActionRegistry } from "../src/actions/index.js";
import { createRuntimeProvider, type RuntimeModelProvider } from "../src/providers/models.js";
import { RunManager, type RunContext, type RunManagerTimers } from "../src/runs/manager.js";
import type { RunSpec } from "../src/runs/spec.js";
import { createToolBridgeClient } from "../src/tools/bridge-client.js";

export const TEST_TOKEN = "test-token";
export const TEST_VERSION = "test-version";

let runCounter = 0;

export interface TestToolCall {
  tool: AgentTool;
  args: JsonObject;
}

export interface TestAgentOptions {
  delayMs?: number;
  fail?: boolean;
  output?: (spec: RunSpec) => string;
  toolCall?: TestToolCall;
}

/** Test agent backed by pi's in-memory faux provider. No network or keys. */
export function createTestAgent(spec: RunSpec, options: TestAgentOptions = {}): Agent {
  const faux = fauxProvider({
    provider: "faux",
    api: "faux",
    models: [{ id: "faux-test" }],
  });
  const models = createModels();
  models.setProvider(faux.provider);

  const output = options.output?.(spec) ?? `[test] ${spec.input.prompt}`;
  const delayMs = options.delayMs ?? 0;
  const finalResponse = async () => {
    if (delayMs > 0) {
      await delay(delayMs);
    }
    if (options.fail === true) {
      throw new Error("faux provider failure");
    }
    return fauxAssistantMessage(output);
  };

  const responses: FauxResponseStep[] = [];
  if (options.toolCall) {
    responses.push(
      fauxAssistantMessage(
        fauxToolCall(options.toolCall.tool.name, options.toolCall.args),
        { stopReason: "toolUse" },
      ),
    );
  }
  responses.push(finalResponse);
  faux.setResponses(responses);

  return new Agent({
    initialState: {
      systemPrompt: "test system prompt",
      model: faux.getModel(),
      tools: options.toolCall ? [options.toolCall.tool] : [],
    },
    streamFn: models.streamSimple.bind(models),
  });
}

export interface TestRunManagerOptions {
  now?: () => Date;
  maxConcurrentRuns?: number;
  runRetentionMs?: number;
  runRetentionMax?: number;
  eventPayloadLimitBytes?: number;
  sweepIntervalMs?: number;
  timers?: RunManagerTimers;
  eventReporterFactory?: (spec: RunSpec) => BackendEventReporter | undefined;
  eventReporterFlushTimeoutMs?: number;
}

export interface TestServerOptions {
  createAgent?: (spec: RunSpec, context: RunContext) => Agent;
  delayMs?: number;
  heartbeatIntervalMs?: number;
  bodyLimitBytes?: number;
  /** Overrides the action registry; the default includes both shipped actions. */
  actions?: ActionRegistry;
  /** Overrides the process provider; defaults to an unscripted faux provider. */
  provider?: RuntimeModelProvider;
  /** Overrides RunManager lifecycle limits, clocks, and timers. */
  runManager?: TestRunManagerOptions;
  /** Captures runtime logs, for example to assert secrets never leak. */
  logger?: Logger;
}

export interface TestServer {
  baseUrl: string;
  runs: RunManager;
  runtime: RuntimeServer;
  logger: Logger;
  provider: RuntimeModelProvider;
  close: () => Promise<void>;
}

export async function startTestServer(options: TestServerOptions = {}): Promise<TestServer> {
  const logger = options.logger ?? createLogger("error", () => {});
  const configuredDelayMs = options.delayMs;
  const defaultCreateAgent =
    configuredDelayMs === undefined
      ? (spec: RunSpec) => createTestAgent(spec)
      : (spec: RunSpec) => createTestAgent(spec, { delayMs: configuredDelayMs });
  const provider =
    options.provider ?? createRuntimeProvider({ RUNTIME_PROVIDER: "faux" });

  // Keep the bootstrap suite's agent injection while exercising the same
  // action contract the production registry uses.
  const actions: ActionRegistry = {
    ...createDefaultActionRegistry(),
    "bootstrap.echo": (spec, _context) => {
      const agent = (options.createAgent ?? defaultCreateAgent)(spec, _context);
      return {
        agent,
        execute: (runAgent: Agent) => runAgent.prompt(spec.input.prompt),
      };
    },
    ...options.actions,
  };
  const runs = new RunManager({
    actions,
    dependencies: { provider, createToolBridgeClient },
    logger,
    ...(options.runManager ?? {}),
  });

  const runtime = createRuntimeServer({
    token: TEST_TOKEN,
    version: TEST_VERSION,
    runs,
    provider,
    logger,
    ...(options.heartbeatIntervalMs === undefined
      ? {}
      : { heartbeatIntervalMs: options.heartbeatIntervalMs }),
    ...(options.bodyLimitBytes === undefined ? {} : { bodyLimitBytes: options.bodyLimitBytes }),
  });

  await new Promise<void>((resolve, reject) => {
    const onError = (error: Error): void => {
      runtime.server.off("listening", onListening);
      reject(error);
    };
    const onListening = (): void => {
      runtime.server.off("error", onError);
      resolve();
    };
    runtime.server.once("error", onError);
    runtime.server.once("listening", onListening);
    runtime.server.listen(0, "127.0.0.1");
  });

  const address = runtime.server.address();
  if (address === null || typeof address === "string") {
    throw new Error("test server did not bind to a TCP port");
  }

  return {
    baseUrl: `http://127.0.0.1:${address.port}`,
    runs,
    runtime,
    logger,
    provider,
    close: async () => {
      runs.dispose();
      await runtime.close();
    },
  };
}

export function authHeaders(token: string = TEST_TOKEN): Record<string, string> {
  return {
    Authorization: `Bearer ${token}`,
    "Content-Type": "application/json",
  };
}

export function buildRunSpec(overrides: Partial<RunSpec> = {}): RunSpec {
  return {
    runId: `run-${++runCounter}`,
    taskId: "task-1",
    actionType: "bootstrap.echo",
    capabilitySet: "learning_page_resource_artifact",
    allowedTools: ["vector_retrieval_tool"],
    input: { prompt: "hello runtime" },
    context: {},
    ...overrides,
  };
}

export async function postRun(
  server: TestServer,
  spec: RunSpec,
  token: string = TEST_TOKEN,
): Promise<Response> {
  return postRunBody(server, spec, token);
}

/** Post a raw request body, for specs that intentionally omit optional fields. */
export async function postRunBody(
  server: TestServer,
  body: unknown,
  token: string = TEST_TOKEN,
): Promise<Response> {
  return fetch(`${server.baseUrl}/v1/runs`, {
    method: "POST",
    headers: authHeaders(token),
    body: JSON.stringify(body),
  });
}

export async function getRunEvents(
  server: TestServer,
  runId: string,
  options: { lastEventId?: string; token?: string } = {},
): Promise<Response> {
  const headers: Record<string, string> = { Authorization: `Bearer ${options.token ?? TEST_TOKEN}` };
  if (options.lastEventId !== undefined) {
    headers["Last-Event-ID"] = options.lastEventId;
  }
  return fetch(`${server.baseUrl}/v1/runs/${encodeURIComponent(runId)}/events`, {
    headers,
    signal: AbortSignal.timeout(5_000),
  });
}

export async function cancelRun(
  server: TestServer,
  runId: string,
  token: string = TEST_TOKEN,
): Promise<Response> {
  return fetch(`${server.baseUrl}/v1/runs/${encodeURIComponent(runId)}/cancel`, {
    method: "POST",
    headers: authHeaders(token),
  });
}

export interface ParsedSseEvent {
  /** SSE `event:` field: a canonical eventType or `heartbeat`. */
  frame: string;
  /** SSE `id:` field, equal to the run-scoped seq. Absent for heartbeats. */
  frameId?: number;
  /** Parsed canonical envelope (or heartbeat JSON for keepalive frames). */
  data: Record<string, unknown>;
}

/** Extracts the canonical `payload` object from a parsed SSE frame. */
export function eventPayload(event: ParsedSseEvent | undefined): Record<string, unknown> {
  const payload = event?.data.payload;
  if (typeof payload !== "object" || payload === null || Array.isArray(payload)) {
    throw new Error("SSE event payload is not an object");
  }
  return payload as Record<string, unknown>;
}

export interface ReadSseOptions {
  until?: (event: ParsedSseEvent) => boolean;
  timeoutMs?: number;
}

export async function readSseEvents(
  response: Response,
  options: ReadSseOptions = {},
): Promise<ParsedSseEvent[]> {
  if (!response.body) {
    throw new Error("SSE response has no body");
  }

  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  const events: ParsedSseEvent[] = [];
  const timeoutMs = options.timeoutMs ?? 5_000;
  let buffer = "";
  let timer: NodeJS.Timeout | undefined;

  const timeout = new Promise<never>((_resolve, reject) => {
    timer = setTimeout(() => {
      void reader.cancel().catch(() => {});
      reject(new Error(`timed out after ${timeoutMs}ms while reading SSE`));
    }, timeoutMs);
  });

  try {
    while (true) {
      const result = await Promise.race([reader.read(), timeout]);
      if (result.done) {
        return events;
      }

      buffer += decoder.decode(result.value, { stream: true });
      let boundary = buffer.indexOf("\n\n");
      while (boundary !== -1) {
        const frame = buffer.slice(0, boundary);
        buffer = buffer.slice(boundary + 2);
        const event = parseSseFrame(frame);
        if (event) {
          events.push(event);
          if (options.until?.(event)) {
            await reader.cancel();
            return events;
          }
        }
        boundary = buffer.indexOf("\n\n");
      }
    }
  } finally {
    if (timer !== undefined) {
      clearTimeout(timer);
    }
    reader.releaseLock();
  }
}

export async function waitForRunStatus(
  server: TestServer,
  runId: string,
  expectedStatuses: readonly string[],
  timeoutMs = 3_000,
): Promise<Record<string, unknown>> {
  const deadline = Date.now() + timeoutMs;
  while (Date.now() < deadline) {
    const response = await fetch(`${server.baseUrl}/v1/runs`, { headers: authHeaders() });
    const body = (await response.json()) as { runs: Array<Record<string, unknown>> };
    const run = body.runs.find((candidate) => candidate.runId === runId);
    if (run && expectedStatuses.includes(String(run.status))) {
      return run;
    }
    await delay(10);
  }
  throw new Error(`run ${runId} did not reach one of: ${expectedStatuses.join(", ")}`);
}

export function delay(ms: number): Promise<void> {
  return new Promise((resolve) => setTimeout(resolve, ms));
}

function parseSseFrame(frame: string): ParsedSseEvent | undefined {
  const dataLines: string[] = [];
  let eventName = "";
  let id: string | undefined;

  for (const line of frame.split("\n")) {
    if (line.startsWith("data:")) {
      dataLines.push(line.slice("data:".length).trimStart());
    } else if (line.startsWith("event:")) {
      eventName = line.slice("event:".length).trim();
    } else if (line.startsWith("id:")) {
      id = line.slice("id:".length).trim();
    }
  }

  if (dataLines.length === 0) {
    return undefined;
  }

  const data = JSON.parse(dataLines.join("\n")) as Record<string, unknown>;
  const parsed: ParsedSseEvent = {
    frame: eventName || String(data.eventType ?? data.type ?? ""),
    data,
  };
  if (id !== undefined && /^\d+$/.test(id)) {
    parsed.frameId = Number(id);
  }
  return parsed;
}
