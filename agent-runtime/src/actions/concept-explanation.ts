import { Agent } from "@earendil-works/pi-agent-core";
import { contentText } from "@earendil-works/pi-ai";
import type { RuntimeModelProvider } from "../providers/models.js";
import { findLastAssistantMessage } from "../runs/assistant-message.js";
import type { RunContext } from "../runs/manager.js";
import type { RunInput, RunSpec } from "../runs/spec.js";
import type { ToolBridgeClient } from "../tools/bridge-client.js";
import { ActionError, type ActionDependencies, type RunAction } from "./types.js";

export const CONCEPT_EXPLANATION_ACTION = "generate_concept_explanation";
export const CONCEPT_EXPLANATION_RESOURCE_TYPE = "concept_explanation";

/**
 * System prompt kept in sync with the Python resource generation worker.
 * The runtime owns parsing/validation; the backend owns persistence.
 */
export const CONCEPT_EXPLANATION_SYSTEM_PROMPT =
  "你是一位 408 数据结构备考概念讲解专家。生成一张 Resource Studio 补充讲解卡。" +
  "必须返回严格 JSON：title 和 content。content 必须包含 title、summary、explanation、key_points，" +
  "可选 example、common_misconceptions、next_step。不得包含 quiz、mastery_delta、profile_patch、" +
  "path_change、completion_gate、difficulty_score。必须基于给定 citations，不要编造课程事实。";

const RETRIEVAL_TOP_K = 5;
const REQUIRED_CONTENT_FIELDS = ["title", "summary", "explanation", "key_points"] as const;
const FORBIDDEN_CONTENT_FIELDS = [
  "quiz",
  "mastery_delta",
  "profile_patch",
  "path_change",
  "completion_gate",
  "difficulty_score",
] as const;

interface ConceptExplanationInput {
  prompt: string;
  learningSessionId: string;
  learningPathNodeId: string;
  sourceMessageId?: string;
  sourceMessageText?: string;
}

interface ValidatedExplanation {
  title: string;
  content: Record<string, unknown>;
}

/**
 * Resource Studio concept-explanation action.
 *
 * Flow (deterministic, mirroring the Python worker):
 * 1. `vector_retrieval_tool` collects citations anchored at the node;
 * 2. one LLM prompt returns strict JSON;
 * 3. JSON/content structure is validated locally (no backend write on failure);
 * 4. `create_resource_studio_version` persists the version;
 * 5. `artifact_created` is emitted, then RunManager completes the run.
 */
export function createConceptExplanationAction(
  spec: RunSpec,
  context: RunContext,
  dependencies: ActionDependencies,
): RunAction {
  const agent = createGenerationAgent(dependencies.provider);

  return {
    agent,
    execute: async (runAgent): Promise<void> => {
      const input = parseActionInput(spec.input);
      const bridge = createBridge(spec, dependencies);

      const citations = await retrieveCitations(bridge, context, input);
      const rawOutput = await promptForContent(runAgent, context, input, citations);
      const explanation = validateOutput(rawOutput);
      const version = await createVersion(bridge, context, spec, input, citations, explanation);

      // Do not report an artifact if cancellation won the race with the write.
      throwIfAborted(context.signal);

      context.emitArtifact({
        resourceStudioVersionId: version.versionId,
        resourceType: CONCEPT_EXPLANATION_RESOURCE_TYPE,
        title: version.title ?? explanation.title,
      });
    },
  };
}

function createGenerationAgent(provider: RuntimeModelProvider): Agent {
  return new Agent({
    initialState: {
      systemPrompt: CONCEPT_EXPLANATION_SYSTEM_PROMPT,
      model: provider.model,
      tools: [],
    },
    streamFn: provider.models.streamSimple.bind(provider.models),
  });
}

