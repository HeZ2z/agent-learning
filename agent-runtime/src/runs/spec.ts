/**
 * Input for the bootstrap faux action. Later issues replace the concrete
 * action mapping, but `prompt` stays the transport-level instruction.
 */
export interface RunInput {
  prompt: string;
  /**
   * Source assistant message body injected by backend dispatch. Optional; when
   * present it must be a non-empty string. Actions that support it (for example
   * `generate_concept_explanation`) use it for retrieval and generation context.
   */
  sourceMessageText?: string;
  [key: string]: unknown;
}

/**
 * Run-scoped backend tool bridge credentials. The token is valid only for the
 * run bound to it and must never be logged or echoed in events.
 */
export interface ToolBridgeConfig {
  baseUrl: string;
  runToken: string;
}

/**
 * Run spec accepted by POST /v1/runs. The runtime owns execution only; the
 * backend remains authoritative for AgentRun/AgentTask domain state.
 */
export interface RunSpec {
  runId: string;
  taskId: string;
  actionType: string;
  /**
   * Backend capability-set name stored in `AgentRun.capability_set`, for
   * example `learning_page_resource_artifact`. The runtime only forwards it;
   * the backend uses the name as the authority for capability decisions.
   */
  capabilitySet: string;
  /**
   * Hint for the tools the runtime registers. Omitted in the request means
   * `[]`. This is not an authorization input: the backend always re-checks
   * tool execution against `AgentRun.capability_set`.
   */
  allowedTools: string[];
  input: RunInput;
  context: Record<string, unknown>;
  /**
   * Optional internal tool API connection. Omitted means the run has no tool
   * bridge, so the bootstrap action keeps working without backend tool access.
   */
  toolBridge?: ToolBridgeConfig;
}

export type RunSpecValidation =
  | { ok: true; spec: RunSpec }
  | { ok: false; message: string };

export function parseRunSpec(value: unknown): RunSpecValidation {
  if (!isRecord(value)) {
    return { ok: false, message: "run spec must be a JSON object" };
  }

  const runId = readNonEmptyString(value, "runId");
  if (!runId.ok) {
    return { ok: false, message: runId.message };
  }

  const taskId = readNonEmptyString(value, "taskId");
  if (!taskId.ok) {
    return { ok: false, message: taskId.message };
  }

  const actionType = readNonEmptyString(value, "actionType");
  if (!actionType.ok) {
    return { ok: false, message: actionType.message };
  }

  const capabilitySet = readNonEmptyString(value, "capabilitySet");
  if (!capabilitySet.ok) {
    return { ok: false, message: capabilitySet.message };
  }

  const allowedTools = readAllowedTools(value.allowedTools);
  if (!allowedTools.ok) {
    return { ok: false, message: allowedTools.message };
  }

  if (!isRecord(value.input)) {
    return { ok: false, message: "input must be a JSON object" };
  }
  if (typeof value.input.prompt !== "string" || value.input.prompt.trim() === "") {
    return { ok: false, message: "input.prompt must be a non-empty string" };
  }

  if (value.context !== undefined && !isRecord(value.context)) {
    return { ok: false, message: "context must be a JSON object when present" };
  }

  const toolBridge = readToolBridge(value.toolBridge);
  if (!toolBridge.ok) {
    return { ok: false, message: toolBridge.message };
  }

  return {
    ok: true,
    spec: {
      runId: runId.value,
      taskId: taskId.value,
      actionType: actionType.value,
      capabilitySet: capabilitySet.value,
      allowedTools: allowedTools.value,
      input: value.input as RunInput,
      context: value.context ?? {},
      ...(toolBridge.value === undefined ? {} : { toolBridge: toolBridge.value }),
    },
  };
}

type StringFieldResult =
  | { ok: true; value: string }
  | { ok: false; message: string };

type StringArrayFieldResult =
  | { ok: true; value: string[] }
  | { ok: false; message: string };

type ToolBridgeFieldResult =
  | { ok: true; value: ToolBridgeConfig | undefined }
  | { ok: false; message: string };

function readNonEmptyString(record: Record<string, unknown>, field: string): StringFieldResult {
  const value = record[field];
  if (typeof value !== "string" || value.trim() === "") {
    return { ok: false, message: `${field} must be a non-empty string` };
  }
  return { ok: true, value };
}

function readAllowedTools(value: unknown): StringArrayFieldResult {
  if (value === undefined) {
    return { ok: true, value: [] };
  }
  if (!Array.isArray(value)) {
    return { ok: false, message: "allowedTools must be an array of strings when present" };
  }
  if (!value.every((item) => typeof item === "string" && item.trim() !== "")) {
    return { ok: false, message: "allowedTools must be an array of non-empty strings" };
  }
  return { ok: true, value: [...value] };
}

function readToolBridge(value: unknown): ToolBridgeFieldResult {
  if (value === undefined) {
    return { ok: true, value: undefined };
  }
  if (!isRecord(value)) {
    return { ok: false, message: "toolBridge must be a JSON object when present" };
  }

  if (typeof value.baseUrl !== "string" || value.baseUrl.trim() === "") {
    return { ok: false, message: "toolBridge.baseUrl must be a non-empty string" };
  }
  const baseUrl = value.baseUrl.trim().replace(/\/+$/, "");
  if (!isHttpUrl(baseUrl)) {
    return { ok: false, message: "toolBridge.baseUrl must be an http(s) URL" };
  }

  if (typeof value.runToken !== "string" || value.runToken.trim() === "") {
    return { ok: false, message: "toolBridge.runToken must be a non-empty string" };
  }

  return {
    ok: true,
    value: { baseUrl, runToken: value.runToken },
  };
}

function isHttpUrl(value: string): boolean {
  try {
    const url = new URL(value);
    return url.protocol === "http:" || url.protocol === "https:";
  } catch {
    return false;
  }
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}
