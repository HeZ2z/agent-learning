import { afterEach, describe, expect, it, vi } from "vitest";
import {
  buildRunSpec,
  cancelRun,
  createTestAgent,
  getRunEvents,
  postRun,
  readSseEvents,
  startTestServer,
  waitForRunStatus,
  type TestServer,
} from "./helpers.js";

describe("POST /v1/runs/{runId}/cancel", () => {
  let server: TestServer | undefined;

  afterEach(async () => {
    await server?.close();
    server = undefined;
  });

  it("aborts the pi agent and emits run_cancelled", async () => {
    const abortSpy = vi.fn();
    server = await startTestServer({
      createAgent: (spec) => {
        const agent = createTestAgent(spec, { delayMs: 1_000 });
        const originalAbort = agent.abort.bind(agent);
        vi.spyOn(agent, "abort").mockImplementation(() => {
          abortSpy();
          originalAbort();
        });
        return agent;
      },
    });
    const spec = buildRunSpec({ runId: "cancel-run" });
    await postRun(server, spec);

    const response = await cancelRun(server, spec.runId);

    expect(response.status).toBe(202);
    expect(await response.json()).toEqual({ accepted: true });
    expect(abortSpy).toHaveBeenCalledTimes(1);

    const events = await readSseEvents(await getRunEvents(server, spec.runId), {
      until: (event) => event.frame === "run_cancelled",
    });
    expect(events.map((event) => event.frame)).toEqual(["run_started", "run_cancelled"]);
    expect(events[1]?.data).toMatchObject({
      eventType: "run_cancelled",
      seq: 2,
      status: "cancelled",
      message: "已取消处理",
    });
    expect(events[1]?.data.payload).toEqual({ reason: "cancelled_by_request" });

    const run = await waitForRunStatus(server, spec.runId, ["cancelled"]);
    expect(run.status).toBe("cancelled");
  });

  it("returns 404 for an unknown run", async () => {
    server = await startTestServer();

    const response = await cancelRun(server, "missing-run");

    expect(response.status).toBe(404);
    const body = (await response.json()) as { error: { code: string } };
    expect(body.error.code).toBe("run_not_found");
  });

  it("accepts cancellation of an already-terminal run without changing it", async () => {
    server = await startTestServer();
    const spec = buildRunSpec({ runId: "cancel-terminal" });
    await postRun(server, spec);
    await waitForRunStatus(server, spec.runId, ["completed"]);

    const response = await cancelRun(server, spec.runId);

    expect(response.status).toBe(202);
    expect(await response.json()).toEqual({ accepted: true });
    const run = await waitForRunStatus(server, spec.runId, ["completed"]);
    expect(run.lastEventSeq).toBe(2);
  });
});
