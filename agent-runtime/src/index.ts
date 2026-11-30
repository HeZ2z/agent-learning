import { createDefaultActionRegistry } from "./actions/index.js";
import { loadConfig } from "./config.js";
import { createRuntimeServer } from "./http/server.js";
import { createLogger } from "./logger.js";
import { createRuntimeProvider } from "./providers/models.js";
import { RunManager } from "./runs/manager.js";
import { createShutdownHandler } from "./shutdown.js";
import { createToolBridgeClient } from "./tools/bridge-client.js";

async function main(): Promise<void> {
  const config = loadConfig(process.env);
  const logger = createLogger(config.logLevel);
  const provider = createRuntimeProvider(process.env);
  const runs = new RunManager({
    actions: createDefaultActionRegistry(),
    dependencies: { provider, createToolBridgeClient },
    logger,
    maxConcurrentRuns: config.maxConcurrentRuns,
    runRetentionMs: config.runRetentionMs,
    runRetentionMax: config.runRetentionMax,
    eventPayloadLimitBytes: config.eventPayloadLimitBytes,
  });
  const runtime = createRuntimeServer({
    token: config.token,
    version: config.version,
    runs,
    provider,
    logger,
    heartbeatIntervalMs: config.heartbeatIntervalMs,
  });

  await new Promise<void>((resolve, reject) => {
    const onError = (error: Error): void => {
      runtime.server.off("listening", onListening);
      reject(error);
    };
    const onListening = (): void => {
      runtime.server.off("error", onError);
      resolve();
    };
    runtime.server.once("error", onError);
    runtime.server.once("listening", onListening);
    runtime.server.listen(config.port, config.host);
  });

  logger.info("agent runtime listening", {
    host: config.host,
    port: config.port,
    version: config.version,
    maxConcurrentRuns: config.maxConcurrentRuns,
    runRetentionMs: config.runRetentionMs,
    runRetentionMax: config.runRetentionMax,
    shutdownGraceMs: config.shutdownGraceMs,
    eventPayloadLimitBytes: config.eventPayloadLimitBytes,
  });

  const shutdown = createShutdownHandler({
    runs,
    server: runtime,
    logger,
    graceMs: config.shutdownGraceMs,
    exit: (code) => {
      process.exit(code);
    },
  });

  const handleSignal = (signal: NodeJS.Signals): void => {
    void shutdown(signal).catch((error: unknown) => {
      logger.error("graceful shutdown failed", {
        reason: error instanceof Error ? error.message : String(error),
      });
      process.exit(1);
    });
  };

  process.on("SIGTERM", handleSignal);
  process.on("SIGINT", handleSignal);
}

main().catch((error: unknown) => {
  process.stderr.write(
    `failed to start agent runtime: ${error instanceof Error ? error.message : String(error)}\n`,
  );
  process.exitCode = 1;
});