async function retrieveCitations(
  bridge: ToolBridgeClient,
  context: RunContext,
  input: ConceptExplanationInput,
): Promise<Record<string, unknown>[]> {
  let result: unknown;
  try {
    result = await context.runToolStep("vector_retrieval_tool", (signal) =>
      bridge.callTool(
        "vector_retrieval_tool",
        {
          learning_path_node_id: input.learningPathNodeId,
          // Mirrors the Python worker: backend dispatch injects the source
          // assistant message body, and the query joins both parts.
          query_text: buildRetrievalQueryText(input),
          top_k: RETRIEVAL_TOP_K,
          allow_one_hop: true,
        },
        signal,
      ),
    );
  } catch (error) {
    throwCancellationOr(context, error);
    throw new ActionError(
      "semantic",
      `vector_retrieval_tool failed: ${describeError(error)}`,
      { cause: error },
    );
  }

  return normalizeCitations(extractCitationList(result));
}

async function promptForContent(
  agent: Agent,
  context: RunContext,
  input: ConceptExplanationInput,
  citations: Record<string, unknown>[],
): Promise<string> {
  const userPayload = {
    studentPrompt: input.prompt,
    ...(input.sourceMessageText === undefined
      ? {}
      : { sourceAssistantMessage: input.sourceMessageText }),
    citations,
    ...(input.sourceMessageId === undefined ? {} : { sourceMessageId: input.sourceMessageId }),
  };

  try {
    await agent.prompt(JSON.stringify(userPayload));
  } catch (error) {
    throwCancellationOr(context, error);
    throw new ActionError("transient", `LLM generation failed: ${describeError(error)}`, {
      cause: error,
    });
  }

  throwIfAborted(context.signal);

  const assistant = findLastAssistantMessage(agent.state.messages);
  if (!assistant) {
    throw new ActionError("transient", "LLM generation finished without an assistant message");
  }
  if (assistant.stopReason === "error") {
    throw new ActionError(
      "transient",
      `LLM generation failed: ${assistant.errorMessage ?? "provider error"}`,
    );
  }
  if (assistant.stopReason === "aborted") {
    throw new ActionError(
      "transient",
      `LLM generation aborted: ${assistant.errorMessage ?? "provider aborted"}`,
    );
  }

  return contentText(assistant.content);
}

async function createVersion(
  bridge: ToolBridgeClient,
  context: RunContext,
  spec: RunSpec,
  input: ConceptExplanationInput,
  citations: Record<string, unknown>[],
  explanation: ValidatedExplanation,
): Promise<{ versionId: string; title: string | undefined }> {
  const citationIds = citations.flatMap((citation) =>
    typeof citation.citationId === "string" ? [citation.citationId] : [],
  );

  let result: unknown;
  try {
    result = await context.runToolStep("create_resource_studio_version", (signal) =>
      bridge.callTool(
        "create_resource_studio_version",
        {
          learning_session_id: input.learningSessionId,
          learning_path_node_id: input.learningPathNodeId,
          title: explanation.title,
          content: explanation.content,
          citations,
          generation_input: {
            agentRunId: spec.runId,
            agentTaskId: spec.taskId,
            promptPreview: input.prompt.slice(0, 200),
            ...(input.sourceMessageId === undefined
              ? {}
              : { sourceMessageId: input.sourceMessageId }),
            citationIds,
          },
        },
        signal,
      ),
    );
  } catch (error) {
    throwCancellationOr(context, error);
    throw new ActionError(
      "transient",
      `create_resource_studio_version failed: ${describeError(error)}`,
      { cause: error },
    );
  }

  return extractVersion(result);
}

function createBridge(spec: RunSpec, dependencies: ActionDependencies): ToolBridgeClient {
  const toolBridge = spec.toolBridge;
  if (!toolBridge) {
    throw new ActionError(
      "transient",
      `${CONCEPT_EXPLANATION_ACTION} requires toolBridge for backend tool calls`,
    );
  }

  return dependencies.createToolBridgeClient({
    baseUrl: toolBridge.baseUrl,
    runId: spec.runId,
    runToken: toolBridge.runToken,
  });
}

