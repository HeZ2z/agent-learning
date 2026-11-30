import { afterEach, describe, expect, it } from "vitest";
import { parseRunSpec } from "../src/runs/spec.js";
import {
  buildRunSpec,
  getRunEvents,
  postRun,
  postRunBody,
  readSseEvents,
  startTestServer,
  waitForRunStatus,
  type TestServer,
} from "./helpers.js";

describe("run spec toolBridge", () => {
  let server: TestServer | undefined;

  afterEach(async () => {
    await server?.close();
    server = undefined;
  });

  it("stays optional so bootstrap runs keep working", () => {
    const parsed = parseRunSpec(buildRunSpec());

    expect(parsed.ok).toBe(true);
    if (!parsed.ok) {
      throw new Error(parsed.message);
    }
    expect(parsed.spec).not.toHaveProperty("toolBridge");
  });

  it("accepts an http(s) base URL and a non-empty run token", () => {
    const parsed = parseRunSpec({
      ...buildRunSpec(),
      toolBridge: {
        baseUrl: " http://backend:8000/ ",
        runToken: " run-token ",
      },
    });

    expect(parsed.ok).toBe(true);
    if (!parsed.ok) {
      throw new Error(parsed.message);
    }
    expect(parsed.spec.toolBridge).toEqual({
      baseUrl: "http://backend:8000",
      runToken: " run-token ",
    });
  });

  it.each([
    ["non-object toolBridge", "http://backend:8000"],
    ["missing baseUrl", { runToken: "token" }],
    ["empty baseUrl", { baseUrl: "", runToken: "token" }],
    ["relative baseUrl", { baseUrl: "/internal", runToken: "token" }],
    ["non-http baseUrl", { baseUrl: "ftp://backend:8000", runToken: "token" }],
    ["missing runToken", { baseUrl: "http://backend:8000" }],
    ["empty runToken", { baseUrl: "http://backend:8000", runToken: "  " }],
    ["non-string runToken", { baseUrl: "http://backend:8000", runToken: 42 }],
  ])("rejects an invalid toolBridge: %s", (_label, toolBridge) => {
    const parsed = parseRunSpec({
      ...buildRunSpec(),
      toolBridge,
    });

    expect(parsed.ok).toBe(false);
    if (parsed.ok) {
      throw new Error("expected an invalid run spec");
    }
    expect(parsed.message).toContain("toolBridge");
  });

  it("accepts a run over HTTP and never exposes bridge credentials", async () => {
    server = await startTestServer({
      // This suite only checks credential exposure; skip outbound reporting so
      // the placeholder backend host is never contacted.
      runManager: { eventReporterFactory: () => undefined },
    });
    const runToken = "super-secret-run-token";
    const spec = buildRunSpec({
      runId: "run-with-tool-bridge",
      toolBridge: { baseUrl: "http://backend:8000", runToken },
    });

    const response = await postRun(server, spec);
    expect(response.status).toBe(202);

    await waitForRunStatus(server, spec.runId, ["completed"]);
    const events = await readSseEvents(await getRunEvents(server, spec.runId), {
      until: (event) => event.frame === "run_completed",
    });
    const serialized = JSON.stringify(events);
    expect(serialized).not.toContain(runToken);
    expect(serialized).not.toContain("backend:8000");
    expect(events[0]?.data.payload).not.toHaveProperty("toolBridge");
    expect(events[0]?.data.payload).not.toHaveProperty("runToken");
  });

  it("rejects an invalid toolBridge over HTTP", async () => {
    server = await startTestServer();
    const spec = {
      ...buildRunSpec({ runId: "run-invalid-tool-bridge" }),
      toolBridge: { baseUrl: "ftp://backend:8000", runToken: "token" },
    };

    const response = await postRunBody(server, spec);

    expect(response.status).toBe(400);
    const body = (await response.json()) as { error: { code: string; message: string } };
    expect(body.error.code).toBe("invalid_run_spec");
    expect(body.error.message).toContain("toolBridge.baseUrl");
  });
});
