import { TextDecoder } from "node:util";
import {
  createModels,
  fauxAssistantMessage,
  fauxProvider,
  type Message,
  type SimpleStreamOptions,
  type TranscriptContext,
} from "@earendil-works/pi-ai";
import { afterEach, describe, expect, it } from "vitest";
import { JSON_ONLY_INSTRUCTION } from "../src/completions/executor.js";
import type { RuntimeModelProvider } from "../src/providers/models.js";
import {
  authHeaders,
  delay,
  readSseEvents,
  startTestServer,
  type TestServer,
} from "./helpers.js";

interface RawSseEvent {
  frame: string;
  data: Record<string, unknown>;
}

interface SseReadState {
  buffer: string;
  decoder: TextDecoder;
}

const VALID_MESSAGES = [
  { role: "system", content: "base system" },
  { role: "user", content: "hello" },
];

const INVALID_COMPLETION_BODIES: Array<[string, unknown]> = [
  ["missing messages", {}],
  ["empty messages", { messages: [] }],
  ["messages not an array", { messages: "hello" }],
  ["message not an object", { messages: [null] }],
  ["unknown role", { messages: [{ role: "tool", content: "hello" }] }],
  ["empty content", { messages: [{ role: "user", content: "" }] }],
  ["blank content", { messages: [{ role: "user", content: "   " }] }],
  ["non-string content", { messages: [{ role: "user", content: 1 }] }],
  ["temperature below 0", { messages: VALID_MESSAGES, temperature: -0.1 }],
  ["temperature above 2", { messages: VALID_MESSAGES, temperature: 2.1 }],
  ["temperature not a number", { messages: VALID_MESSAGES, temperature: "0.3" }],
  ["temperature null", { messages: VALID_MESSAGES, temperature: null }],
  ["maxTokens zero", { messages: VALID_MESSAGES, maxTokens: 0 }],
  ["maxTokens negative", { messages: VALID_MESSAGES, maxTokens: -1 }],
  ["maxTokens fractional", { messages: VALID_MESSAGES, maxTokens: 1.5 }],
  ["maxTokens not a number", { messages: VALID_MESSAGES, maxTokens: "10" }],
  ["unknown responseFormat", { messages: VALID_MESSAGES, responseFormat: "xml" }],
  ["null responseFormat", { messages: VALID_MESSAGES, responseFormat: null }],
];

