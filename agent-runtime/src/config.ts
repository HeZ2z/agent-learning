import { isLogLevel, type LogLevel } from "./logger.js";
import { VERSION } from "./version.js";

export interface Config {
  token: string;
  host: string;
  port: number;
  heartbeatIntervalMs: number;
  maxConcurrentRuns: number;
  runRetentionMs: number;
  runRetentionMax: number;
  shutdownGraceMs: number;
  eventPayloadLimitBytes: number;
  logLevel: LogLevel;
  version: string;
}

const DEFAULT_PORT = 8080;
const DEFAULT_HOST = "0.0.0.0";
const DEFAULT_HEARTBEAT_INTERVAL_MS = 15_000;
const MIN_HEARTBEAT_INTERVAL_MS = 100;
const MAX_HEARTBEAT_INTERVAL_MS = 300_000;
const DEFAULT_MAX_CONCURRENT_RUNS = 20;
const MAX_CONCURRENT_RUNS_LIMIT = 10_000;
const DEFAULT_RUN_RETENTION_MS = 900_000;
const MAX_RUN_RETENTION_MS = 86_400_000;
const DEFAULT_RUN_RETENTION_MAX = 200;
const MAX_RUN_RETENTION_MAX = 1_000_000;
const DEFAULT_SHUTDOWN_GRACE_MS = 10_000;
const MAX_SHUTDOWN_GRACE_MS = 300_000;
// The canonical `run_started` envelope itself must stay representable, so a
// sub-kilobyte limit would make every run fail before it starts.
const MIN_EVENT_PAYLOAD_LIMIT_BYTES = 1024;
const DEFAULT_EVENT_PAYLOAD_LIMIT_BYTES = 256 * 1024;
const MAX_EVENT_PAYLOAD_LIMIT_BYTES = 16 * 1024 * 1024;
const DEFAULT_LOG_LEVEL: LogLevel = "info";

/**
 * Reads configuration from the environment. The service refuses to start when
 * AGENT_RUNTIME_TOKEN is missing or empty.
 */
export function loadConfig(env: NodeJS.ProcessEnv = process.env): Config {
  const token = env.AGENT_RUNTIME_TOKEN?.trim();
  if (!token) {
    throw new Error("AGENT_RUNTIME_TOKEN is required");
  }

  const port = parseInteger("PORT", env.PORT, DEFAULT_PORT, 1, 65_535);
  const heartbeatIntervalMs = parseInteger(
    "HEARTBEAT_INTERVAL_MS",
    env.HEARTBEAT_INTERVAL_MS,
    DEFAULT_HEARTBEAT_INTERVAL_MS,
    MIN_HEARTBEAT_INTERVAL_MS,
    MAX_HEARTBEAT_INTERVAL_MS,
  );
  const maxConcurrentRuns = parseInteger(
    "MAX_CONCURRENT_RUNS",
    env.MAX_CONCURRENT_RUNS,
    DEFAULT_MAX_CONCURRENT_RUNS,
    1,
    MAX_CONCURRENT_RUNS_LIMIT,
  );
  const runRetentionMs = parseInteger(
    "RUN_RETENTION_MS",
    env.RUN_RETENTION_MS,
    DEFAULT_RUN_RETENTION_MS,
    0,
    MAX_RUN_RETENTION_MS,
  );
  const runRetentionMax = parseInteger(
    "RUN_RETENTION_MAX",
    env.RUN_RETENTION_MAX,
    DEFAULT_RUN_RETENTION_MAX,
    0,
    MAX_RUN_RETENTION_MAX,
  );
  const shutdownGraceMs = parseInteger(
    "SHUTDOWN_GRACE_MS",
    env.SHUTDOWN_GRACE_MS,
    DEFAULT_SHUTDOWN_GRACE_MS,
    0,
    MAX_SHUTDOWN_GRACE_MS,
  );
  const eventPayloadLimitBytes = parseInteger(
    "EVENT_PAYLOAD_LIMIT_BYTES",
    env.EVENT_PAYLOAD_LIMIT_BYTES,
    DEFAULT_EVENT_PAYLOAD_LIMIT_BYTES,
    MIN_EVENT_PAYLOAD_LIMIT_BYTES,
    MAX_EVENT_PAYLOAD_LIMIT_BYTES,
  );

  const rawLogLevel = env.LOG_LEVEL?.trim() || DEFAULT_LOG_LEVEL;
  if (!isLogLevel(rawLogLevel)) {
    throw new Error(`LOG_LEVEL must be one of debug, info, warn, error; received "${rawLogLevel}"`);
  }

  return {
    token,
    host: env.HOST?.trim() || DEFAULT_HOST,
    port,
    heartbeatIntervalMs,
    maxConcurrentRuns,
    runRetentionMs,
    runRetentionMax,
    shutdownGraceMs,
    eventPayloadLimitBytes,
    logLevel: rawLogLevel,
    version: VERSION,
  };
}

function parseInteger(
  name: string,
  rawValue: string | undefined,
  fallback: number,
  min: number,
  max: number,
): number {
  if (rawValue === undefined || rawValue.trim() === "") {
    return fallback;
  }

  const parsed = Number(rawValue);
  if (!Number.isInteger(parsed) || parsed < min || parsed > max) {
    throw new Error(`${name} must be an integer between ${min} and ${max}`);
  }
  return parsed;
}

export {
  DEFAULT_EVENT_PAYLOAD_LIMIT_BYTES,
  DEFAULT_MAX_CONCURRENT_RUNS,
  DEFAULT_RUN_RETENTION_MAX,
  DEFAULT_RUN_RETENTION_MS,
  DEFAULT_SHUTDOWN_GRACE_MS,
  MAX_HEARTBEAT_INTERVAL_MS,
  MIN_EVENT_PAYLOAD_LIMIT_BYTES,
  MIN_HEARTBEAT_INTERVAL_MS,
};
