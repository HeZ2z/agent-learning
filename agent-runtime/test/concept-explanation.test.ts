import { fauxAssistantMessage } from "@earendil-works/pi-ai";
import { afterEach, describe, expect, it } from "vitest";
import { CONCEPT_EXPLANATION_ACTION } from "../src/actions/index.js";
import {
  createRuntimeProvider,
  type RuntimeModelProvider,
} from "../src/providers/models.js";
import type { RunSpec } from "../src/runs/spec.js";
import {
  buildRunSpec,
  cancelRun,
  eventPayload,
  getRunEvents,
  postRun,
  readSseEvents,
  startTestServer,
  waitForRunStatus,
  type ParsedSseEvent,
  type TestServer,
} from "./helpers.js";
import {
  respondJson,
  startMockToolServer,
  type MockToolServer,
} from "./tool-bridge-helpers.js";

const SESSION_ID = "11111111-1111-4111-8111-111111111111";
const NODE_ID = "22222222-2222-4222-8222-222222222222";
const SOURCE_MESSAGE_ID = "33333333-3333-4333-8333-333333333333";
const VERSION_ID = "44444444-4444-4444-8444-444444444444";
const RUN_TOKEN = "run-scoped-token";
const PROMPT = "解释快速排序的时间复杂度";

const RETRIEVAL_PATH = "/internal/agent-tools/vector_retrieval_tool";
const CREATE_PATH = "/internal/agent-tools/create_resource_studio_version";

const RAW_CITATION = {
  citation_id: "c1",
  source_type: "knowledge_segment",
  source_ref: "segment-1",
  knowledge_node_id: "node-ref-1",
  display_label: "快速排序",
  snippet: "快速排序采用分治策略，平均时间复杂度为 O(n log n)。",
  scope: "current_node",
  score: 0.91,
};

const STUDIO_CITATION = {
  citationId: "c1",
  sourceType: "knowledge_segment",
  sourceRef: "segment-1",
  label: "快速排序",
  snippet: "快速排序采用分治策略，平均时间复杂度为 O(n log n)。",
  locator: {
    kind: "segment",
    sourceId: "node-ref-1",
    segmentId: "segment-1",
  },
};

const VALID_OUTPUT = {
  title: "快速排序的时间复杂度",
  content: {
    title: "快速排序的时间复杂度",
    summary: "快速排序平均 O(n log n)，最坏 O(n²)。",
    explanation: "快速排序每次选择基准划分区间，平均递归深度为 O(log n)。",
    key_points: ["平均时间复杂度 O(n log n)", "最坏时间复杂度 O(n²)", "不稳定排序"],
    example: "对 [3, 1, 4, 1, 5] 以 3 为基准划分。",
    common_misconceptions: ["快速排序是稳定排序"],
    next_step: "练习基准选择对最坏复杂度的影响。",
  },
};

async function startToolBackend(): Promise<MockToolServer> {
  return startMockToolServer({
    handler: (request, response) => {
      if (request.path.startsWith("/internal/agent-runs/")) {
        respondJson(response, 200, { accepted: 1, skipped: 0 });
        return;
      }
      if (request.path === RETRIEVAL_PATH) {
        respondJson(response, 200, { ok: true, result: [RAW_CITATION] });
        return;
      }
      if (request.path === CREATE_PATH) {
        respondJson(response, 200, {
          ok: true,
          result: {
            versionId: VERSION_ID,
            type: "concept_explanation",
            title: VALID_OUTPUT.title,
          },
        });
        return;
      }
      respondJson(response, 404, {
        error: { code: "not_found", message: "unknown tool" },
      });
    },
  });
}

function buildConceptSpec(
  toolBaseUrl: string,
  overrides: Partial<RunSpec> = {},
): RunSpec {
  return buildRunSpec({
    actionType: CONCEPT_EXPLANATION_ACTION,
    allowedTools: ["vector_retrieval_tool", "create_resource_studio_version"],
    input: {
      prompt: PROMPT,
      learningSessionId: SESSION_ID,
      learningPathNodeId: NODE_ID,
    },
    toolBridge: { baseUrl: toolBaseUrl, runToken: RUN_TOKEN },
    ...overrides,
  });
}

/**
 * The mock backend also receives canonical event ingest POSTs because
 * `toolBridge` is shared with backend event reporting. Tool assertions only
 * look at the `/internal/agent-tools/*` requests.
 */
