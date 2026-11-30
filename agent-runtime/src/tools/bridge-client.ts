/**
 * HTTP bridge to the backend's internal tool API.
 *
 * Contract (ADR-0032): POST {baseUrl}/internal/agent-tools/{toolName} with
 * run-scoped headers X-Agent-Run-Id / X-Agent-Run-Token and body
 * `{ runId, args }`. The backend remains the authority for tool execution,
 * capability checks, and domain writes.
 *
 * This module never logs. Error messages intentionally omit the run token and
 * the tool arguments so they stay safe to surface in run events and logs.
 */

export const DEFAULT_TOOL_BRIDGE_TIMEOUT_MS = 30_000;

export interface ToolBridgeClientOptions {
  /** Backend base URL, for example `http://backend:8000`. */
  baseUrl: string;
  /** Run id sent in the `X-Agent-Run-Id` header and request body. */
  runId: string;
  /** Short-lived run-scoped credential; never logged or returned to callers. */
  runToken: string;
  /** Injectable fetch implementation for tests. Defaults to the global fetch. */
  fetchImpl?: typeof fetch;
  /** Per-call timeout in milliseconds, combined with the caller's AbortSignal. */
  timeoutMs?: number;
}

export interface ToolBridgeClient {
  /**
   * Calls one backend tool. Resolves with the backend's `result` value on
   * success. Transport and authorization problems reject with
   * `ToolBridgeError`; caller cancellation rejects with an `AbortError`.
   */
  callTool: (
    toolName: string,
    args: Record<string, unknown>,
    signal?: AbortSignal,
  ) => Promise<unknown>;
}

export interface ToolBridgeErrorOptions {
  code: string;
  toolName: string;
  status?: number;
  retryable?: boolean;
  cause?: unknown;
}

/**
 * Structured bridge error. `code` is either a bridge-level code documented in
 * the README or, for backend `{ ok: false }` responses, the backend-provided
 * tool error code.
 */
export class ToolBridgeError extends Error {
  readonly code: string;
  readonly toolName: string;
  readonly status: number | undefined;
  readonly retryable: boolean;

  constructor(message: string, options: ToolBridgeErrorOptions) {
    super(message, options.cause === undefined ? undefined : { cause: options.cause });
    this.name = "ToolBridgeError";
    this.code = options.code;
    this.toolName = options.toolName;
    this.status = options.status;
    this.retryable = options.retryable ?? false;
  }
}

export function createToolBridgeClient(options: ToolBridgeClientOptions): ToolBridgeClient {
  const baseUrl = normalizeBaseUrl(options.baseUrl);
  const runId = requireNonEmpty(options.runId, "runId");
  const runToken = requireNonEmpty(options.runToken, "runToken");
  const timeoutMs = normalizeTimeout(options.timeoutMs);
  const fetchImpl = options.fetchImpl ?? fetch;
  const endpointPrefix = `${baseUrl}/internal/agent-tools/`;

  return {
    callTool: async (toolName, args, signal) => {
      if (typeof toolName !== "string" || toolName.trim() === "") {
        throw new TypeError("toolName must be a non-empty string");
      }
      if (!isPlainObject(args)) {
        throw new ToolBridgeError("tool arguments must be a JSON object", {
          code: "invalid_arguments",
          toolName,
        });
      }

      let body: string;
      try {
        body = JSON.stringify({ runId, args });
      } catch (error) {
        throw new ToolBridgeError("tool arguments are not JSON serializable", {
          code: "invalid_arguments",
          toolName,
          cause: error,
        });
      }

      const timeoutSignal = AbortSignal.timeout(timeoutMs);
      const requestSignal = signal ? AbortSignal.any([signal, timeoutSignal]) : timeoutSignal;

      let response: Response;
      try {
        response = await fetchImpl(`${endpointPrefix}${encodeURIComponent(toolName)}`, {
          method: "POST",
          headers: {
            Accept: "application/json",
            "Content-Type": "application/json",
            "X-Agent-Run-Id": runId,
            "X-Agent-Run-Token": runToken,
          },
          body,
          signal: requestSignal,
        });
      } catch (error) {
        // The caller's cancellation always wins and must surface as an
        // AbortError so pi marks the tool call as aborted rather than failed.
        const cancelled = cancellationFailure(signal, timeoutSignal, timeoutMs, toolName);
        if (cancelled) {
          throw cancelled;
        }
        throw new ToolBridgeError("tool bridge request failed: network error", {
          code: "network_error",
          toolName,
          retryable: true,
          cause: error,
        });
      }

      if (!response.ok) {
        await discardBody(response);
        const cancelled = cancellationFailure(signal, timeoutSignal, timeoutMs, toolName);
        if (cancelled) {
          throw cancelled;
        }
        throw statusError(response.status, toolName);
      }

      let payload: unknown;
      try {
        payload = (await response.json()) as unknown;
      } catch (error) {
        // A body can also be interrupted by the timeout or caller abort even
        // after the response headers arrived.
        const cancelled = cancellationFailure(signal, timeoutSignal, timeoutMs, toolName);
        if (cancelled) {
          throw cancelled;
        }
        throw new ToolBridgeError("tool bridge returned invalid JSON", {
          code: "invalid_response",
          toolName,
          status: response.status,
          cause: error,
        });
      }

      if (!isPlainObject(payload) || typeof payload.ok !== "boolean") {
        throw new ToolBridgeError("tool bridge returned an invalid response envelope", {
          code: "invalid_response",
          toolName,
          status: response.status,
        });
      }

      if (payload.ok === false) {
        const remote = isPlainObject(payload.error) ? payload.error : {};
        const code =
          typeof remote.code === "string" && remote.code.trim() !== ""
            ? remote.code
            : "tool_execution_failed";
        const message =
          typeof remote.message === "string" && remote.message.trim() !== ""
            ? remote.message
            : "tool execution failed";
        throw new ToolBridgeError(message, {
          code,
          toolName,
          status: response.status,
        });
      }

      return payload.result;
    },
  };
}