function parseActionInput(input: RunInput): ConceptExplanationInput {
  const prompt = input.prompt.trim();
  if (prompt === "") {
    throw validationError("input.prompt must be a non-empty string");
  }

  const learningSessionId = requiredString(input.learningSessionId, "input.learningSessionId");
  const learningPathNodeId = requiredString(
    input.learningPathNodeId,
    "input.learningPathNodeId",
  );

  const rawSourceMessageId = input.sourceMessageId;
  let sourceMessageId: string | undefined;
  if (rawSourceMessageId !== undefined && rawSourceMessageId !== null && rawSourceMessageId !== "") {
    if (typeof rawSourceMessageId !== "string" || rawSourceMessageId.trim() === "") {
      throw validationError("input.sourceMessageId must be a non-empty string when present");
    }
    sourceMessageId = rawSourceMessageId.trim();
  }

  const rawSourceMessageText = input.sourceMessageText;
  let sourceMessageText: string | undefined;
  if (rawSourceMessageText !== undefined && rawSourceMessageText !== null) {
    if (typeof rawSourceMessageText !== "string" || rawSourceMessageText.trim() === "") {
      throw validationError("input.sourceMessageText must be a non-empty string when present");
    }
    sourceMessageText = rawSourceMessageText.trim();
  }

  return {
    prompt,
    learningSessionId,
    learningPathNodeId,
    ...(sourceMessageId === undefined ? {} : { sourceMessageId }),
    ...(sourceMessageText === undefined ? {} : { sourceMessageText }),
  };
}

/** `"\n".join([prompt, sourceMessageText])`, matching the Python worker. */
function buildRetrievalQueryText(input: ConceptExplanationInput): string {
  if (input.sourceMessageText === undefined) {
    return input.prompt;
  }
  return `${input.prompt}\n${input.sourceMessageText}`.trim();
}

function extractCitationList(result: unknown): unknown[] {
  if (Array.isArray(result)) {
    return result;
  }
  if (isPlainObject(result) && Array.isArray(result.citations)) {
    return result.citations;
  }
  throw new ActionError(
    "semantic",
    "vector_retrieval_tool returned an unexpected result shape",
  );
}

function normalizeCitations(rawCitations: unknown[]): Record<string, unknown>[] {
  if (rawCitations.length === 0) {
    throw new ActionError("semantic", "vector_retrieval_tool returned no citations");
  }

  return rawCitations.map((rawCitation, index) => {
    if (!isPlainObject(rawCitation)) {
      throw new ActionError(
        "semantic",
        `vector_retrieval_tool returned an invalid citation at index ${index}`,
      );
    }

    const citationId = pickString(rawCitation.citationId, rawCitation.citation_id);
    if (!citationId) {
      throw new ActionError(
        "semantic",
        `vector_retrieval_tool returned a citation without citationId at index ${index}`,
      );
    }

    const sourceRef = pickString(rawCitation.sourceRef, rawCitation.source_ref) ?? "";
    const rawLocator = isPlainObject(rawCitation.locator) ? rawCitation.locator : undefined;
    const locatorSourceId =
      pickString(rawLocator?.sourceId, rawCitation.knowledge_node_id) ?? "";
    const locatorSegmentId = pickString(rawLocator?.segmentId) ?? sourceRef;

    return {
      citationId,
      sourceType: pickString(rawCitation.sourceType, rawCitation.source_type) ?? "",
      sourceRef,
      label: pickString(rawCitation.label, rawCitation.display_label) ?? "",
      snippet: typeof rawCitation.snippet === "string" ? rawCitation.snippet : "",
      locator: {
        kind: pickString(rawLocator?.kind) ?? "segment",
        sourceId: locatorSourceId,
        segmentId: locatorSegmentId,
      },
    };
  });
}

