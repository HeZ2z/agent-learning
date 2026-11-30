import { afterEach, describe, expect, it, vi } from "vitest";
import {
  cancelRun,
  createTestAgent,
  delay,
  eventPayload,
  getRunEvents,
  postRun,
  postRunBody,
  readSseEvents,
  startTestServer,
  waitForRunStatus,
  type TestServer,
} from "./helpers.js";

const ISO_TIMESTAMP = /^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\.\d{3}Z$/;

describe("GET /v1/runs/{runId}/events", () => {
  let server: TestServer | undefined;

  afterEach(async () => {
    await server?.close();
    server = undefined;
  });

  it("streams canonical lifecycle events for a completed run", async () => {
    server = await startTestServer();
    const spec = buildSpec("sse-complete", "stream this prompt");
    await postRun(server, spec);

    const response = await getRunEvents(server, spec.runId);
    expect(response.status).toBe(200);
    expect(response.headers.get("content-type")).toContain("text/event-stream");

    const events = await readSseEvents(response, {
      until: (event) => event.frame === "run_completed",
    });

    expect(events.map((event) => event.frame)).toEqual(["run_started", "run_completed"]);
    expect(events.map((event) => event.frameId)).toEqual([1, 2]);

    const started = events[0]?.data;
    expect(started).toMatchObject({
      eventType: "run_started",
      runId: spec.runId,
      seq: 1,
      visibility: "student",
      status: "running",
      message: "已开始处理",
    });
    expect(started?.createdAt).toMatch(ISO_TIMESTAMP);
    expect(started?.payload).toEqual({
      taskId: spec.taskId,
      actionType: spec.actionType,
      capabilitySet: spec.capabilitySet,
      allowedTools: spec.allowedTools,
    });
    expect(started).not.toHaveProperty("type");
    expect(started).not.toHaveProperty("timestamp");
    expect(started).not.toHaveProperty("data");

    const completed = events[1]?.data;
    expect(completed).toMatchObject({
      eventType: "run_completed",
      runId: spec.runId,
      seq: 2,
      visibility: "student",
      status: "completed",
      message: "处理完成",
    });
    const output = eventPayload(events[1]).output;
    expect(typeof output).toBe("string");
    expect(output).toContain("stream this prompt");
  });

  it("defaults allowedTools to [] when omitted", async () => {
    server = await startTestServer();
    const spec = {
      runId: "sse-default-tools",
      taskId: "task-sse-default-tools",
      actionType: "bootstrap.echo",
      capabilitySet: "learning_page_resource_artifact",
      input: { prompt: "no tools hint" },
    };

    const response = await postRunBody(server, spec);
    expect(response.status).toBe(202);

    const events = await readSseEvents(await getRunEvents(server, spec.runId), {
      until: (event) => event.frame === "run_completed",
    });

    expect(events[0]?.data.payload).toEqual({
      taskId: spec.taskId,
      actionType: spec.actionType,
      capabilitySet: spec.capabilitySet,
      allowedTools: [],
    });
  });

  it("replays only events after Last-Event-ID", async () => {
    server = await startTestServer();
    const spec = buildSpec("sse-replay", "replay me");
    await postRun(server, spec);
    await readSseEvents(await getRunEvents(server, spec.runId), {
      until: (event) => event.frame === "run_completed",
    });

    const response = await getRunEvents(server, spec.runId, { lastEventId: "1" });
    const events = await readSseEvents(response);

    expect(events.map((event) => event.frame)).toEqual(["run_completed"]);
    expect(events[0]?.frameId).toBe(2);
    expect(events[0]?.data.seq).toBe(2);
  });

  it("replays nothing and closes when Last-Event-ID is the terminal seq", async () => {
    server = await startTestServer();
    const spec = buildSpec("sse-replay-terminal", "already finished");
    await postRun(server, spec);
    await waitForRunStatus(server, spec.runId, ["completed"]);

    const response = await getRunEvents(server, spec.runId, { lastEventId: "2" });
    const events = await readSseEvents(response);

    expect(events).toEqual([]);
  });

  it("resumes a live stream after Last-Event-ID and closes on terminal", async () => {
    server = await startTestServer({ delayMs: 400 });
    const spec = buildSpec("sse-resume", "resume me");
    await postRun(server, spec);

    const first = await readSseEvents(await getRunEvents(server, spec.runId), {
      until: (event) => event.frame === "run_started",
    });
    expect(first.map((event) => event.frame)).toEqual(["run_started"]);

    const resumed = await readSseEvents(
      await getRunEvents(server, spec.runId, { lastEventId: "1" }),
    );

    expect(resumed.map((event) => event.frame)).toEqual(["run_completed"]);
    expect(resumed[0]?.frameId).toBe(2);
  });

  it("sends heartbeats while a run is active", async () => {
    server = await startTestServer({ delayMs: 500, heartbeatIntervalMs: 25 });
    const spec = buildSpec("sse-heartbeat", "slow prompt");
    await postRun(server, spec);

    const response = await getRunEvents(server, spec.runId);
    const eventsPromise = readSseEvents(response, {
      until: (event) => event.frame === "run_cancelled",
    });

    await delay(120);
    await cancelRun(server, spec.runId);
    const events = await eventsPromise;

    const heartbeat = events.find((event) => event.frame === "heartbeat");
    expect(heartbeat).toBeDefined();
    expect(heartbeat?.frameId).toBeUndefined();
    expect(heartbeat?.data).toMatchObject({ type: "heartbeat", runId: spec.runId });
    expect(heartbeat?.data).not.toHaveProperty("seq");
    expect(events.some((event) => event.frame === "run_started")).toBe(true);
    expect(events.at(-1)?.frame).toBe("run_cancelled");
  });

  it("returns 404 for an unknown run", async () => {
    server = await startTestServer();

    const response = await getRunEvents(server, "missing-run");

    expect(response.status).toBe(404);
    const body = (await response.json()) as { error: { code: string } };
    expect(body.error.code).toBe("run_not_found");
  });

  it("streams run_failed when agent execution fails", async () => {
    server = await startTestServer({
      createAgent: (spec) => {
        const agent = createTestAgent(spec);
        vi.spyOn(agent, "prompt").mockRejectedValue(new Error("agent exploded"));
        return agent;
      },
    });
    const spec = buildSpec("sse-failed", "fail this prompt");
    await postRun(server, spec);

    const events = await readSseEvents(await getRunEvents(server, spec.runId), {
      until: (event) => event.frame === "run_failed",
    });

    expect(events.map((event) => event.frame)).toEqual(["run_started", "run_failed"]);
    expect(events[0]?.data.status).toBe("running");
    expect(events[1]?.data).toMatchObject({
      eventType: "run_failed",
      status: "failed",
      message: "处理失败",
    });
    expect(events[1]?.data.payload).toEqual({
      code: "execution_error",
      message: "agent exploded",
    });
  });

  it("closes an already-terminal stream after replaying", async () => {
    server = await startTestServer();
    const spec = buildSpec("sse-terminal", "finish fast");
    await postRun(server, spec);
    await waitForRunStatus(server, spec.runId, ["completed"]);

    const response = await getRunEvents(server, spec.runId);
    const events = await readSseEvents(response);

    expect(events.map((event) => event.frame)).toEqual(["run_started", "run_completed"]);
  });
});

function buildSpec(runId: string, prompt: string) {
  return {
    runId,
    taskId: `task-${runId}`,
    actionType: "bootstrap.echo",
    capabilitySet: "learning_page_resource_artifact",
    allowedTools: ["vector_retrieval_tool"],
    input: { prompt },
    context: { source: "sse-test" },
  };
}