function normalizeBaseUrl(raw: string): string {
  if (typeof raw !== "string" || raw.trim() === "") {
    throw new TypeError("baseUrl must be a non-empty http(s) URL");
  }

  const trimmed = raw.trim();
  let parsed: URL;
  try {
    parsed = new URL(trimmed);
  } catch {
    throw new TypeError("baseUrl must be a non-empty http(s) URL");
  }

  if (parsed.protocol !== "http:" && parsed.protocol !== "https:") {
    throw new TypeError("baseUrl must use the http or https scheme");
  }

  return trimmed.replace(/\/+$/, "");
}

function requireNonEmpty(value: string, field: string): string {
  if (typeof value !== "string" || value.trim() === "") {
    throw new TypeError(`${field} must be a non-empty string`);
  }
  return value;
}

function normalizeTimeout(timeoutMs: number | undefined): number {
  if (timeoutMs === undefined) {
    return DEFAULT_TOOL_BRIDGE_TIMEOUT_MS;
  }
  if (!Number.isFinite(timeoutMs) || timeoutMs <= 0) {
    throw new TypeError("timeoutMs must be a positive number of milliseconds");
  }
  return timeoutMs;
}

async function discardBody(response: Response): Promise<void> {
  try {
    await response.body?.cancel();
  } catch {
    // The connection may already be gone; nothing to release in that case.
  }
}

/**
 * Returns the cancellation error that should win over any transport error, or
 * undefined when neither the caller nor the timeout aborted the request.
 */
function cancellationFailure(
  signal: AbortSignal | undefined,
  timeoutSignal: AbortSignal,
  timeoutMs: number,
  toolName: string,
): DOMException | ToolBridgeError | undefined {
  if (signal?.aborted) {
    return abortError(signal.reason);
  }
  if (timeoutSignal.aborted) {
    return new ToolBridgeError(`tool bridge call timed out after ${timeoutMs}ms`, {
      code: "timeout",
      toolName,
      retryable: true,
    });
  }
  return undefined;
}

function statusError(status: number, toolName: string): ToolBridgeError {
  if (status === 401) {
    return new ToolBridgeError("tool bridge authentication failed (401)", {
      code: "unauthorized",
      toolName,
      status,
    });
  }
  if (status === 403) {
    return new ToolBridgeError("tool bridge authorization failed (403)", {
      code: "forbidden",
      toolName,
      status,
    });
  }
  if (status === 404) {
    return new ToolBridgeError(`unknown backend tool: ${toolName}`, {
      code: "tool_not_found",
      toolName,
      status,
    });
  }
  if (status >= 500) {
    return new ToolBridgeError(`tool bridge backend error (${status})`, {
      code: "backend_error",
      toolName,
      status,
      retryable: true,
    });
  }
  return new ToolBridgeError(`tool bridge request failed (${status})`, {
    code: "http_error",
    toolName,
    status,
    retryable: status === 408 || status === 429,
  });
}

function abortError(reason: unknown): DOMException {
  if (reason instanceof DOMException && reason.name === "AbortError") {
    return reason;
  }

  const error = new DOMException("tool bridge call aborted", "AbortError");
  if (reason !== undefined) {
    Object.defineProperty(error, "cause", {
      value: reason,
      configurable: true,
      enumerable: false,
      writable: true,
    });
  }
  return error;
}

function isPlainObject(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}
