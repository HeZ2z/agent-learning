import type { RuntimeServer } from "./http/server.js";
import type { Logger } from "./logger.js";
import type { RunManager, SettlementOutcome } from "./runs/manager.js";

export interface ShutdownHandlerOptions {
  runs: RunManager;
  server: Pick<RuntimeServer, "close">;
  logger: Logger;
  /** How long in-flight runs get to settle before the process is forced out. */
  graceMs: number;
  /** Injected so tests never terminate their own process. */
  exit: (code: number) => void;
}

export interface ShutdownResult {
  signal: NodeJS.Signals;
  outcome: SettlementOutcome;
  exitCode: 0 | 1;
  activeRuns: string[];
  durationMs: number;
}

export type ShutdownHandler = (signal: NodeJS.Signals) => Promise<ShutdownResult>;

/**
 * Builds the SIGTERM/SIGINT handler.
 *
 * Order matters: stop accepting new connections first, then abort in-flight
 * runs with the `shutdown` cancellation reason, then wait at most `graceMs`
 * for canonical `run_cancelled` events and prompt settlement. On timeout the
 * remaining runs are aborted again and open connections are force-closed.
 *
 * The returned handler is idempotent; repeated signals observe the same
 * shutdown promise and the process exit callback runs once.
 */
export function createShutdownHandler(options: ShutdownHandlerOptions): ShutdownHandler {
  let pending: Promise<ShutdownResult> | undefined;

  return (signal: NodeJS.Signals): Promise<ShutdownResult> => {
    pending ??= runShutdown(signal, options);
    return pending;
  };
}

async function runShutdown(
  signal: NodeJS.Signals,
  options: ShutdownHandlerOptions,
): Promise<ShutdownResult> {
  const startedAt = Date.now();
  options.logger.info("graceful shutdown started", {
    signal,
    graceMs: options.graceMs,
  });

  // Do not await: `server.close()` resolves only after every keep-alive and SSE
  // connection is gone, but those connections must stay open long enough to
  // receive the terminal run_cancelled frame. Calling it already makes the
  // listener stop accepting new connections.
  void options.server.close({ force: false }).catch((error: unknown) => {
    options.logger.warn("failed to close http server during shutdown", {
      reason: describeError(error),
    });
  });

  const activeRuns = options.runs.beginShutdown();
  const outcome = await options.runs.waitForSettlement(activeRuns, options.graceMs);
  const durationMs = Date.now() - startedAt;

  if (outcome === "timeout") {
    options.logger.error("graceful shutdown grace period exceeded; forcing abort", {
      signal,
      graceMs: options.graceMs,
      durationMs,
      activeRunCount: options.runs.activeRunCount(),
    });
    // Abort again and drop SSE/keep-alive sockets so shutdown cannot hang.
    options.runs.beginShutdown();
    void options.server.close({ force: true }).catch((error: unknown) => {
      options.logger.warn("failed to force close http server during shutdown", {
        reason: describeError(error),
      });
    });
    options.exit(1);
    return { signal, outcome, exitCode: 1, activeRuns, durationMs };
  }

  options.logger.info("graceful shutdown complete", {
    signal,
    durationMs,
    settledRuns: activeRuns.length,
  });
  options.exit(0);
  return { signal, outcome, exitCode: 0, activeRuns, durationMs };
}

function describeError(error: unknown): string {
  if (error instanceof Error) {
    return error.message;
  }
  return String(error);
}
