import { afterEach, describe, expect, it, vi } from "vitest";
import {
  buildRunSpec,
  createTestAgent,
  delay,
  postRun,
  startTestServer,
  waitForRunStatus,
  type TestServer,
} from "./helpers.js";

describe("POST /v1/runs", () => {
  let server: TestServer | undefined;

  afterEach(async () => {
    await server?.close();
    server = undefined;
  });

  it("accepts a run and completes it with the faux provider", async () => {
    server = await startTestServer();
    const spec = buildRunSpec({ input: { prompt: "complete this run" } });

    const response = await postRun(server, spec);

    expect(response.status).toBe(202);
    expect(await response.json()).toEqual({ accepted: true });

    const run = await waitForRunStatus(server, spec.runId, ["completed"]);
    expect(run).toMatchObject({
      runId: spec.runId,
      taskId: spec.taskId,
      actionType: spec.actionType,
      status: "completed",
      lastEventSeq: 2,
    });
  });

  it("is idempotent for a repeated runId", async () => {
    let agentCreations = 0;
    server = await startTestServer({
      createAgent: (spec) => {
        agentCreations += 1;
        return createTestAgent(spec);
      },
    });
    const spec = buildRunSpec({ runId: "idempotent-run" });

    const first = await postRun(server, spec);
    const second = await postRun(server, spec);

    expect(first.status).toBe(202);
    expect(second.status).toBe(202);
    expect(await second.json()).toEqual({ accepted: true });
    await waitForRunStatus(server, spec.runId, ["completed"]);
    expect(agentCreations).toBe(1);

    const listResponse = await fetch(`${server.baseUrl}/v1/runs`, {
      headers: { Authorization: "Bearer test-token" },
    });
    const body = (await listResponse.json()) as { runs: unknown[] };
    expect(body.runs).toHaveLength(1);
  });

  it.each([
    [
      "missing runId",
      { taskId: "t", actionType: "a", capabilitySet: "learning_page_resource_artifact", input: { prompt: "p" } },
    ],
    [
      "empty prompt",
      { runId: "r", taskId: "t", actionType: "a", capabilitySet: "learning_page_resource_artifact", input: { prompt: "" } },
    ],
    [
      "missing capabilitySet",
      { runId: "r", taskId: "t", actionType: "a", input: { prompt: "p" } },
    ],
    [
      "empty capabilitySet",
      { runId: "r", taskId: "t", actionType: "a", capabilitySet: "", input: { prompt: "p" } },
    ],
    [
      "non-string capabilitySet",
      { runId: "r", taskId: "t", actionType: "a", capabilitySet: ["learning_page_resource_artifact"], input: { prompt: "p" } },
    ],
    [
      "non-array allowedTools",
      { runId: "r", taskId: "t", actionType: "a", capabilitySet: "learning_page_resource_artifact", allowedTools: "vector_retrieval_tool", input: { prompt: "p" } },
    ],
    [
      "non-string allowedTools entry",
      { runId: "r", taskId: "t", actionType: "a", capabilitySet: "learning_page_resource_artifact", allowedTools: ["vector_retrieval_tool", 1], input: { prompt: "p" } },
    ],
    [
      "empty allowedTools entry",
      { runId: "r", taskId: "t", actionType: "a", capabilitySet: "learning_page_resource_artifact", allowedTools: [""], input: { prompt: "p" } },
    ],
    [
      "array context",
      { runId: "r", taskId: "t", actionType: "a", capabilitySet: "learning_page_resource_artifact", input: { prompt: "p" }, context: [] },
    ],
  ])("rejects an invalid run spec: %s", async (_label, spec) => {
    server = await startTestServer();

    const response = await fetch(`${server.baseUrl}/v1/runs`, {
      method: "POST",
      headers: { Authorization: "Bearer test-token", "Content-Type": "application/json" },
      body: JSON.stringify(spec),
    });

    expect(response.status).toBe(400);
    const body = (await response.json()) as { error: { code: string } };
    expect(body.error.code).toBe("invalid_run_spec");
  });

  it("rejects malformed JSON", async () => {
    server = await startTestServer();

    const response = await fetch(`${server.baseUrl}/v1/runs`, {
      method: "POST",
      headers: { Authorization: "Bearer test-token", "Content-Type": "application/json" },
      body: "{not json",
    });

    expect(response.status).toBe(400);
    const body = (await response.json()) as { error: { code: string } };
    expect(body.error.code).toBe("invalid_json");
  });

  it("reports run_failed when the agent prompt rejects", async () => {
    server = await startTestServer({
      createAgent: (spec) => {
        const agent = createTestAgent(spec);
        vi.spyOn(agent, "prompt").mockRejectedValue(new Error("agent exploded"));
        return agent;
      },
    });
    const spec = buildRunSpec({ runId: "failing-run" });

    await postRun(server, spec);

    const run = await waitForRunStatus(server, spec.runId, ["failed"]);
    expect(run.status).toBe("failed");
  });

  it("rejects bodies larger than the configured limit", async () => {
    server = await startTestServer({ bodyLimitBytes: 32 });

    const response = await fetch(`${server.baseUrl}/v1/runs`, {
      method: "POST",
      headers: { Authorization: "Bearer test-token", "Content-Type": "application/json" },
      body: JSON.stringify({ runId: "x", input: { prompt: "a".repeat(100) } }),
    });

    expect(response.status).toBe(413);
    const body = (await response.json()) as { error: { code: string } };
    expect(body.error.code).toBe("payload_too_large");
  });

  it("keeps an accepted run running before completion", async () => {
    server = await startTestServer({ delayMs: 150 });
    const spec = buildRunSpec({ runId: "slow-run" });

    await postRun(server, spec);
    await delay(20);

    const run = await waitForRunStatus(server, spec.runId, ["running", "cancelling"]);
    expect(run.status).toBe("running");
  });
});
