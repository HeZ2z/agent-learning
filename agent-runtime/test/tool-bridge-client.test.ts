import { afterEach, describe, expect, it, vi } from "vitest";
import {
  ToolBridgeError,
  createToolBridgeClient,
  type ToolBridgeClient,
  type ToolBridgeClientOptions,
} from "../src/tools/bridge-client.js";
import {
  respondJson,
  startMockToolServer,
  type MockToolServer,
} from "./tool-bridge-helpers.js";

const RUN_ID = "run-bridge-1";
const RUN_TOKEN = "run-token-secret";
const PROFILE_ID = "00000000-0000-4000-8000-000000000001";

describe("backend tool bridge client", () => {
  let server: MockToolServer | undefined;

  afterEach(async () => {
    await server?.close();
    server = undefined;
  });

  function createClient(
    baseUrl: string,
    overrides: Partial<ToolBridgeClientOptions> = {},
  ): ToolBridgeClient {
    return createToolBridgeClient({
      baseUrl,
      runId: RUN_ID,
      runToken: RUN_TOKEN,
      timeoutMs: 1_000,
      ...overrides,
    });
  }

  it("forwards method, path, run-scoped headers, and body", async () => {
    server = await startMockToolServer({
      handler: (_request, response) => {
        respondJson(response, 200, {
          ok: true,
          result: { citations: [{ citationId: "citation-1" }] },
        });
      },
    });
    const client = createClient(server.baseUrl);
    const args = {
      learning_path_node_id: "00000000-0000-4000-8000-000000000002",
      query_text: "quick sort",
      top_k: 3,
      allow_one_hop: false,
    };

    const result = await client.callTool("vector_retrieval_tool", args);

    expect(result).toEqual({ citations: [{ citationId: "citation-1" }] });
    expect(server.requests).toHaveLength(1);
    const request = server.requests[0];
    expect(request).toBeDefined();
    expect(request?.method).toBe("POST");
    expect(request?.path).toBe("/internal/agent-tools/vector_retrieval_tool");
    expect(request?.headers["content-type"]).toBe("application/json");
    expect(request?.headers["x-agent-run-id"]).toBe(RUN_ID);
    expect(request?.headers["x-agent-run-token"]).toBe(RUN_TOKEN);
    expect(request?.body).toEqual({ runId: RUN_ID, args });
  });

  it("URL-encodes the tool name in the path", async () => {
    server = await startMockToolServer();
    const client = createClient(server.baseUrl);

    await client.callTool("tool/with space", { value: 1 });

    expect(server.requests[0]?.path).toBe(
      "/internal/agent-tools/tool%2Fwith%20space",
    );
  });

  it("maps an { ok: false } response to a structured ToolBridgeError", async () => {
    server = await startMockToolServer({
      handler: (_request, response) => {
        respondJson(response, 200, {
          ok: false,
          error: { code: "session_not_found", message: "learning session not found" },
        });
      },
    });
    const client = createClient(server.baseUrl);

    const error = await bridgeError(
      client.callTool("read_learning_session", {
        learning_session_id: "00000000-0000-4000-8000-000000000003",
      }),
    );

    expect(error).toMatchObject({
      name: "ToolBridgeError",
      code: "session_not_found",
      message: "learning session not found",
      toolName: "read_learning_session",
      status: 200,
      retryable: false,
    });
  });

  it.each([
    [401, "unauthorized"],
    [403, "forbidden"],
  ] as const)("maps %i to a non-retryable auth error", async (status, code) => {
    server = await startMockToolServer({
      handler: (_request, response) => {
        respondJson(response, status, {
          ok: false,
          error: { code: "not_used", message: "not used" },
        });
      },
    });
    const client = createClient(server.baseUrl);

    const error = await bridgeError(
      client.callTool("read_student_profile", { profile_id: PROFILE_ID }),
    );

    expect(error).toMatchObject({ code, status, retryable: false, toolName: "read_student_profile" });
    expect(error.message).not.toContain(RUN_TOKEN);
    expect(error.message).not.toContain(PROFILE_ID);
    expect(error.stack ?? "").not.toContain(RUN_TOKEN);
  });

  it("maps 404 to an unknown tool error", async () => {
    server = await startMockToolServer({
      handler: (_request, response) => {
        respondJson(response, 404, { error: { code: "not_found", message: "not found" } });
      },
    });
    const client = createClient(server.baseUrl);

    const error = await bridgeError(
      client.callTool("read_learning_path_node", {
        node_id: "00000000-0000-4000-8000-000000000004",
      }),
    );

    expect(error).toMatchObject({
      code: "tool_not_found",
      status: 404,
      retryable: false,
      toolName: "read_learning_path_node",
    });
    expect(error.message).toContain("read_learning_path_node");
  });

  it("maps 5xx responses to a retryable error with the status code", async () => {
    server = await startMockToolServer({
      handler: (_request, response) => {
        respondJson(response, 503, {
          ok: false,
          error: { code: "unavailable", message: "backend down" },
        });
      },
    });
    const client = createClient(server.baseUrl);

    const error = await bridgeError(
      client.callTool("read_resource_studio_context", {
        learning_session_id: "00000000-0000-4000-8000-000000000005",
        learning_path_node_id: "00000000-0000-4000-8000-000000000006",
      }),
    );

    expect(error).toMatchObject({
      code: "backend_error",
      status: 503,
      retryable: true,
      toolName: "read_resource_studio_context",
    });
    expect(error.message).toContain("503");
    expect(error.message).not.toContain(RUN_TOKEN);
  });

  it("maps network failures to a retryable error", async () => {
    const fetchImpl: typeof fetch = async () => {
      throw new TypeError("fetch failed");
    };
    const client = createToolBridgeClient({
      baseUrl: "http://127.0.0.1:1",
      runId: RUN_ID,
      runToken: RUN_TOKEN,
      fetchImpl,
    });

    const error = await bridgeError(
      client.callTool("read_student_profile", { profile_id: PROFILE_ID }),
    );

    expect(error).toMatchObject({
      code: "network_error",
      toolName: "read_student_profile",
      retryable: true,
      status: undefined,
    });
    expect(error.message).not.toContain(RUN_TOKEN);
    expect(error.message).not.toContain(PROFILE_ID);
  });

  it("maps malformed success responses to an invalid response error", async () => {
    server = await startMockToolServer({
      handler: (_request, response) => {
        response.writeHead(200, { "Content-Type": "application/json" });
        response.end("not-json");
      },
    });
    const client = createClient(server.baseUrl);

    const error = await bridgeError(
      client.callTool("read_learning_session", {
        learning_session_id: "00000000-0000-4000-8000-000000000007",
      }),
    );

    expect(error).toMatchObject({ code: "invalid_response", status: 200 });
  });

  it("times out slow calls and aborts the request", async () => {
    // Node's AbortSignal.timeout() uses an internal timer that fake timers
    // cannot advance, and waiting on the real clock makes this test racy: the
    // timeout could fire before the request reaches the mock server. Inject a
    // controllable timeout signal instead, then abort it only after the server
    // has observed the request. The client's timeout mapping, fetch abort, and
    // connection teardown are still exercised end to end.
    const timeout = new AbortController();
    const timeoutSpy = vi
      .spyOn(AbortSignal, "timeout")
      .mockReturnValue(timeout.signal);

    let markHandlerReady: () => void = () => {};
    const handlerReady = new Promise<void>((resolve) => {
      markHandlerReady = resolve;
    });
    let markClosed: () => void = () => {};
    const responseClosed = new Promise<void>((resolve) => {
      markClosed = resolve;
    });

    server = await startMockToolServer({
      handler: (_request, response) => {
        response.on("close", markClosed);
        markHandlerReady();
      },
    });

    let requestSignal: AbortSignal | undefined;
    const client = createClient(server.baseUrl, {
      timeoutMs: 25,
      fetchImpl: (input, init) => {
        requestSignal = init?.signal ?? undefined;
        return fetch(input, init);
      },
    });

    const call = client.callTool("read_student_profile", { profile_id: PROFILE_ID });
    const errorPromise = bridgeError(call);
    await handlerReady;
    timeout.abort();

    const error = await errorPromise;

    expect(timeoutSpy).toHaveBeenCalledWith(25);
    expect(requestSignal?.aborted).toBe(true);
    expect(server.requests).toHaveLength(1);
    expect(error).toMatchObject({
      code: "timeout",
      toolName: "read_student_profile",
      retryable: true,
    });
    expect(error.message).toContain("25ms");
    await responseClosed;
  });

  it("maps a timeout that fires while reading the response body", async () => {
    server = await startMockToolServer({
      handler: (_request, response) => {
        response.writeHead(200, { "Content-Type": "application/json" });
        response.write('{"ok":true,');
      },
    });
    const client = createClient(server.baseUrl, { timeoutMs: 25 });

    const error = await bridgeError(
      client.callTool("read_student_profile", { profile_id: PROFILE_ID }),
    );

    expect(error).toMatchObject({ code: "timeout", retryable: true });
  });

  it("propagates a caller abort as AbortError and cancels the fetch", async () => {
    let markClosed: () => void = () => {};
    const responseClosed = new Promise<void>((resolve) => {
      markClosed = resolve;
    });
    server = await startMockToolServer({
      handler: (_request, response) => {
        response.on("close", markClosed);
      },
    });
    const client = createClient(server.baseUrl);
    const controller = new AbortController();

    const call = client.callTool(
      "read_student_profile",
      { profile_id: PROFILE_ID },
      controller.signal,
    );
    await server.waitForRequest();
    controller.abort();

    await expect(call).rejects.toMatchObject({ name: "AbortError" });
    await responseClosed;
    expect(controller.signal.aborted).toBe(true);
  });

  it("rejects an already-aborted signal without sending a request", async () => {
    server = await startMockToolServer();
    const client = createClient(server.baseUrl);
    const controller = new AbortController();
    controller.abort();

    await expect(
      client.callTool("read_student_profile", { profile_id: PROFILE_ID }, controller.signal),
    ).rejects.toMatchObject({ name: "AbortError" });
    expect(server.requests).toHaveLength(0);
  });

  it("validates construction options", () => {
    expect(() =>
      createToolBridgeClient({ baseUrl: "ftp://backend:8000", runId: RUN_ID, runToken: RUN_TOKEN }),
    ).toThrow(/http/);
    expect(() =>
      createToolBridgeClient({ baseUrl: "not a url", runId: RUN_ID, runToken: RUN_TOKEN }),
    ).toThrow(/http/);
    expect(() =>
      createToolBridgeClient({ baseUrl: "http://backend:8000", runId: RUN_ID, runToken: " " }),
    ).toThrow(/runToken/);
    expect(() =>
      createToolBridgeClient({
        baseUrl: "http://backend:8000",
        runId: RUN_ID,
        runToken: RUN_TOKEN,
        timeoutMs: 0,
      }),
    ).toThrow(/timeoutMs/);
  });
});

async function bridgeError(promise: Promise<unknown>): Promise<ToolBridgeError> {
  try {
    await promise;
  } catch (error) {
    if (error instanceof ToolBridgeError) {
      return error;
    }
    throw error;
  }
  throw new Error("expected the tool bridge call to reject");
}
