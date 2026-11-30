import { afterEach, describe, expect, it, vi } from "vitest";
import type { AgentTool } from "@earendil-works/pi-agent-core";
import { Type } from "typebox";
import {
  buildRunSpec,
  cancelRun,
  createTestAgent,
  delay,
  eventPayload,
  getRunEvents,
  postRun,
  readSseEvents,
  startTestServer,
  waitForRunStatus,
  type ParsedSseEvent,
  type TestServer,
  type TestToolCall,
} from "./helpers.js";

const TERMINAL_FRAMES = new Set(["run_completed", "run_failed", "run_cancelled"]);
const ISO_TIMESTAMP = /^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\.\d{3}Z$/;
const ENVELOPE_KEYS = [
  "createdAt",
  "eventType",
  "message",
  "payload",
  "runId",
  "seq",
  "status",
  "visibility",
];

/**
 * Golden assertions for every canonical stream: exact frame order, dense seq,
 * envelope shape, and exactly one terminal event at the end.
 */
function expectCanonicalStream(
  events: ParsedSseEvent[],
  expectedFrames: readonly string[],
  expectedStatuses: readonly string[],
): void {
  expect(events.map((event) => event.frame)).toEqual(expectedFrames);
  expect(events.map((event) => event.frameId)).toEqual(
    expectedFrames.map((_frame, index) => index + 1),
  );

  events.forEach((event, index) => {
    const envelope = event.data;
    expect(event.frame).toBe(envelope.eventType);
    expect(Object.keys(envelope).sort()).toEqual(ENVELOPE_KEYS);
    expect(envelope.seq).toBe(index + 1);
    expect(envelope.status).toBe(expectedStatuses[index]);
    expect(envelope.visibility).toBe("student");
    expect(typeof envelope.runId).toBe("string");
    expect(typeof envelope.message).toBe("string");
    expect(String(envelope.message).length).toBeGreaterThan(0);
    expect(typeof envelope.payload).toBe("object");
    expect(envelope.payload).not.toBeNull();
    expect(envelope.createdAt).toMatch(ISO_TIMESTAMP);
  });

  const terminals = events.filter((event) => TERMINAL_FRAMES.has(event.frame));
  expect(terminals).toHaveLength(1);
  expect(events.at(-1)?.frame).toBe(terminals[0]?.frame);
}