describe("POST /v1/completions", () => {
  let server: TestServer | undefined;

  afterEach(async () => {
    await server?.close();
    server = undefined;
  });

  it("returns provider text, finishReason, and usage for a non-streaming request", async () => {
    server = await startTestServer();
    let capturedContext: TranscriptContext | undefined;
    server.provider.faux!.setResponses([
      (context) => {
        capturedContext = context;
        return fauxAssistantMessage("final answer");
      },
    ]);

    const response = await postCompletion(server, {
      messages: [
        { role: "system", content: "base system" },
        { role: "user", content: "hello" },
        { role: "assistant", content: "previous answer" },
        { role: "user", content: "again" },
      ],
    });

    expect(response.status).toBe(200);
    const body = (await response.json()) as {
      text: string;
      finishReason: string;
      usage: { inputTokens: number; outputTokens: number };
    };
    expect(body.text).toBe("final answer");
    expect(body.finishReason).toBe("stop");
    expect(typeof body.usage.inputTokens).toBe("number");
    expect(typeof body.usage.outputTokens).toBe("number");

    expect(capturedContext?.messages.map((message) => message.role)).toEqual([
      "system",
      "user",
      "assistant",
      "user",
    ]);
    expect(capturedContext?.messages.map(messageText)).toEqual([
      "base system",
      "hello",
      "previous answer",
      "again",
    ]);
  });

  it("forwards temperature and maxTokens to the provider", async () => {
    server = await startTestServer();
    let capturedOptions: SimpleStreamOptions | undefined;
    server.provider.faux!.setResponses([
      (_context, options) => {
        capturedOptions = options;
        return fauxAssistantMessage("ok");
      },
    ]);

    const response = await postCompletion(server, {
      messages: VALID_MESSAGES,
      temperature: 0.3,
      maxTokens: 2048,
    });

    expect(response.status).toBe(200);
    expect(capturedOptions?.temperature).toBe(0.3);
    expect(capturedOptions?.maxTokens).toBe(2048);
  });

  it("returns the provider finishReason unchanged", async () => {
    server = await startTestServer();
    server.provider.faux!.setResponses([
      fauxAssistantMessage("truncated answer", { stopReason: "length" }),
    ]);

    const response = await postCompletion(server, { messages: VALID_MESSAGES });

    expect(response.status).toBe(200);
    const body = (await response.json()) as { finishReason: string };
    expect(body.finishReason).toBe("length");
  });

  it("appends a JSON-only instruction for responseFormat json and returns raw text", async () => {
    server = await startTestServer();
    let capturedContext: TranscriptContext | undefined;
    server.provider.faux!.setResponses([
      (context) => {
        capturedContext = context;
        return fauxAssistantMessage("not valid json");
      },
    ]);

    const response = await postCompletion(server, {
      messages: VALID_MESSAGES,
      responseFormat: "json",
    });

    expect(response.status).toBe(200);
    expect(((await response.json()) as { text: string }).text).toBe("not valid json");
    const systemMessage = capturedContext?.messages.find((message) => message.role === "system");
    expect(systemMessage && messageText(systemMessage)).toBe(
      `base system\n\n${JSON_ONLY_INSTRUCTION}`,
    );
  });

  it("prepends a system instruction for JSON mode when the request has no system message", async () => {
    server = await startTestServer();
    let capturedContext: TranscriptContext | undefined;
    server.provider.faux!.setResponses([
      (context) => {
        capturedContext = context;
        return fauxAssistantMessage("{}");
      },
    ]);

    const response = await postCompletion(server, {
      messages: [{ role: "user", content: "hello" }],
      responseFormat: "json",
    });

    expect(response.status).toBe(200);
    expect(capturedContext?.messages[0]).toMatchObject({
      role: "system",
      content: JSON_ONLY_INSTRUCTION,
    });
  });

  it.each(INVALID_COMPLETION_BODIES)("rejects invalid request: %s", async (_name, body) => {
    server = await startTestServer();

    const response = await postCompletion(server, body);

    expect(response.status).toBe(400);
    const payload = (await response.json()) as { error: { code: string; message: string } };
    expect(payload.error.code).toBe("invalid_completion_request");
    expect(payload.error.message.length).toBeGreaterThan(0);
  });

  it("maps provider failures to a 502 without leaking prompt or provider details", async () => {
    server = await startTestServer();
    server.provider.faux!.setResponses([
      () => {
        throw new Error("sk-secret provider prompt detail");
      },
    ]);

    const response = await postCompletion(server, {
      messages: [{ role: "user", content: "private prompt text" }],
    });

    expect(response.status).toBe(502);
    const raw = await response.text();
    expect(JSON.parse(raw)).toEqual({
      error: { code: "provider_error", message: "provider request failed" },
    });
    expect(raw).not.toContain("sk-secret");
    expect(raw).not.toContain("private prompt text");
  });

  it("requires a bearer token", async () => {
    server = await startTestServer();

    const response = await fetch(`${server.baseUrl}/v1/completions`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ messages: VALID_MESSAGES }),
    });

    expect(response.status).toBe(401);
    expect(await response.json()).toEqual({
      error: { code: "unauthorized", message: "missing or invalid bearer token" },
    });
  });

  it("rejects non-POST methods", async () => {
    server = await startTestServer();

    const response = await fetch(`${server.baseUrl}/v1/completions`, {
      headers: authHeaders(),
    });

    expect(response.status).toBe(405);
    expect(((await response.json()) as { error: { code: string } }).error.code).toBe(
      "method_not_allowed",
    );
  });
});

