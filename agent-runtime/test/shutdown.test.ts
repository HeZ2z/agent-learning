import { afterEach, describe, expect, it, vi } from "vitest";
import type { RunEvent } from "../src/runs/events.js";
import { createShutdownHandler } from "../src/shutdown.js";
import {
  buildRunSpec,
  createTestAgent,
  postRun,
  startTestServer,
  waitForRunStatus,
  type TestServer,
} from "./helpers.js";

const NO_RETENTION = {
  maxConcurrentRuns: 20,
  runRetentionMs: 0,
  runRetentionMax: 0,
  sweepIntervalMs: 0,
} as const;

describe("graceful shutdown", () => {
  let server: TestServer | undefined;

  afterEach(async () => {
    await server?.close();
    server = undefined;
  });

  it("aborts in-flight runs with reason shutdown, settles, and exits 0", async () => {
    server = await startTestServer({
      runManager: { ...NO_RETENTION },
      actions: {
        "test.await_abort": (spec, context) => {
          const agent = createTestAgent(spec);
          return {
            agent,
            execute: () =>
              new Promise<void>((resolve) => {
                if (context.signal.aborted) {
                  resolve();
                  return;
                }
                context.signal.addEventListener("abort", () => resolve(), { once: true });
              }),
          };
        },
      },
    });

    const spec = buildRunSpec({ runId: "shutdown-settles", actionType: "test.await_abort" });
    expect((await postRun(server, spec)).status).toBe(202);
    await waitForRunStatus(server, spec.runId, ["running"]);

    const events: RunEvent[] = [];
    server.runs.subscribe(spec.runId, 0, (event) => events.push(event));

    const close = vi.fn(async () => {});
    const exit = vi.fn();
    const graceMs = 500;
    const shutdown = createShutdownHandler({
      runs: server.runs,
      server: { close },
      logger: server.logger,
      graceMs,
      exit,
    });

    const first = shutdown("SIGTERM");
    const second = shutdown("SIGTERM");
    expect(second).toBe(first);

    const result = await first;
    expect(result).toMatchObject({
      signal: "SIGTERM",
      outcome: "settled",
      exitCode: 0,
      activeRuns: [spec.runId],
    });
    expect(result.durationMs).toBeLessThan(graceMs);
    expect(exit).toHaveBeenCalledTimes(1);
    expect(exit).toHaveBeenCalledWith(0);
    expect(close).toHaveBeenCalledWith({ force: false });

    expect(events.map((event) => event.eventType)).toEqual(["run_started", "run_cancelled"]);
    expect(events.at(-1)?.payload).toEqual({ reason: "shutdown" });

    await waitForRunStatus(server, spec.runId, ["cancelled"]);
  });

  it("forces abort and exits 1 when a run exceeds the grace period", async () => {
    server = await startTestServer({
      runManager: { ...NO_RETENTION },
      actions: {
        "test.never_settles": (spec) => {
          const agent = createTestAgent(spec);
          return {
            agent,
            execute: () => new Promise<void>(() => {}),
          };
        },
      },
    });

    const spec = buildRunSpec({ runId: "shutdown-timeout", actionType: "test.never_settles" });
    expect((await postRun(server, spec)).status).toBe(202);
    await waitForRunStatus(server, spec.runId, ["running"]);

    const close = vi.fn(async () => {});
    const exit = vi.fn();
    const graceMs = 60;
    const shutdown = createShutdownHandler({
      runs: server.runs,
      server: { close },
      logger: server.logger,
      graceMs,
      exit,
    });

    const result = await shutdown("SIGTERM");

    expect(result.outcome).toBe("timeout");
    expect(result.exitCode).toBe(1);
    expect(result.durationMs).toBeGreaterThanOrEqual(graceMs - 20);
    expect(result.durationMs).toBeLessThan(2_000);
    expect(exit).toHaveBeenCalledTimes(1);
    expect(exit).toHaveBeenCalledWith(1);
    expect(close).toHaveBeenCalledWith({ force: false });
    expect(close).toHaveBeenCalledWith({ force: true });
    expect(server.runs.activeRunCount()).toBe(1);
  });
});
