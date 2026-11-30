import {
  COMPLETION_RESPONSE_FORMATS,
  COMPLETION_ROLES,
  type CompletionMessage,
  type CompletionRequest,
  type CompletionRequestParseResult,
  type CompletionResponseFormat,
  type CompletionRole,
} from "./types.js";

export interface ParseCompletionRequestOptions {
  /** Streaming completions only accept `responseFormat: "text"`. */
  allowJson?: boolean;
}

/**
 * Validates the provider completion request body. The request is intentionally
 * stateless: it never references a run, tools, or a model override.
 */
export function parseCompletionRequest(
  body: unknown,
  options: ParseCompletionRequestOptions = {},
): CompletionRequestParseResult {
  if (!isPlainObject(body)) {
    return invalid("request body must be a JSON object");
  }

  const rawMessages = body.messages;
  if (!Array.isArray(rawMessages) || rawMessages.length === 0) {
    return invalid("messages must be a non-empty array");
  }

  const messages: CompletionMessage[] = [];
  for (let index = 0; index < rawMessages.length; index += 1) {
    const message = parseMessage(rawMessages[index]);
    if (!message.ok) {
      return invalid(`messages[${index}].${message.message}`);
    }
    messages.push(message.message);
  }

  const temperature = body.temperature;
  if (temperature !== undefined) {
    if (
      typeof temperature !== "number" ||
      !Number.isFinite(temperature) ||
      temperature < 0 ||
      temperature > 2
    ) {
      return invalid("temperature must be a number between 0 and 2");
    }
  }

  const maxTokens = body.maxTokens;
  if (maxTokens !== undefined) {
    if (typeof maxTokens !== "number" || !Number.isSafeInteger(maxTokens) || maxTokens <= 0) {
      return invalid("maxTokens must be a positive integer");
    }
  }

  const rawResponseFormat = body.responseFormat;
  if (rawResponseFormat !== undefined && !isCompletionResponseFormat(rawResponseFormat)) {
    return invalid(`responseFormat must be one of: ${COMPLETION_RESPONSE_FORMATS.join(", ")}`);
  }
  const responseFormat: CompletionResponseFormat = rawResponseFormat ?? "text";
  if (responseFormat === "json" && options.allowJson === false) {
    return invalid('responseFormat must be "text" for streaming completions');
  }

  const request: CompletionRequest = { messages, responseFormat };
  if (temperature !== undefined) {
    request.temperature = temperature;
  }
  if (maxTokens !== undefined) {
    request.maxTokens = maxTokens;
  }
  return { ok: true, request };
}

function parseMessage(raw: unknown): { ok: true; message: CompletionMessage } | { ok: false; message: string } {
  if (!isPlainObject(raw)) {
    return { ok: false, message: "must be an object" };
  }
  if (!isCompletionRole(raw.role)) {
    return {
      ok: false,
      message: `role must be one of: ${COMPLETION_ROLES.join(", ")}`,
    };
  }
  if (typeof raw.content !== "string" || raw.content.trim().length === 0) {
    return { ok: false, message: "content must be a non-empty string" };
  }
  return { ok: true, message: { role: raw.role, content: raw.content } };
}

function isCompletionRole(value: unknown): value is CompletionRole {
  return typeof value === "string" && (COMPLETION_ROLES as readonly string[]).includes(value);
}

function isCompletionResponseFormat(value: unknown): value is CompletionResponseFormat {
  return (
    typeof value === "string" &&
    (COMPLETION_RESPONSE_FORMATS as readonly string[]).includes(value)
  );
}

function isPlainObject(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

function invalid(message: string): CompletionRequestParseResult {
  return { ok: false, message };
}