function toolRequests(server: MockToolServer): MockToolServer["requests"] {
  return server.requests.filter((request) =>
    request.path.startsWith("/internal/agent-tools/"),
  );
}

async function waitForToolRequest(server: MockToolServer, path: string): Promise<void> {
  const deadline = Date.now() + 5_000;
  while (Date.now() < deadline) {
    if (toolRequests(server).some((request) => request.path === path)) {
      return;
    }
    await new Promise((resolve) => setTimeout(resolve, 5));
  }
  throw new Error(`mock tool server did not receive ${path}`);
}

function createScriptedProvider(output: string) {
  const provider = createRuntimeProvider({ RUNTIME_PROVIDER: "faux" });
  if (!provider.faux) {
    throw new Error("expected a faux provider");
  }
  provider.faux.setResponses([fauxAssistantMessage(output)]);
  return provider;
}

/**
 * Scripts the faux response and records the user messages the agent sends.
 * The faux response factory receives the normalized transcript, so this is the
 * LLM request context without spying on provider internals.
 */
function createCapturingProvider(output: string): {
  provider: RuntimeModelProvider;
  userPayloads: string[];
} {
  const provider = createRuntimeProvider({ RUNTIME_PROVIDER: "faux" });
  if (!provider.faux) {
    throw new Error("expected a faux provider");
  }

  const userPayloads: string[] = [];
  provider.faux.setResponses([
    (context) => {
      for (const message of context.messages) {
        if (message.role === "user") {
          userPayloads.push(
            typeof message.content === "string"
              ? message.content
              : message.content
                  .map((block) => (block.type === "text" ? block.text : ""))
                  .join(""),
          );
        }
      }
      return fauxAssistantMessage(output);
    },
  ]);

  return { provider, userPayloads };
}

async function readUntil(
  server: TestServer,
  runId: string,
  terminalFrame: string,
): Promise<ParsedSseEvent[]> {
  return readSseEvents(await getRunEvents(server, runId), {
    until: (event) => event.frame === terminalFrame,
  });
}

