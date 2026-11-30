import { Agent } from "@earendil-works/pi-agent-core";
import { createModels, fauxAssistantMessage, fauxProvider } from "@earendil-works/pi-ai";
import type { RunContext } from "./manager.js";
import type { RunSpec } from "./spec.js";

const SYSTEM_PROMPT =
  "You are the agent-learning pi Agent Runtime bootstrap adapter. " +
  "The backend owns domain facts; only execute the run you are given.";

/**
 * Bootstrap agent backed by pi's faux provider. It proves the runtime loop and
 * canonical mapping end-to-end independently of real providers. The bootstrap
 * action produces no artifacts, so the run context is accepted but
 * intentionally unused.
 */
export function createFauxAgent(spec: RunSpec, _context: RunContext): Agent {
  const faux = fauxProvider({
    provider: "faux",
    api: "faux",
    models: [{ id: "faux-bootstrap" }],
  });
  const models = createModels();
  models.setProvider(faux.provider);

  faux.setResponses([fauxAssistantMessage(`[faux] ${spec.input.prompt}`)]);

  return new Agent({
    initialState: {
      systemPrompt: SYSTEM_PROMPT,
      model: faux.getModel(),
      tools: [],
    },
    streamFn: models.streamSimple.bind(models),
  });
}
