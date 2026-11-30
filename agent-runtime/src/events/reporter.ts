/**
 * Best-effort backend reporting for canonical run events.
 *
 * Contract (ADR-0032): POST {baseUrl}/internal/agent-runs/{runId}/events with
 * run-scoped headers X-Agent-Run-Id / X-Agent-Run-Token and body
 * `{ events: [canonicalEvent] }`. The backend owns persistence and converges
 * the run/task from these events; the runtime keeps only a bounded in-memory
 * registry. The backend deduplicates by `(runId, runtimeSeq)`, so redelivering
 * after an ambiguous failure is safe.
 *
 * Delivery is serial per reporter (one run): each event is sent only after the
 * previous event settled, preserving canonical `seq` order. Failures retry
 * according to `retryDelaysMs`; a final failure is logged without the run
 * token or event payload and never rejects. Reporting therefore cannot break
 * the run lifecycle.
 */

import type { Logger } from "../logger.js";
import type { RunEvent } from "../runs/events.js";

export const DEFAULT_EVENT_REPORT_TIMEOUT_MS = 5_000;

/** Default backoff between delivery attempts; four attempts in total. */
export const DEFAULT_EVENT_REPORT_RETRY_DELAYS_MS: readonly number[] = [100, 300, 1_000];

export interface BackendEventReporterOptions {
  /** Backend base URL, for example `http://backend:8000`. */
  baseUrl: string;
  /** Run id sent in the `X-Agent-Run-Id` header and the ingest path. */
  runId: string;
  /** Short-lived run-scoped credential; never logged. */
  runToken: string;
  /** Injectable fetch implementation for tests. Defaults to the global fetch. */
  fetchImpl?: typeof fetch;
  /** Structured logger used for terminal delivery failures. */
  logger?: Logger;
  /** Per-attempt request timeout in milliseconds. */
  timeoutMs?: number;
  /**
   * Delays before each retry. The number of attempts is
   * `retryDelaysMs.length + 1`; an empty list disables retries.
   */
  retryDelaysMs?: readonly number[];
}

/**
 * Per-run event sink. `report` only enqueues, so `RunManager.emit` stays
 * synchronous; `flush` waits for the events queued so far.
 */
export interface BackendEventReporter {
  /** Enqueues one canonical event; never throws and never blocks the caller. */
  report: (event: RunEvent) => void;
  /**
   * Resolves after every event enqueued before this call has settled. Events
   * reported after `flush()` starts join the queue and are not awaited by that
   * call; a later `flush()` awaits them.
   */
  flush: () => Promise<void>;
}

export function createBackendEventReporter(
  options: BackendEventReporterOptions,
): BackendEventReporter {
  const baseUrl = normalizeBaseUrl(options.baseUrl);
  const runId = requireNonEmpty(options.runId, "runId");
  const runToken = requireNonEmpty(options.runToken, "runToken");
  const timeoutMs = normalizeTimeout(options.timeoutMs);
  const retryDelaysMs = normalizeRetryDelays(options.retryDelaysMs);
  const fetchImpl = options.fetchImpl ?? fetch;
  const logger = options.logger;
  const endpoint = `${baseUrl}/internal/agent-runs/${encodeURIComponent(runId)}/events`;

  const postEvent = async (event: RunEvent): Promise<void> => {
    let body: string;
    try {
      body = JSON.stringify({ events: [event] });
    } catch (error) {
      throw new Error("run event is not JSON serializable", { cause: error });
    }

    const response = await fetchImpl(endpoint, {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        "X-Agent-Run-Id": runId,
        "X-Agent-Run-Token": runToken,
      },
      body,
      signal: AbortSignal.timeout(timeoutMs),
    });

    if (!response.ok) {
      await discardBody(response);
      throw new Error(`backend event ingest responded with HTTP ${response.status}`);
    }
    await discardBody(response);
  };

  const deliver = async (event: RunEvent): Promise<void> => {
    const attempts = retryDelaysMs.length + 1;
    for (let attempt = 1; attempt <= attempts; attempt += 1) {
      try {
        await postEvent(event);
        return;
      } catch (error) {
        const delayMs = retryDelaysMs[attempt - 1];
        if (delayMs !== undefined) {
          await sleep(delayMs);
          continue;
        }
        logger?.warn("backend run event delivery failed", {
          runId,
          eventType: event.eventType,
          seq: event.seq,
          attempts: attempt,
          reason: describeError(error),
        });
      }
    }
  };

  let queue: Promise<void> = Promise.resolve();

  return {
    report: (event) => {
      // Chain on the previous delivery so one run's events stay ordered. The
      // catch guard keeps a faulty fetch/logger from poisoning the chain or
      // producing an unhandled rejection.
      queue = queue
        .then(() => deliver(event))
        .catch(() => {
          /* delivery is best-effort; failures are already logged above */
        });
    },
    flush: async () => {
      await queue;
    },
  };
}

function normalizeBaseUrl(raw: string): string {
  if (typeof raw !== "string" || raw.trim() === "") {
    throw new TypeError("baseUrl must be a non-empty http(s) URL");
  }

  let parsed: URL;
  try {
    parsed = new URL(raw.trim());
  } catch {
    throw new TypeError("baseUrl must be a non-empty http(s) URL");
  }

  if (parsed.protocol !== "http:" && parsed.protocol !== "https:") {
    throw new TypeError("baseUrl must use the http or https scheme");
  }

  return raw.trim().replace(/\/+$/, "");
}

function requireNonEmpty(value: string, field: string): string {
  if (typeof value !== "string" || value.trim() === "") {
    throw new TypeError(`${field} must be a non-empty string`);
  }
  return value;
}

function normalizeTimeout(timeoutMs: number | undefined): number {
  if (timeoutMs === undefined) {
    return DEFAULT_EVENT_REPORT_TIMEOUT_MS;
  }
  if (!Number.isFinite(timeoutMs) || timeoutMs <= 0) {
    throw new TypeError("timeoutMs must be a positive number of milliseconds");
  }
  return timeoutMs;
}

function normalizeRetryDelays(retryDelaysMs: readonly number[] | undefined): readonly number[] {
  if (retryDelaysMs === undefined) {
    return DEFAULT_EVENT_REPORT_RETRY_DELAYS_MS;
  }
  if (!Array.isArray(retryDelaysMs)) {
    throw new TypeError("retryDelaysMs must be an array of non-negative numbers");
  }
  for (const delayMs of retryDelaysMs) {
    if (typeof delayMs !== "number" || !Number.isFinite(delayMs) || delayMs < 0) {
      throw new TypeError("retryDelaysMs must be an array of non-negative numbers");
    }
  }
  return [...retryDelaysMs];
}

async function discardBody(response: Response): Promise<void> {
  try {
    await response.body?.cancel();
  } catch {
    // The connection may already be gone; nothing to release in that case.
  }
}

function sleep(ms: number): Promise<void> {
  return new Promise((resolve) => {
    setTimeout(resolve, ms);
  });
}

function describeError(error: unknown): string {
  if (error instanceof Error) {
    return error.message;
  }
  return String(error);
}
