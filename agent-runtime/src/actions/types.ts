import type { Agent } from "@earendil-works/pi-agent-core";
import type { RuntimeModelProvider } from "../providers/models.js";
import type { RunContext } from "../runs/manager.js";
import type { RunSpec } from "../runs/spec.js";
import type { ToolBridgeClient, ToolBridgeClientOptions } from "../tools/bridge-client.js";

/**
 * Failure classes reported by actions. They align with the backend worker's
 * `failure_type` values so the backend can map a failed run without
 * interpreting action-specific errors.
 */
export type ActionFailureCode = "semantic" | "validation_failed" | "transient";

/** Structured action failure surfaced as the `run_failed` payload code. */
export class ActionError extends Error {
  readonly code: ActionFailureCode;

  constructor(code: ActionFailureCode, message: string, options?: ErrorOptions) {
    super(message, options);
    this.name = "ActionError";
    this.code = code;
  }
}

/**
 * Shared dependencies handed to every action factory. The provider is
 * process-wide; the bridge factory keeps actions testable without HTTP.
 */
export interface ActionDependencies {
  provider: RuntimeModelProvider;
  createToolBridgeClient: (options: ToolBridgeClientOptions) => ToolBridgeClient;
}

/**
 * One executable action. RunManager subscribes to `agent` before calling
 * `execute`, so actions may perform deterministic pre/post work around
 * `agent.prompt` while canonical event ordering stays intact.
 */
export interface RunAction {
  agent: Agent;
  execute(agent: Agent): Promise<void>;
}

export type ActionFactory = (
  spec: RunSpec,
  context: RunContext,
  dependencies: ActionDependencies,
) => RunAction;

/** Maps the backend `actionType` to its action factory. */
export type ActionRegistry = Readonly<Record<string, ActionFactory>>;
