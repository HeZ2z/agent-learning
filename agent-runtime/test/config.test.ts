import { describe, expect, it } from "vitest";
import { loadConfig } from "../src/config.js";

describe("loadConfig", () => {
  it("refuses to start without AGENT_RUNTIME_TOKEN", () => {
    expect(() => loadConfig({})).toThrow("AGENT_RUNTIME_TOKEN is required");
    expect(() => loadConfig({ AGENT_RUNTIME_TOKEN: "   " })).toThrow(
      "AGENT_RUNTIME_TOKEN is required",
    );
  });

  it("applies defaults for optional settings", () => {
    const config = loadConfig({ AGENT_RUNTIME_TOKEN: "secret-token" });

    expect(config).toMatchObject({
      token: "secret-token",
      host: "0.0.0.0",
      port: 8080,
      heartbeatIntervalMs: 15_000,
      maxConcurrentRuns: 20,
      runRetentionMs: 900_000,
      runRetentionMax: 200,
      shutdownGraceMs: 10_000,
      eventPayloadLimitBytes: 262_144,
      logLevel: "info",
    });
    expect(config.version).toMatch(/^\d+\.\d+\.\d+/);
  });

  it("reads overrides from the environment", () => {
    const config = loadConfig({
      AGENT_RUNTIME_TOKEN: "secret-token",
      HOST: "127.0.0.1",
      PORT: "9000",
      HEARTBEAT_INTERVAL_MS: "250",
      MAX_CONCURRENT_RUNS: "7",
      RUN_RETENTION_MS: "5000",
      RUN_RETENTION_MAX: "12",
      SHUTDOWN_GRACE_MS: "750",
      EVENT_PAYLOAD_LIMIT_BYTES: "4096",
      LOG_LEVEL: "debug",
    });

    expect(config).toMatchObject({
      host: "127.0.0.1",
      port: 9000,
      heartbeatIntervalMs: 250,
      maxConcurrentRuns: 7,
      runRetentionMs: 5000,
      runRetentionMax: 12,
      shutdownGraceMs: 750,
      eventPayloadLimitBytes: 4096,
      logLevel: "debug",
    });
  });

  it("allows disabling retention and shutdown waits with zero", () => {
    const config = loadConfig({
      AGENT_RUNTIME_TOKEN: "secret-token",
      RUN_RETENTION_MS: "0",
      RUN_RETENTION_MAX: "0",
      SHUTDOWN_GRACE_MS: "0",
    });

    expect(config).toMatchObject({
      runRetentionMs: 0,
      runRetentionMax: 0,
      shutdownGraceMs: 0,
    });
  });

  it.each([
    ["PORT", "0"],
    ["PORT", "70000"],
    ["PORT", "not-a-number"],
    ["HEARTBEAT_INTERVAL_MS", "99"],
    ["HEARTBEAT_INTERVAL_MS", "300001"],
    ["MAX_CONCURRENT_RUNS", "0"],
    ["MAX_CONCURRENT_RUNS", "10001"],
    ["RUN_RETENTION_MS", "-1"],
    ["RUN_RETENTION_MS", "86400001"],
    ["RUN_RETENTION_MAX", "-1"],
    ["RUN_RETENTION_MAX", "1000001"],
    ["SHUTDOWN_GRACE_MS", "-1"],
    ["SHUTDOWN_GRACE_MS", "300001"],
    ["EVENT_PAYLOAD_LIMIT_BYTES", "1023"],
    ["EVENT_PAYLOAD_LIMIT_BYTES", "16777217"],
    ["LOG_LEVEL", "verbose"],
  ])("rejects invalid %s=%s", (name, value) => {
    expect(() =>
      loadConfig({ AGENT_RUNTIME_TOKEN: "secret-token", [name]: value }),
    ).toThrow();
  });
});
