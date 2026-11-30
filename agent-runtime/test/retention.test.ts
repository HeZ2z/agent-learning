import { afterEach, describe, expect, it, vi } from "vitest";
import type { RunManagerTimers } from "../src/runs/manager.js";
import {
  authHeaders,
  buildRunSpec,
  getRunEvents,
  postRun,
  readSseEvents,
  startTestServer,
  waitForRunStatus,
  type TestServer,
} from "./helpers.js";

describe("terminal run retention", () => {
  let server: TestServer | undefined;

  afterEach(async () => {
    await server?.close();
    server = undefined;
  });

  it("reclaims a terminal run after the TTL on the injected sweep timer", async () => {
    let now = new Date("2026-01-01T00:00:00.000Z");
    let sweepCallback: (() => void) | undefined;
    const timers: RunManagerTimers = {
      setInterval: (callback) => {
        sweepCallback = callback;
        return {};
      },
      clearInterval: vi.fn(),
    };
    server = await startTestServer({
      runManager: {
        now: () => now,
        runRetentionMs: 1_000,
        runRetentionMax: 0,
        sweepIntervalMs: 1_000,
        timers,
      },
    });

    const spec = buildRunSpec({ runId: "retention-ttl" });
    expect((await postRun(server, spec)).status).toBe(202);
    await waitForRunStatus(server, spec.runId, ["completed"]);
    expect(server.runs.has(spec.runId)).toBe(true);
    expect(sweepCallback).toBeDefined();

    const beforeReclaim = await getRunEvents(server, spec.runId);
    expect(beforeReclaim.status).toBe(200);
    expect((await readSseEvents(beforeReclaim)).map((event) => event.frame)).toEqual([
      "run_started",
      "run_completed",
    ]);

    now = new Date(now.getTime() + 1_001);
    sweepCallback?.();

    expect(server.runs.has(spec.runId)).toBe(false);
    const listResponse = await fetch(`${server.baseUrl}/v1/runs`, { headers: authHeaders() });
    const list = (await listResponse.json()) as { runs: unknown[] };
    expect(list.runs).toEqual([]);

    const afterReclaim = await getRunEvents(server, spec.runId);
    expect(afterReclaim.status).toBe(404);
    const error = (await afterReclaim.json()) as { error: { code: string } };
    expect(error.error.code).toBe("run_not_found");
  });

  it("evicts the oldest terminal runs beyond RUN_RETENTION_MAX", async () => {
    let now = new Date("2026-01-01T00:00:00.000Z");
    server = await startTestServer({
      runManager: {
        now: () => now,
        runRetentionMs: 0,
        runRetentionMax: 2,
        sweepIntervalMs: 0,
      },
    });

    const runIds = ["retention-first", "retention-second", "retention-third"];
    for (const runId of runIds) {
      const spec = buildRunSpec({ runId });
      expect((await postRun(server, spec)).status).toBe(202);
      await waitForRunStatus(server, spec.runId, ["completed"]);
      now = new Date(now.getTime() + 1_000);
    }

    expect(server.runs.has("retention-first")).toBe(false);
    expect(server.runs.has("retention-second")).toBe(true);
    expect(server.runs.has("retention-third")).toBe(true);

    const listResponse = await fetch(`${server.baseUrl}/v1/runs`, { headers: authHeaders() });
    const list = (await listResponse.json()) as { runs: Array<{ runId: string }> };
    expect(list.runs.map((run) => run.runId)).toEqual([
      "retention-second",
      "retention-third",
    ]);

    const reclaimed = await getRunEvents(server, "retention-first");
    expect(reclaimed.status).toBe(404);
  });
});
