import {
  createServer,
  type IncomingMessage,
  type Server,
  type ServerResponse,
} from "node:http";
import {
  ProviderCompletionError,
  completeOnce,
  streamCompletion,
} from "../completions/executor.js";
import { parseCompletionRequest } from "../completions/request.js";
import type { CompletionResult } from "../completions/types.js";
import type { Logger } from "../logger.js";
import type { RuntimeModelProvider } from "../providers/models.js";
import { isTerminalEventType } from "../runs/events.js";
import type { RunManager } from "../runs/manager.js";
import { parseRunSpec } from "../runs/spec.js";
import { isAuthorized } from "./auth.js";
import {
  formatCompletionDelta,
  formatCompletionDone,
  formatCompletionError,
  formatHeartbeat,
  formatRunEvent,
} from "./sse.js";

const DEFAULT_HEARTBEAT_INTERVAL_MS = 15_000;
const DEFAULT_BODY_LIMIT_BYTES = 1024 * 1024;
const RUN_ACTION_PATH = /^\/v1\/runs\/([^/]+)\/(events|cancel)$/;

export interface RuntimeServerOptions {
  token: string;
  version: string;
  runs: RunManager;
  /** Process-wide provider reused by runs and internal completion endpoints. */
  provider: RuntimeModelProvider;
  logger: Logger;
  heartbeatIntervalMs?: number;
  bodyLimitBytes?: number;
}

export interface RuntimeServerCloseOptions {
  /** Defaults to true. Graceful shutdown sets false to keep SSE connections. */
  force?: boolean;
}

export interface RuntimeServer {
  server: Server;
  close: (options?: RuntimeServerCloseOptions) => Promise<void>;
}