describe("canonical run event golden paths", () => {
  let server: TestServer | undefined;

  afterEach(async () => {
    await server?.close();
    server = undefined;
  });

  it("normal path emits run_started then a single run_completed", async () => {
    server = await startTestServer();
    const spec = buildRunSpec({
      runId: "golden-normal",
      input: { prompt: "golden normal path" },
    });

    await postRun(server, spec);
    const events = await readSseEvents(await getRunEvents(server, spec.runId), {
      until: (event) => event.frame === "run_completed",
    });

    expectCanonicalStream(events, ["run_started", "run_completed"], ["running", "completed"]);
    expect(events[0]?.data).toMatchObject({
      eventType: "run_started",
      runId: spec.runId,
      message: "已开始处理",
    });
    expect(events[1]?.data.payload).toMatchObject({
      output: "[test] golden normal path",
      stopReason: "stop",
    });

    const run = await waitForRunStatus(server, spec.runId, ["completed"]);
    expect(run).toMatchObject({ status: "completed", lastEventSeq: 2 });
  });

  it("tool path emits step started before step completed", async () => {
    const parameters = Type.Object({
      query: Type.String({ description: "Lookup query" }),
    });
    const lookupTool: AgentTool<typeof parameters> = {
      name: "lookup_tool",
      label: "Lookup",
      description: "Look up a data-structures fact",
      parameters,
      execute: async (_toolCallId, params) => ({
        content: [{ type: "text", text: `lookup:${params.query}` }],
        details: { query: params.query },
      }),
    };
    const toolCall: TestToolCall = {
      tool: lookupTool,
      args: { query: "quick sort" },
    };

    server = await startTestServer({
      createAgent: (spec) =>
        createTestAgent(spec, {
          toolCall,
          output: () => "tool path completed",
        }),
    });
    const spec = buildRunSpec({ runId: "golden-tool" });

    await postRun(server, spec);
    const events = await readSseEvents(await getRunEvents(server, spec.runId), {
      until: (event) => event.frame === "run_completed",
    });

    expectCanonicalStream(
      events,
      ["run_started", "agent_step_started", "agent_step_completed", "run_completed"],
      ["running", "running", "running", "completed"],
    );

    const stepStarted = events[1]?.data;
    expect(stepStarted).toMatchObject({
      eventType: "agent_step_started",
      message: "正在执行：lookup_tool",
    });
    const stepStartedPayload = eventPayload(events[1]);
    expect(stepStartedPayload).toMatchObject({ toolName: "lookup_tool" });
    expect(typeof stepStartedPayload.toolCallId).toBe("string");

    const stepCompleted = events[2]?.data;
    expect(stepCompleted).toMatchObject({
      eventType: "agent_step_completed",
      message: "已完成：lookup_tool",
    });
    expect(eventPayload(events[2])).toMatchObject({
      toolName: "lookup_tool",
      isError: false,
      toolCallId: stepStartedPayload.toolCallId,
    });
    expect(eventPayload(events[3])).toMatchObject({
      output: "tool path completed",
      stopReason: "stop",
    });
  });

  it("cancel path emits run_started then a single run_cancelled", async () => {
    server = await startTestServer({
      createAgent: (spec) => createTestAgent(spec, { delayMs: 1_000 }),
    });
    const spec = buildRunSpec({ runId: "golden-cancel" });

    await postRun(server, spec);
    await delay(30);
    const response = await cancelRun(server, spec.runId);
    expect(response.status).toBe(202);

    const events = await readSseEvents(await getRunEvents(server, spec.runId), {
      until: (event) => event.frame === "run_cancelled",
    });

    expectCanonicalStream(events, ["run_started", "run_cancelled"], ["running", "cancelled"]);
    expect(events[1]?.data).toMatchObject({
      eventType: "run_cancelled",
      message: "已取消处理",
    });
    expect(events[1]?.data.payload).toEqual({ reason: "cancelled_by_request" });

    const run = await waitForRunStatus(server, spec.runId, ["cancelled"]);
    expect(run).toMatchObject({ status: "cancelled", lastEventSeq: 2 });
  });

  it("failure path emits run_started then a single run_failed", async () => {
    server = await startTestServer({
      createAgent: (spec) => {
        const agent = createTestAgent(spec);
        vi.spyOn(agent, "prompt").mockRejectedValue(new Error("injected failure"));
        return agent;
      },
    });
    const spec = buildRunSpec({ runId: "golden-failure" });

    await postRun(server, spec);
    const events = await readSseEvents(await getRunEvents(server, spec.runId), {
      until: (event) => event.frame === "run_failed",
    });

    expectCanonicalStream(events, ["run_started", "run_failed"], ["running", "failed"]);
    expect(events[1]?.data).toMatchObject({
      eventType: "run_failed",
      message: "处理失败",
    });
    expect(events[1]?.data.payload).toEqual({
      code: "execution_error",
      message: "injected failure",
    });
  });

  it("artifact context path emits artifact_created before run_completed", async () => {
    const artifact = { kind: "learning_page", title: "快速排序" };
    server = await startTestServer({
      createAgent: (spec, context) => {
        context.emitArtifact(artifact);
        return createTestAgent(spec);
      },
    });
    const spec = buildRunSpec({ runId: "golden-artifact" });

    await postRun(server, spec);
    const events = await readSseEvents(await getRunEvents(server, spec.runId), {
      until: (event) => event.frame === "run_completed",
    });

    expectCanonicalStream(
      events,
      ["run_started", "artifact_created", "run_completed"],
      ["running", "running", "completed"],
    );
    expect(events[1]?.data).toMatchObject({
      eventType: "artifact_created",
      message: "已生成学习产物",
    });
    expect(events[1]?.data.payload).toEqual(artifact);
  });
});
