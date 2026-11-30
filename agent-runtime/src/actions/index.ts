import { createBootstrapAction } from "./bootstrap.js";
import { createConceptExplanationAction } from "./concept-explanation.js";
import type { ActionRegistry } from "./types.js";

export * from "./bootstrap.js";
export * from "./concept-explanation.js";
export * from "./types.js";

/** Actions supported by this runtime build, keyed by backend `actionType`. */
export function createDefaultActionRegistry(): ActionRegistry {
  return {
    "bootstrap.echo": createBootstrapAction,
    generate_concept_explanation: createConceptExplanationAction,
  };
}