export function createRuntimeServer(options: RuntimeServerOptions): RuntimeServer {
  const heartbeatIntervalMs = Math.max(
    100,
    options.heartbeatIntervalMs ?? DEFAULT_HEARTBEAT_INTERVAL_MS,
  );
  const bodyLimitBytes = options.bodyLimitBytes ?? DEFAULT_BODY_LIMIT_BYTES;

  const server = createServer((request, response) => {
    void handleRequest(request, response).catch((error: unknown) => {
      if (response.headersSent) {
        response.end();
        return;
      }

      if (error instanceof HttpError) {
        sendJson(response, error.status, {
          error: { code: error.code, message: error.message },
        });
        return;
      }

      options.logger.error("unhandled request error", {
        method: request.method,
        reason: error instanceof Error ? error.message : String(error),
      });
      sendJson(response, 500, {
        error: { code: "internal_error", message: "internal server error" },
      });
    });
  });

  async function handleRequest(request: IncomingMessage, response: ServerResponse): Promise<void> {
    const method = request.method ?? "GET";
    const pathname = new URL(request.url ?? "/", "http://localhost").pathname;

    if (pathname === "/healthz") {
      if (method !== "GET") {
        throw new HttpError(405, "method_not_allowed", "healthz only supports GET");
      }
      sendJson(response, 200, { status: "ok", version: options.version });
      return;
    }

    if (!isAuthorized(request.headers.authorization, options.token)) {
      throw new HttpError(401, "unauthorized", "missing or invalid bearer token");
    }

    if (pathname === "/v1/runs") {
      if (method === "GET") {
        sendJson(response, 200, { runs: options.runs.list() });
        return;
      }
      if (method === "POST") {
        await handleCreateRun(request, response);
        return;
      }
      throw new HttpError(405, "method_not_allowed", "use GET or POST");
    }

    if (pathname === "/v1/completions") {
      if (method !== "POST") {
        throw new HttpError(405, "method_not_allowed", "completions only supports POST");
      }
      await handleCompletion(request, response);
      return;
    }

    if (pathname === "/v1/completions/stream") {
      if (method !== "POST") {
        throw new HttpError(405, "method_not_allowed", "completion stream only supports POST");
      }
      await handleCompletionStream(request, response);
      return;
    }

    const match = RUN_ACTION_PATH.exec(pathname);
    if (!match) {
      throw new HttpError(404, "not_found", "route not found");
    }

    const rawRunId = match[1];
    const action = match[2];
    if (!rawRunId || !action) {
      throw new HttpError(404, "not_found", "route not found");
    }

    let runId: string;
    try {
      runId = decodeURIComponent(rawRunId);
    } catch {
      throw new HttpError(400, "invalid_run_id", "runId must be URL encoded");
    }

    if (action === "events") {
      if (method !== "GET") {
        throw new HttpError(405, "method_not_allowed", "events only supports GET");
      }
      handleRunEvents(request, response, runId);
      return;
    }

    if (method !== "POST") {
      throw new HttpError(405, "method_not_allowed", "cancel only supports POST");
    }
    handleCancelRun(response, runId);
  }

  async function handleCreateRun(
    request: IncomingMessage,
    response: ServerResponse,
  ): Promise<void> {
    const body = await readJsonBody(request, bodyLimitBytes);
    const parsed = parseRunSpec(body);
    if (!parsed.ok) {
      throw new HttpError(400, "invalid_run_spec", parsed.message);
    }

    const accepted = options.runs.accept(parsed.spec);
    if (!accepted.created && accepted.reason === "capacity_exceeded") {
      throw new HttpError(
        429,
        "capacity_exceeded",
        "max concurrent runs reached; retry after an in-flight run finishes",
      );
    }
    sendJson(response, 202, { accepted: true });
  }

  async function handleCompletion(
    request: IncomingMessage,
    response: ServerResponse,
  ): Promise<void> {
    const parsed = parseCompletionRequest(await readJsonBody(request, bodyLimitBytes));
    if (!parsed.ok) {
      throw new HttpError(400, "invalid_completion_request", parsed.message);
    }

    let result: CompletionResult;
    try {
      result = await completeOnce(options.provider, parsed.request);
    } catch (error) {
      if (error instanceof ProviderCompletionError) {
        throw new HttpError(502, "provider_error", error.message);
      }
      throw error;
    }

    sendJson(response, 200, {
      text: result.text,
      finishReason: result.finishReason,
      ...(result.usage === undefined ? {} : { usage: result.usage }),
    });
  }

  /**
   * Streams provider deltas as SSE. The provider request is aborted when the
   * client disappears; terminal frames are written at most once.
   */
  async function handleCompletionStream(
    request: IncomingMessage,
    response: ServerResponse,
  ): Promise<void> {
    const parsed = parseCompletionRequest(await readJsonBody(request, bodyLimitBytes), {
      allowJson: false,
    });
    if (!parsed.ok) {
      throw new HttpError(400, "invalid_completion_request", parsed.message);
    }

    const abortController = new AbortController();
    let finished = false;

    const handleDisconnect = (): void => {
      if (finished) {
        return;
      }
      finished = true;
      abortController.abort();
    };

    const writeFrame = (frame: string): void => {
      if (finished || abortController.signal.aborted || response.writableEnded) {
        return;
      }
      try {
        response.write(frame);
      } catch {
        handleDisconnect();
      }
    };

    const sendTerminalFrame = (frame: string): void => {
      if (finished || abortController.signal.aborted || response.writableEnded) {
        return;
      }
      try {
        response.write(frame);
        finished = true;
        response.end();
      } catch {
        handleDisconnect();
      }
    };

    // `IncomingMessage` emits `close` once the request body is consumed, while
    // the response is still streaming. A client disconnect during SSE is
    // therefore observed on the response or the underlying socket.
    response.on("close", handleDisconnect);
    response.on("error", handleDisconnect);
    request.socket.on("close", handleDisconnect);

    response.writeHead(200, {
      "Content-Type": "text/event-stream; charset=utf-8",
      "Cache-Control": "no-cache, no-transform",
      Connection: "keep-alive",
      "X-Accel-Buffering": "no",
    });
    response.flushHeaders();

    try {
      const result = await streamCompletion(
        options.provider,
        parsed.request,
        (text) => {
          writeFrame(formatCompletionDelta(text));
        },
        abortController.signal,
      );
      sendTerminalFrame(formatCompletionDone(result.finishReason, result.usage));
    } catch (error) {
      if (finished || abortController.signal.aborted) {
        return;
      }
      if (!(error instanceof ProviderCompletionError)) {
        options.logger.warn("unexpected completion stream failure", { endpoint: "stream" });
      }
      sendTerminalFrame(formatCompletionError("provider request failed"));
    } finally {
      response.off("close", handleDisconnect);
      response.off("error", handleDisconnect);
      request.socket.off("close", handleDisconnect);
    }
  }

  function handleCancelRun(response: ServerResponse, runId: string): void {
    const result = options.runs.cancel(runId);
    if (result === "not_found") {
      throw new HttpError(404, "run_not_found", `unknown runId: ${runId}`);
    }
    sendJson(response, 202, { accepted: true });
  }

  function handleRunEvents(
    request: IncomingMessage,
    response: ServerResponse,
    runId: string,
  ): void {
    if (!options.runs.has(runId)) {
      throw new HttpError(404, "run_not_found", `unknown runId: ${runId}`);
    }

    const afterSeq = parseLastEventId(request.headers["last-event-id"]);
    response.writeHead(200, {
      "Content-Type": "text/event-stream; charset=utf-8",
      "Cache-Control": "no-cache, no-transform",
      Connection: "keep-alive",
      "X-Accel-Buffering": "no",
    });
    response.flushHeaders();

    let closed = false;
    let heartbeatTimer: NodeJS.Timeout | undefined;
    let unsubscribe = (): void => {};

    const closeStream = (endResponse: boolean): void => {
      if (closed) {
        return;
      }
      closed = true;
      if (heartbeatTimer !== undefined) {
        clearInterval(heartbeatTimer);
        heartbeatTimer = undefined;
      }
      unsubscribe();
      if (endResponse) {
        response.end();
      }
    };

    response.on("close", () => {
      closeStream(false);
    });

    const subscription = options.runs.subscribe(runId, afterSeq, (event) => {
      if (closed) {
        return;
      }
      response.write(formatRunEvent(event));
      if (isTerminalEventType(event.eventType)) {
        closeStream(true);
      }
    });

    if (!subscription) {
      closeStream(true);
      return;
    }
    unsubscribe = subscription.unsubscribe;

    for (const event of subscription.backlog) {
      if (closed) {
        break;
      }
      response.write(formatRunEvent(event));
      if (isTerminalEventType(event.eventType)) {
        closeStream(true);
      }
    }

    if (!closed && subscription.terminal) {
      closeStream(true);
    }

    if (!closed) {
      heartbeatTimer = setInterval(() => {
        if (!closed) {
          response.write(formatHeartbeat(runId, new Date().toISOString()));
        }
      }, heartbeatIntervalMs);
      heartbeatTimer.unref();
    }
  }

  return {
    server,
    close: (closeOptions: RuntimeServerCloseOptions = {}): Promise<void> =>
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
        // A graceful shutdown keeps in-flight SSE streams alive so clients can
        // receive the terminal run_cancelled frame; the force path drops them.
        if (closeOptions.force !== false) {
          server.closeAllConnections();
        }
      }),
  };
}

