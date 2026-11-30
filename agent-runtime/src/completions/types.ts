export const COMPLETION_ROLES = ["system", "user", "assistant"] as const;

export type CompletionRole = (typeof COMPLETION_ROLES)[number];

export const COMPLETION_RESPONSE_FORMATS = ["text", "json"] as const;

export type CompletionResponseFormat = (typeof COMPLETION_RESPONSE_FORMATS)[number];

/** One prompt message accepted by the internal provider completion endpoints. */
export interface CompletionMessage {
  role: CompletionRole;
  content: string;
}

export interface CompletionRequest {
  messages: CompletionMessage[];
  temperature?: number;
  maxTokens?: number;
  responseFormat: CompletionResponseFormat;
}

export interface CompletionUsage {
  inputTokens?: number;
  outputTokens?: number;
}

export interface CompletionResult {
  text: string;
  finishReason: string;
  usage?: CompletionUsage;
}

export type CompletionRequestParseResult =
  | { ok: true; request: CompletionRequest }
  | { ok: false; message: string };
