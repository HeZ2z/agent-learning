import { afterEach, describe, expect, it } from "vitest";
import {
  authHeaders,
  buildRunSpec,
  startTestServer,
  type TestServer,
} from "./helpers.js";

describe("healthz and bearer auth", () => {
  let server: TestServer | undefined;

  afterEach(async () => {
    await server?.close();
    server = undefined;
  });

  it("serves healthz without authentication", async () => {
    server = await startTestServer();

    const response = await fetch(`${server.baseUrl}/healthz`);

    expect(response.status).toBe(200);
    expect(await response.json()).toEqual({
      status: "ok",
      version: "test-version",
    });
  });

  it("rejects /v1 routes without a bearer token", async () => {
    server = await startTestServer();

    const response = await fetch(`${server.baseUrl}/v1/runs`);

    expect(response.status).toBe(401);
    expect(await response.json()).toEqual({
      error: { code: "unauthorized", message: "missing or invalid bearer token" },
    });
  });

  it("rejects an incorrect bearer token", async () => {
    server = await startTestServer();

    const response = await fetch(`${server.baseUrl}/v1/runs`, {
      headers: authHeaders("wrong-token"),
    });

    expect(response.status).toBe(401);
  });

  it("accepts the configured bearer token", async () => {
    server = await startTestServer();

    const response = await fetch(`${server.baseUrl}/v1/runs`, {
      headers: authHeaders(),
    });

    expect(response.status).toBe(200);
    expect(await response.json()).toEqual({ runs: [] });
  });

  it("returns 404 for an unknown authenticated route", async () => {
    server = await startTestServer();

    const response = await fetch(`${server.baseUrl}/v1/unknown`, {
      headers: authHeaders(),
    });

    expect(response.status).toBe(404);
    expect(await response.json()).toEqual({
      error: { code: "not_found", message: "route not found" },
    });
  });

  it("requires auth for run events", async () => {
    server = await startTestServer();
    const spec = buildRunSpec();
    await fetch(`${server.baseUrl}/v1/runs`, {
      method: "POST",
      headers: authHeaders(),
      body: JSON.stringify(spec),
    });

    const response = await fetch(`${server.baseUrl}/v1/runs/${spec.runId}/events`);

    expect(response.status).toBe(401);
  });
});