function validateOutput(raw: string): ValidatedExplanation {
  const parsed = parseJsonObject(raw);

  const title = typeof parsed.title === "string" ? parsed.title.trim() : "";
  if (title === "") {
    throw validationError("response.title must be a non-empty string");
  }

  const content = parsed.content;
  if (!isPlainObject(content)) {
    throw validationError("response.content must be a JSON object");
  }

  for (const field of REQUIRED_CONTENT_FIELDS) {
    if (field === "key_points") {
      continue;
    }
    const value = content[field];
    if (typeof value !== "string" || value.trim() === "") {
      throw validationError(`response.content.${field} must be a non-empty string`);
    }
  }

  const keyPoints = content.key_points;
  if (!Array.isArray(keyPoints) || keyPoints.length === 0) {
    throw validationError("response.content.key_points must be a non-empty array");
  }
  if (!keyPoints.every((point) => typeof point === "string" && point.trim() !== "")) {
    throw validationError("response.content.key_points must contain non-empty strings");
  }

  const forbidden = FORBIDDEN_CONTENT_FIELDS.filter((field) =>
    Object.hasOwn(content, field),
  );
  if (forbidden.length > 0) {
    throw validationError(
      `response.content contains forbidden fields: ${forbidden.join(", ")}`,
    );
  }

  return {
    // Version titles are capped like the Python worker before persistence.
    title: title.slice(0, 80),
    content,
  };
}

function extractVersion(result: unknown): { versionId: string; title: string | undefined } {
  if (!isPlainObject(result)) {
    throw new ActionError(
      "transient",
      "create_resource_studio_version returned an unexpected result shape",
    );
  }

  const versionId = pickString(result.versionId, result.resourceStudioVersionId);
  if (!versionId) {
    throw new ActionError(
      "transient",
      "create_resource_studio_version did not return a version id",
    );
  }

  const title = typeof result.title === "string" && result.title.trim() !== ""
    ? result.title
    : undefined;

  return { versionId, title };
}

function parseJsonObject(raw: string): Record<string, unknown> {
  const direct = tryParseJson(raw);
  if (direct.ok) {
    return requireJsonObject(direct.value);
  }

  const fenced = /```(?:json)?\s*\n?([\s\S]*?)```/.exec(raw);
  if (fenced?.[1] !== undefined) {
    const parsed = tryParseJson(fenced[1]);
    if (parsed.ok) {
      return requireJsonObject(parsed.value);
    }
  }

  throw validationError("LLM response is not valid JSON");
}

function requireJsonObject(value: unknown): Record<string, unknown> {
  if (!isPlainObject(value)) {
    throw validationError("LLM response must be a JSON object");
  }
  return value;
}

function tryParseJson(raw: string): { ok: true; value: unknown } | { ok: false } {
  try {
    return { ok: true, value: JSON.parse(raw) as unknown };
  } catch {
    return { ok: false };
  }
}

function requiredString(value: unknown, field: string): string {
  if (typeof value !== "string" || value.trim() === "") {
    throw validationError(`${field} must be a non-empty string`);
  }
  return value.trim();
}

function validationError(message: string): ActionError {
  return new ActionError("validation_failed", message);
}

function throwIfAborted(signal: AbortSignal): void {
  if (signal.aborted) {
    throw new DOMException("run aborted", "AbortError");
  }
}

/** Preserves cancellation so RunManager can terminate with `run_cancelled`. */
function throwCancellationOr(context: RunContext, error: unknown): void {
  if (context.signal.aborted || isAbortError(error)) {
    throw error instanceof Error ? error : new DOMException("run aborted", "AbortError");
  }
}

function isAbortError(error: unknown): boolean {
  return error instanceof Error && error.name === "AbortError";
}

function pickString(...values: unknown[]): string | undefined {
  for (const value of values) {
    if (typeof value === "string" && value.trim() !== "") {
      return value;
    }
  }
  return undefined;
}

function isPlainObject(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

function describeError(error: unknown): string {
  if (error instanceof Error) {
    return error.message;
  }
  return String(error);
}