describe("POST /v1/completions/stream", () => {
  let server: TestServer | undefined;

  afterEach(async () => {
    await server?.close();
    server = undefined;
  });

  it("streams ordered text deltas followed by exactly one done frame", async () => {
    const provider = createDeterministicFauxProvider();
    server = await startTestServer({ provider });
    provider.faux!.setResponses([fauxAssistantMessage("abcdefghijkl")]);

    const response = await postCompletionStream(server, { messages: VALID_MESSAGES });

    expect(response.status).toBe(200);
    expect(response.headers.get("content-type")).toContain("text/event-stream");
    const events = await readSseEvents(response, {
      until: (event) => event.frame === "done",
    });

    expect(events.map((event) => event.frame)).toEqual(["delta", "delta", "delta", "done"]);
    const deltaTexts = events
      .filter((event) => event.frame === "delta")
      .map((event) => String(event.data.text));
    expect(deltaTexts).toEqual(["abcd", "efgh", "ijkl"]);
    expect(deltaTexts.join("")).toBe("abcdefghijkl");

    const doneEvents = events.filter((event) => event.frame === "done");
    expect(doneEvents).toHaveLength(1);
    expect(doneEvents[0]?.data).toMatchObject({ finishReason: "stop" });
    expect(doneEvents[0]?.data.usage).toMatchObject({
      inputTokens: expect.any(Number),
      outputTokens: expect.any(Number),
    });
    expect(events.some((event) => event.frame === "error")).toBe(false);
  });

  it("rejects responseFormat json on the streaming endpoint", async () => {
    server = await startTestServer();

    const response = await postCompletionStream(server, {
      messages: VALID_MESSAGES,
      responseFormat: "json",
    });

    expect(response.status).toBe(400);
    const payload = (await response.json()) as { error: { code: string; message: string } };
    expect(payload.error.code).toBe("invalid_completion_request");
    expect(payload.error.message).toContain("text");
  });

  it("emits a single provider_error event and no done frame when the provider fails", async () => {
    server = await startTestServer();
    server.provider.faux!.setResponses([
      () => {
        throw new Error("sk-secret stream provider failure");
      },
    ]);

    const response = await postCompletionStream(server, { messages: VALID_MESSAGES });

    expect(response.status).toBe(200);
    const events = await readSseEvents(response, {
      until: (event) => event.frame === "error",
    });

    expect(events.map((event) => event.frame)).toEqual(["error"]);
    expect(events.filter((event) => event.frame === "error")).toHaveLength(1);
    expect(events[0]?.data).toEqual({
      code: "provider_error",
      message: "provider request failed",
    });
    expect(JSON.stringify(events)).not.toContain("sk-secret");
  });

  it("aborts the provider request when the client disconnects and stops sending events", async () => {
    const provider = createDeterministicFauxProvider(25);
    let providerSignal: AbortSignal | undefined;
    provider.faux!.setResponses([
      (_context, options) => {
        providerSignal = options?.signal;
        return fauxAssistantMessage("abcdefghijkl");
      },
    ]);
    server = await startTestServer({ provider });

    const clientAbort = new AbortController();
    const response = await fetch(`${server.baseUrl}/v1/completions/stream`, {
      method: "POST",
      headers: authHeaders(),
      body: JSON.stringify({ messages: VALID_MESSAGES }),
      signal: clientAbort.signal,
    });
    expect(response.status).toBe(200);

    const reader = response.body!.getReader();
    const state: SseReadState = { buffer: "", decoder: new TextDecoder() };
    const first = await readNextSseEvent(reader, state);
    expect(first?.frame).toBe("delta");
    expect(providerSignal?.aborted).toBe(false);

    clientAbort.abort();
    await waitUntil(() => providerSignal?.aborted === true, 2_000);

    const rest: RawSseEvent[] = [];
    try {
      while (true) {
        const event = await readNextSseEvent(reader, state);
        if (!event) {
          break;
        }
        rest.push(event);
      }
    } catch {
      // The client-side abort surfaces as a reader error.
    } finally {
      reader.releaseLock();
    }

    expect(providerSignal?.aborted).toBe(true);
    expect(rest.some((event) => event.frame === "done" || event.frame === "error")).toBe(false);
  });
});

function postCompletion(server: TestServer, body: unknown): Promise<Response> {
  return fetch(`${server.baseUrl}/v1/completions`, {
    method: "POST",
    headers: authHeaders(),
    body: JSON.stringify(body),
  });
}

function postCompletionStream(server: TestServer, body: unknown): Promise<Response> {
  return fetch(`${server.baseUrl}/v1/completions/stream`, {
    method: "POST",
    headers: authHeaders(),
    body: JSON.stringify(body),
  });
}

function createDeterministicFauxProvider(tokensPerSecond?: number): RuntimeModelProvider {
  const faux = fauxProvider({
    provider: "runtime-faux-completions",
    api: "faux",
    models: [{ id: "runtime-faux-completions-model" }],
    tokenSize: { min: 1, max: 1 },
    ...(tokensPerSecond === undefined ? {} : { tokensPerSecond }),
  });
  const models = createModels();
  models.setProvider(faux.provider);
  return {
    kind: "faux",
    models,
    model: faux.getModel(),
    faux,
  };
}

function messageText(message: Message): string {
  if (typeof message.content === "string") {
    return message.content;
  }
  return message.content
    .map((block) => (block.type === "text" ? block.text : ""))
    .join("");
}

async function readNextSseEvent(
  reader: ReadableStreamDefaultReader<Uint8Array>,
  state: SseReadState,
): Promise<RawSseEvent | undefined> {
  while (true) {
    const boundary = state.buffer.indexOf("\n\n");
    if (boundary !== -1) {
      const rawFrame = state.buffer.slice(0, boundary);
      state.buffer = state.buffer.slice(boundary + 2);
      return parseRawSseFrame(rawFrame);
    }

    const result = await reader.read();
    if (result.done) {
      return undefined;
    }
    state.buffer += state.decoder.decode(result.value, { stream: true });
  }
}

function parseRawSseFrame(rawFrame: string): RawSseEvent {
  let frame = "";
  const dataLines: string[] = [];
  for (const line of rawFrame.split("\n")) {
    if (line.startsWith("event:")) {
      frame = line.slice("event:".length).trim();
    } else if (line.startsWith("data:")) {
      dataLines.push(line.slice("data:".length).trimStart());
    }
  }
  return {
    frame,
    data: JSON.parse(dataLines.join("\n")) as Record<string, unknown>,
  };
}

async function waitUntil(predicate: () => boolean, timeoutMs: number): Promise<void> {
  const deadline = Date.now() + timeoutMs;
  while (!predicate()) {
    if (Date.now() >= deadline) {
      throw new Error(`condition was not met within ${timeoutMs}ms`);
    }
    await delay(10);
  }
}
