import { afterEach, describe, expect, it } from "vitest";
import {
  authHeaders,
  buildRunSpec,
  cancelRun,
  postRun,
  startTestServer,
  waitForRunStatus,
  type TestServer,
} from "./helpers.js";

describe("run concurrency backpressure", () => {
  let server: TestServer | undefined;

  afterEach(async () => {
    await server?.close();
    server = undefined;
  });

  it("rejects the MAX+1 run with 429 and accepts again after a slot is released", async () => {
    server = await startTestServer({
      delayMs: 800,
      runManager: {
        maxConcurrentRuns: 1,
        runRetentionMs: 0,
        runRetentionMax: 0,
        sweepIntervalMs: 0,
      },
    });

    const first = buildRunSpec({ runId: "capacity-first" });
    const second = buildRunSpec({ runId: "capacity-second" });

    expect((await postRun(server, first)).status).toBe(202);

    // Duplicate submissions stay idempotent even when the slot is taken.
    expect((await postRun(server, first)).status).toBe(202);

    const rejected = await postRun(server, second);
    expect(rejected.status).toBe(429);
    const error = (await rejected.json()) as { error: { code: string; message: string } };
    expect(error.error.code).toBe("capacity_exceeded");
    expect(error.error.message).toEqual(expect.any(String));
    expect(server.runs.has(second.runId)).toBe(false);

    const listResponse = await fetch(`${server.baseUrl}/v1/runs`, { headers: authHeaders() });
    const list = (await listResponse.json()) as { runs: Array<{ runId: string }> };
    expect(list.runs.map((run) => run.runId)).toEqual([first.runId]);

    expect((await cancelRun(server, first.runId)).status).toBe(202);
    await waitForRunStatus(server, first.runId, ["cancelled"]);

    const third = buildRunSpec({ runId: "capacity-third" });
    expect((await postRun(server, third)).status).toBe(202);
    await cancelRun(server, third.runId);
    await waitForRunStatus(server, third.runId, ["cancelled"]);
  });
});
