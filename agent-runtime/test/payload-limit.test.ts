import { afterEach, describe, expect, it } from "vitest";
import {
  buildRunSpec,
  createTestAgent,
  getRunEvents,
  postRun,
  readSseEvents,
  startTestServer,
  type TestServer,
} from "./helpers.js";

const PAYLOAD_LIMIT = 2_048;

describe("event payload limit", () => {
  let server: TestServer | undefined;

  afterEach(async () => {
    await server?.close();
    server = undefined;
  });

  it("fails the run instead of writing an oversized artifact payload", async () => {
    server = await startTestServer({
      runManager: {
        eventPayloadLimitBytes: PAYLOAD_LIMIT,
        runRetentionMs: 0,
        runRetentionMax: 0,
        sweepIntervalMs: 0,
      },
      actions: {
        "test.large_artifact": (spec, context) => {
          const agent = createTestAgent(spec);
          return {
            agent,
            execute: () => {
              context.emitArtifact({ blob: "x".repeat(4_096) });
              return Promise.resolve();
            },
          };
        },
      },
    });

    const spec = buildRunSpec({
      runId: "payload-large-artifact",
      actionType: "test.large_artifact",
    });
    expect((await postRun(server, spec)).status).toBe(202);

    const events = await readSseEvents(await getRunEvents(server, spec.runId), {
      until: (event) => event.frame === "run_failed",
    });

    expect(events.map((event) => event.frame)).toEqual(["run_started", "run_failed"]);
    expect(events[1]?.data.payload).toMatchObject({
      code: "event_payload_too_large",
      message: expect.stringContaining(String(PAYLOAD_LIMIT)),
    });
    expect(events.some((event) => event.frame === "artifact_created")).toBe(false);
  });

  it("fails the run when the terminal output exceeds the limit", async () => {
    server = await startTestServer({
      runManager: {
        eventPayloadLimitBytes: PAYLOAD_LIMIT,
        runRetentionMs: 0,
        runRetentionMax: 0,
        sweepIntervalMs: 0,
      },
      createAgent: (spec) => createTestAgent(spec, { output: () => "y".repeat(4_096) }),
    });

    const spec = buildRunSpec({ runId: "payload-large-output" });
    expect((await postRun(server, spec)).status).toBe(202);

    const events = await readSseEvents(await getRunEvents(server, spec.runId), {
      until: (event) => event.frame === "run_failed",
    });

    expect(events.map((event) => event.frame)).toEqual(["run_started", "run_failed"]);
    expect(events[1]?.data.payload).toMatchObject({
      code: "event_payload_too_large",
      message: expect.stringContaining(String(PAYLOAD_LIMIT)),
    });
    expect(events.some((event) => event.frame === "run_completed")).toBe(false);
  });
});