class HttpError extends Error {
  constructor(
    readonly status: number,
    readonly code: string,
    message: string,
  ) {
    super(message);
    this.name = "HttpError";
  }
}

function sendJson(response: ServerResponse, status: number, body: unknown): void {
  const payload = JSON.stringify(body);
  response.writeHead(status, {
    "Content-Type": "application/json; charset=utf-8",
    "Content-Length": Buffer.byteLength(payload),
    "Cache-Control": "no-store",
  });
  response.end(payload);
}

async function readJsonBody(request: IncomingMessage, limitBytes: number): Promise<unknown> {
  const chunks: Buffer[] = [];
  let size = 0;

  for await (const chunk of request as AsyncIterable<Buffer | string>) {
    const buffer = typeof chunk === "string" ? Buffer.from(chunk) : chunk;
    size += buffer.byteLength;
    if (size > limitBytes) {
      throw new HttpError(413, "payload_too_large", `request body exceeds ${limitBytes} bytes`);
    }
    chunks.push(buffer);
  }

  if (chunks.length === 0) {
    throw new HttpError(400, "invalid_json", "request body is required");
  }

  try {
    return JSON.parse(Buffer.concat(chunks).toString("utf8")) as unknown;
  } catch {
    throw new HttpError(400, "invalid_json", "request body must be valid JSON");
  }
}

function parseLastEventId(header: string | string[] | undefined): number {
  const raw = Array.isArray(header) ? header[0] : header;
  if (!raw) {
    return 0;
  }

  const trimmed = raw.trim();
  if (!/^\d+$/.test(trimmed)) {
    return 0;
  }

  const parsed = Number(trimmed);
  return Number.isSafeInteger(parsed) ? parsed : 0;
}
