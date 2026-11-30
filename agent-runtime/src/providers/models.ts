import {
  createModels,
  createProvider,
  fauxProvider,
  type FauxProviderHandle,
  type Model,
  type Models,
} from "@earendil-works/pi-ai";
import { openAICompletionsApi } from "@earendil-works/pi-ai/api/openai-completions.lazy";

export const RUNTIME_PROVIDERS = ["faux", "openai-compatible"] as const;

export type RuntimeProviderKind = (typeof RUNTIME_PROVIDERS)[number];

export const DEFAULT_LLM_BASE_URL = "https://api.openai.com/v1";
export const DEFAULT_RUNTIME_PROVIDER: RuntimeProviderKind = "faux";

const FAUX_PROVIDER_ID = "runtime-faux";
const FAUX_MODEL_ID = "runtime-faux-model";
const OPENAI_COMPATIBLE_PROVIDER_ID = "openai-compatible";

/**
 * Provider collection handed to the action layer. The bootstrap action keeps
 * its own faux agent; real actions use this single collection so every request
 * in the process goes through the same provider/auth configuration.
 *
 * `faux` is only populated for `RUNTIME_PROVIDER=faux`; tests use it to script
 * per-run responses without network access.
 */
export interface RuntimeModelProvider {
  kind: RuntimeProviderKind;
  models: Models;
  model: Model<"openai-completions"> | Model<string>;
  faux?: FauxProviderHandle;
}

/**
 * Builds the process-wide provider from environment variables.
 *
 * - `RUNTIME_PROVIDER` selects `faux` (default) or `openai-compatible`.
 * - `LLM_BASE_URL` defaults to `https://api.openai.com/v1`.
 * - `LLM_API_KEY` and `LLM_MODEL` are required for `openai-compatible`.
 *
 * The faux branch never reads an LLM key and never performs network requests.
 */
export function createRuntimeProvider(
  env: NodeJS.ProcessEnv = process.env,
): RuntimeModelProvider {
  const kind = parseProviderKind(env.RUNTIME_PROVIDER);

  if (kind === "faux") {
    return createFauxRuntimeProvider();
  }

  const baseUrl = normalizeBaseUrl(env.LLM_BASE_URL);
  const apiKey = requireNonEmpty(env.LLM_API_KEY, "LLM_API_KEY");
  const modelId = requireNonEmpty(env.LLM_MODEL, "LLM_MODEL");

  const model: Model<"openai-completions"> = {
    id: modelId,
    name: modelId,
    api: "openai-completions",
    provider: OPENAI_COMPATIBLE_PROVIDER_ID,
    baseUrl,
    reasoning: false,
    input: ["text"],
    cost: { input: 0, output: 0, cacheRead: 0, cacheWrite: 0 },
    contextWindow: 128_000,
    maxTokens: 4_096,
  };

  const provider = createProvider({
    id: OPENAI_COMPATIBLE_PROVIDER_ID,
    name: "OpenAI-compatible",
    baseUrl,
    auth: {
      apiKey: {
        name: "LLM API key",
        resolve: async () => ({ auth: { apiKey }, source: "LLM_API_KEY" }),
      },
    },
    models: [model],
    api: openAICompletionsApi(),
  });

  const models = createModels();
  models.setProvider(provider);

  return { kind, models, model };
}

function createFauxRuntimeProvider(): RuntimeModelProvider {
  const faux = fauxProvider({
    provider: FAUX_PROVIDER_ID,
    api: "faux",
    models: [{ id: FAUX_MODEL_ID, name: "Runtime faux model" }],
  });
  const models = createModels();
  models.setProvider(faux.provider);

  return {
    kind: "faux",
    models,
    model: faux.getModel(),
    faux,
  };
}

function parseProviderKind(raw: string | undefined): RuntimeProviderKind {
  const value = raw?.trim() || DEFAULT_RUNTIME_PROVIDER;
  if (value === "faux" || value === "openai-compatible") {
    return value;
  }
  throw new Error(
    `RUNTIME_PROVIDER must be one of: ${RUNTIME_PROVIDERS.join(", ")}; received "${value}"`,
  );
}

function normalizeBaseUrl(raw: string | undefined): string {
  const value = raw?.trim() || DEFAULT_LLM_BASE_URL;
  let parsed: URL;
  try {
    parsed = new URL(value);
  } catch {
    throw new Error("LLM_BASE_URL must be an http(s) URL");
  }
  if (parsed.protocol !== "http:" && parsed.protocol !== "https:") {
    throw new Error("LLM_BASE_URL must use the http or https scheme");
  }
  return value.replace(/\/+$/, "");
}

function requireNonEmpty(raw: string | undefined, name: string): string {
  const value = raw?.trim();
  if (!value) {
    throw new Error(`${name} is required when RUNTIME_PROVIDER=openai-compatible`);
  }
  return value;
}
