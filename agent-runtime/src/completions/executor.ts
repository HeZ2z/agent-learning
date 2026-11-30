import {
  contentText,
  type AssistantMessage,
  type Context,
  type Message,
  type SimpleStreamOptions,
  type Usage,
} from "@earendil-works/pi-ai";
import type { RuntimeModelProvider } from "../providers/models.js";
import type { CompletionRequest, CompletionResult, CompletionUsage } from "./types.js";

/**
 * Appended to the system prompt for `responseFormat: "json"`. The runtime does
 * not validate or constrain the JSON schema; the backend owns parsing.
 */
export const JSON_ONLY_INSTRUCTION =
  "Return only one JSON object as the response. Do not wrap it in markdown code fences and do not add any other text.";

const EMPTY_USAGE: Usage = {
  input: 0,
  output: 0,
  cacheRead: 0,
  cacheWrite: 0,
  totalTokens: 0,
  cost: { input: 0, output: 0, cacheRead: 0, cacheWrite: 0, total: 0 },
};

/**
 * Raised for every provider-side completion failure. Messages intentionally
 * stay generic so keys, prompts, or provider response bodies cannot leak to
 * callers through error mapping.
 */
export class ProviderCompletionError extends Error {
  constructor() {
    super("provider request failed");
    this.name = "ProviderCompletionError";
  }
}

/** Runs one non-streaming provider completion and returns the full text. */
export async function completeOnce(
  provider: RuntimeModelProvider,
  request: CompletionRequest,
): Promise<CompletionResult> {
  try {
    const message = await provider.models.completeSimple(
      provider.model,
      buildContext(provider.model, request),
      buildOptions(request),
    );
    assertSuccessfulMessage(message);
    return toCompletionResult(message);
  } catch (error) {
    if (error instanceof ProviderCompletionError) {
      throw error;
    }
    throw new ProviderCompletionError();
  }
}

/**
 * Streams provider text deltas through `onDelta` and resolves with the final
 * completion result. Provider failures (including abort results) surface as
 * `ProviderCompletionError`; the HTTP layer owns SSE framing.
 */
export async function streamCompletion(
  provider: RuntimeModelProvider,
  request: CompletionRequest,
  onDelta: (text: string) => void,
  signal: AbortSignal,
): Promise<CompletionResult> {
  let finalMessage: AssistantMessage | undefined;

  try {
    const stream = provider.models.streamSimple(
      provider.model,
      buildContext(provider.model, request),
      { ...buildOptions(request), signal },
    );

    for await (const event of stream) {
      if (event.type === "text_delta") {
        if (event.delta.length > 0) {
          onDelta(event.delta);
        }
        continue;
      }
      if (event.type === "done") {
        finalMessage = event.message;
        break;
      }
      if (event.type === "error") {
        throw new ProviderCompletionError();
      }
    }
  } catch (error) {
    if (error instanceof ProviderCompletionError) {
      throw error;
    }
    throw new ProviderCompletionError();
  }

  if (!finalMessage) {
    throw new ProviderCompletionError();
  }
  assertSuccessfulMessage(finalMessage);
  return toCompletionResult(finalMessage);
}

function assertSuccessfulMessage(message: AssistantMessage): void {
  if (message.stopReason === "error" || message.stopReason === "aborted") {
    throw new ProviderCompletionError();
  }
}

/**
 * Maps the stateless request onto pi's message model. Request messages keep
 * their order and roles; JSON mode extends the leading system instruction (or
 * prepends one) instead of asking the provider for structured output support.
 */
function buildContext(
  model: RuntimeModelProvider["model"],
  request: CompletionRequest,
): Context {
  const timestamp = Date.now();
  const messages: Message[] = request.messages.map((message) =>
    toPiMessage(model, message.role, message.content, timestamp),
  );

  if (request.responseFormat === "json") {
    const systemIndex = messages.findIndex((message) => message.role === "system");
    if (systemIndex === -1) {
      messages.unshift({ role: "system", content: JSON_ONLY_INSTRUCTION, timestamp });
    } else {
      const systemMessage = messages[systemIndex];
      if (systemMessage?.role === "system" && typeof systemMessage.content === "string") {
        messages[systemIndex] = {
          ...systemMessage,
          content: `${systemMessage.content}\n\n${JSON_ONLY_INSTRUCTION}`,
        };
      }
    }
  }

  return { messages };
}

function toPiMessage(
  model: RuntimeModelProvider["model"],
  role: CompletionRequest["messages"][number]["role"],
  content: string,
  timestamp: number,
): Message {
  if (role === "assistant") {
    return {
      role: "assistant",
      content: [{ type: "text", text: content }],
      api: model.api,
      provider: model.provider,
      model: model.id,
      usage: EMPTY_USAGE,
      stopReason: "stop",
      timestamp,
    };
  }
  return { role, content, timestamp };
}

function buildOptions(request: CompletionRequest): SimpleStreamOptions {
  const options: SimpleStreamOptions = {};
  if (request.temperature !== undefined) {
    options.temperature = request.temperature;
  }
  if (request.maxTokens !== undefined) {
    options.maxTokens = request.maxTokens;
  }
  return options;
}

function toCompletionResult(message: AssistantMessage): CompletionResult {
  const result: CompletionResult = {
    text: contentText(message.content),
    finishReason: message.stopReason,
  };
  const usage = toCompletionUsage(message.usage);
  if (usage !== undefined) {
    result.usage = usage;
  }
  return result;
}

function toCompletionUsage(usage: Usage | undefined): CompletionUsage | undefined {
  if (!usage) {
    return undefined;
  }
  const completionUsage: CompletionUsage = {};
  if (typeof usage.input === "number" && Number.isFinite(usage.input)) {
    completionUsage.inputTokens = usage.input;
  }
  if (typeof usage.output === "number" && Number.isFinite(usage.output)) {
    completionUsage.outputTokens = usage.output;
  }
  return Object.keys(completionUsage).length > 0 ? completionUsage : undefined;
}
