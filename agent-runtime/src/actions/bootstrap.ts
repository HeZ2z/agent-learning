import type { Agent } from "@earendil-works/pi-agent-core";
import { createFauxAgent } from "../runs/faux-agent.js";
import type { RunContext } from "../runs/manager.js";
import type { RunSpec } from "../runs/spec.js";
import type { RunAction } from "./types.js";

/**
 * Bootstrap action preserved from issue #1. It still drives a faux pi agent
 * with a single prompt and produces no artifacts; the manager owns the
 * terminal decision exactly as before.
 */
export function createBootstrapAction(spec: RunSpec, context: RunContext): RunAction {
  const agent = createFauxAgent(spec, context);
  return {
    agent,
    execute: (runAgent: Agent): Promise<void> => runAgent.prompt(spec.input.prompt),
  };
}