describe("generate_concept_explanation action", () => {
  let server: TestServer | undefined;
  let toolServer: MockToolServer | undefined;

  afterEach(async () => {
    await server?.close();
    await toolServer?.close();
    server = undefined;
    toolServer = undefined;
  });

  it("retrieves citations, validates JSON, persists a version, and emits an artifact", async () => {
    toolServer = await startToolBackend();
    const provider = createScriptedProvider(JSON.stringify(VALID_OUTPUT));
    server = await startTestServer({ provider });
    const spec = buildConceptSpec(toolServer.baseUrl, {
      input: {
        prompt: PROMPT,
        learningSessionId: SESSION_ID,
        learningPathNodeId: NODE_ID,
        sourceMessageId: SOURCE_MESSAGE_ID,
      },
    });

    const response = await postRun(server, spec);
    expect(response.status).toBe(202);

    const events = await readUntil(server, spec.runId, "run_completed");
    expect(events.map((event) => event.frame)).toEqual([
      "run_started",
      "agent_step_started",
      "agent_step_completed",
      "agent_step_started",
      "agent_step_completed",
      "artifact_created",
      "run_completed",
    ]);
    expect(events.map((event) => event.frameId)).toEqual([1, 2, 3, 4, 5, 6, 7]);

    const artifact = eventPayload(events[5]);
    expect(artifact).toEqual({
      resourceStudioVersionId: VERSION_ID,
      resourceType: "concept_explanation",
      title: VALID_OUTPUT.title,
    });

    const completed = eventPayload(events[6]);
    expect(String(completed.output)).toContain(VALID_OUTPUT.title);
    expect(completed.stopReason).toBe("stop");

    const run = await waitForRunStatus(server, spec.runId, ["completed"]);
    expect(run).toMatchObject({ status: "completed", lastEventSeq: 7 });

    const toolCalls = toolRequests(toolServer);
    expect(toolCalls).toHaveLength(2);
    const [retrieval, creation] = toolCalls;
    expect(retrieval?.method).toBe("POST");
    expect(retrieval?.path).toBe(RETRIEVAL_PATH);
    expect(retrieval?.headers["x-agent-run-id"]).toBe(spec.runId);
    expect(retrieval?.headers["x-agent-run-token"]).toBe(RUN_TOKEN);
    expect(retrieval?.body).toEqual({
      runId: spec.runId,
      args: {
        learning_path_node_id: NODE_ID,
        query_text: PROMPT,
        top_k: 5,
        allow_one_hop: true,
      },
    });

    expect(creation?.method).toBe("POST");
    expect(creation?.path).toBe(CREATE_PATH);
    expect(creation?.headers["x-agent-run-id"]).toBe(spec.runId);
    expect(creation?.headers["x-agent-run-token"]).toBe(RUN_TOKEN);
    expect(creation?.body).toEqual({
      runId: spec.runId,
      args: {
        learning_session_id: SESSION_ID,
        learning_path_node_id: NODE_ID,
        title: VALID_OUTPUT.title,
        content: VALID_OUTPUT.content,
        citations: [STUDIO_CITATION],
        generation_input: {
          agentRunId: spec.runId,
          agentTaskId: spec.taskId,
          promptPreview: PROMPT,
          sourceMessageId: SOURCE_MESSAGE_ID,
          citationIds: ["c1"],
        },
      },
    });
  });

  it("uses the source message text for retrieval and generation context", async () => {
    const sourceMessageText = "我在复习快速排序：最坏情况为什么退化成 O(n²)？";
    toolServer = await startToolBackend();
    const { provider, userPayloads } = createCapturingProvider(
      JSON.stringify(VALID_OUTPUT),
    );
    server = await startTestServer({ provider });
    const spec = buildConceptSpec(toolServer.baseUrl, {
      input: {
        prompt: PROMPT,
        learningSessionId: SESSION_ID,
        learningPathNodeId: NODE_ID,
        sourceMessageText,
      },
    });

    await postRun(server, spec);
    const events = await readUntil(server, spec.runId, "run_completed");
    expect(events.at(-1)?.frame).toBe("run_completed");

    const toolCalls = toolRequests(toolServer);
    expect(toolCalls).toHaveLength(2);
    expect(toolCalls[0]?.body).toEqual({
      runId: spec.runId,
      args: {
        learning_path_node_id: NODE_ID,
        query_text: `${PROMPT}\n${sourceMessageText}`,
        top_k: 5,
        allow_one_hop: true,
      },
    });

    const retrievalArgs = (
      toolCalls[0]?.body as
        | { args?: { query_text?: unknown } }
        | undefined
    )?.args;
    const queryText = String(retrievalArgs?.query_text ?? "");
    expect(queryText).toContain(PROMPT);
    expect(queryText).toContain(sourceMessageText);

    expect(userPayloads).toHaveLength(1);
    const captured = userPayloads[0] ?? "";
    expect(captured).toContain(sourceMessageText);
    expect(JSON.parse(captured)).toMatchObject({
      studentPrompt: PROMPT,
      sourceAssistantMessage: sourceMessageText,
      citations: [STUDIO_CITATION],
    });
  });

  it("fails with validation_failed when sourceMessageText is empty", async () => {
    toolServer = await startToolBackend();
    server = await startTestServer();
    const spec = buildConceptSpec(toolServer.baseUrl, {
      input: {
        prompt: PROMPT,
        learningSessionId: SESSION_ID,
        learningPathNodeId: NODE_ID,
        sourceMessageText: "  ",
      },
    });

    await postRun(server, spec);
    const events = await readUntil(server, spec.runId, "run_failed");

    expect(eventPayload(events.at(-1))).toMatchObject({
      code: "validation_failed",
    });
    expect(String(eventPayload(events.at(-1)).message)).toContain(
      "input.sourceMessageText",
    );
    expect(toolRequests(toolServer)).toHaveLength(0);
  });

  it("fails with semantic when retrieval fails", async () => {
    toolServer = await startMockToolServer({
      handler: (request, response) => {
        if (request.path === RETRIEVAL_PATH) {
          respondJson(response, 200, {
            ok: false,
            error: {
              code: "no_trusted_citations",
              message: "no trusted learning source citations found",
            },
          });
          return;
        }
        respondJson(response, 200, { ok: true, result: {} });
      },
    });
    server = await startTestServer();
    const spec = buildConceptSpec(toolServer.baseUrl);

    await postRun(server, spec);
    const events = await readUntil(server, spec.runId, "run_failed");

    expect(events.map((event) => event.frame)).toEqual([
      "run_started",
      "agent_step_started",
      "agent_step_completed",
      "run_failed",
    ]);
    expect(eventPayload(events[2]).isError).toBe(true);
    expect(eventPayload(events[3])).toMatchObject({
      code: "semantic",
    });
    expect(String(eventPayload(events[3]).message)).toContain("vector_retrieval_tool");
    expect(toolRequests(toolServer)).toHaveLength(1);
    await waitForRunStatus(server, spec.runId, ["failed"]);
  });

  it.each([
    ["non-JSON output", "这不是 JSON"],
    [
      "forbidden content field",
      JSON.stringify({
        title: "快速排序",
        content: {
          title: "快速排序",
          summary: "摘要",
          explanation: "解释",
          key_points: ["要点"],
          quiz: [{ question: "?" }],
        },
      }),
    ],
    [
      "missing required content field",
      JSON.stringify({
        title: "快速排序",
        content: {
          title: "快速排序",
          explanation: "解释",
          key_points: ["要点"],
        },
      }),
    ],
  ])("fails with validation_failed for %s", async (_label, output) => {
    toolServer = await startToolBackend();
    const provider = createScriptedProvider(output);
    server = await startTestServer({ provider });
    const spec = buildConceptSpec(toolServer.baseUrl);

    await postRun(server, spec);
    const events = await readUntil(server, spec.runId, "run_failed");

    expect(events.at(-1)?.frame).toBe("run_failed");
    expect(eventPayload(events.at(-1))).toMatchObject({
      code: "validation_failed",
    });
    const toolCalls = toolRequests(toolServer);
    expect(toolCalls).toHaveLength(1);
    expect(toolCalls[0]?.path).toBe(RETRIEVAL_PATH);
    await waitForRunStatus(server, spec.runId, ["failed"]);
  });

  it("fails with transient when creating the resource version fails", async () => {
    toolServer = await startMockToolServer({
      handler: (request, response) => {
        if (request.path === RETRIEVAL_PATH) {
          respondJson(response, 200, { ok: true, result: [RAW_CITATION] });
          return;
        }
        respondJson(response, 200, {
          ok: false,
          error: { code: "write_failed", message: "resource studio write failed" },
        });
      },
    });
    const provider = createScriptedProvider(JSON.stringify(VALID_OUTPUT));
    server = await startTestServer({ provider });
    const spec = buildConceptSpec(toolServer.baseUrl);

    await postRun(server, spec);
    const events = await readUntil(server, spec.runId, "run_failed");

    expect(eventPayload(events.at(-1))).toMatchObject({
      code: "transient",
    });
    expect(String(eventPayload(events.at(-1)).message)).toContain(
      "create_resource_studio_version",
    );
    expect(toolRequests(toolServer).map((request) => request.path)).toEqual([
      RETRIEVAL_PATH,
      CREATE_PATH,
    ]);
    await waitForRunStatus(server, spec.runId, ["failed"]);
  });

  it("fails with validation_failed when required input is missing", async () => {
    toolServer = await startToolBackend();
    server = await startTestServer();
    const spec = buildConceptSpec(toolServer.baseUrl, {
      input: {
        prompt: PROMPT,
        learningPathNodeId: NODE_ID,
      },
    });

    await postRun(server, spec);
    const events = await readUntil(server, spec.runId, "run_failed");

    expect(eventPayload(events.at(-1))).toMatchObject({
      code: "validation_failed",
    });
    expect(toolRequests(toolServer)).toHaveLength(0);
  });

  it("cancels a run while a tool bridge call is in flight", async () => {
    let markClosed: () => void = () => {};
    const responseClosed = new Promise<void>((resolve) => {
      markClosed = resolve;
    });
    toolServer = await startMockToolServer({
      handler: (request, response) => {
        if (request.path === RETRIEVAL_PATH) {
          response.on("close", markClosed);
          // Never respond; cancellation must abort the request.
          return;
        }
        respondJson(response, 200, { ok: true, result: {} });
      },
    });
    server = await startTestServer();
    const spec = buildConceptSpec(toolServer.baseUrl);

    await postRun(server, spec);
    await waitForToolRequest(toolServer, RETRIEVAL_PATH);
    const cancelResponse = await cancelRun(server, spec.runId);
    expect(cancelResponse.status).toBe(202);

    const events = await readUntil(server, spec.runId, "run_cancelled");
    expect(events.map((event) => event.frame)).toEqual([
      "run_started",
      "agent_step_started",
      "agent_step_completed",
      "run_cancelled",
    ]);
    expect(eventPayload(events[2]).isError).toBe(true);
    expect(eventPayload(events[3])).toEqual({ reason: "cancelled_by_request" });

    await responseClosed;
    await waitForRunStatus(server, spec.runId, ["cancelled"]);
  });
});
