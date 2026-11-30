/**
 * Canonical run event contract. The envelope mirrors ADR-0032 and is the only
 * shape persisted in the in-memory registry and emitted over SSE.
 */
export const RUN_EVENT_TYPES = [
  "run_started",
  "agent_step_started",
  "agent_step_completed",
  "artifact_created",
  "run_completed",
  "run_failed",
  "run_cancelled",
] as const;

export type RunEventType = (typeof RUN_EVENT_TYPES)[number];

export const TERMINAL_RUN_EVENT_TYPES = [
  "run_completed",
  "run_failed",
  "run_cancelled",
] as const;

export type TerminalRunEventType = (typeof TERMINAL_RUN_EVENT_TYPES)[number];

/**
 * Canonical status carried by an event. `cancelling` is an internal registry
 * state and is never exposed in the event contract.
 */
export const RUN_EVENT_STATUSES = ["running", "completed", "failed", "cancelled"] as const;

export type RunEventStatus = (typeof RUN_EVENT_STATUSES)[number];

export type TerminalRunEventStatus = Exclude<RunEventStatus, "running">;

/**
 * `student` events are safe to project to the student-facing frontend. The
 * default is always `student`; `internal` is reserved for future diagnostics.
 */
export type RunEventVisibility = "student" | "internal";

export const DEFAULT_RUN_EVENT_VISIBILITY: RunEventVisibility = "student";

export type RunEventPayload = Record<string, unknown>;

/**
 * Canonical event envelope. Every field is required and validated at runtime
 * before an event enters the registry.
 */
export interface RunEvent {
  eventType: RunEventType;
  runId: string;
  seq: number;
  visibility: RunEventVisibility;
  status: RunEventStatus;
  message: string;
  payload: RunEventPayload;
  createdAt: string;
}

/** Input used by RunManager to construct a canonical envelope. */
export interface RunEventDraft {
  eventType: RunEventType;
  message: string;
  payload?: RunEventPayload;
  visibility?: RunEventVisibility;
}

/** Internal run state, including the `cancelling` lifecycle phase. */
export type RunStatus =
  | "running"
  | "cancelling"
  | "completed"
  | "failed"
  | "cancelled";

export function isTerminalEventType(type: RunEventType): type is TerminalRunEventType {
  return (
    type === "run_completed" || type === "run_failed" || type === "run_cancelled"
  );
}

export function statusForEvent(type: TerminalRunEventType): TerminalRunEventStatus {
  switch (type) {
    case "run_completed":
      return "completed";
    case "run_failed":
      return "failed";
    case "run_cancelled":
      return "cancelled";
  }
}

export function isRunEventType(value: unknown): value is RunEventType {
  return (
    typeof value === "string" &&
    (RUN_EVENT_TYPES as readonly string[]).includes(value)
  );
}

export function isRunEventStatus(value: unknown): value is RunEventStatus {
  return (
    typeof value === "string" &&
    (RUN_EVENT_STATUSES as readonly string[]).includes(value)
  );
}

export function isRunEventVisibility(value: unknown): value is RunEventVisibility {
  return value === "student" || value === "internal";
}

/**
 * Runtime validation for the canonical envelope. Returns every violation so
 * tests and logs can explain a contract break; callers should reject an event
 * with a non-empty result.
 */
export function validateRunEvent(value: unknown): string[] {
  if (!isPlainObject(value)) {
    return ["run event must be a JSON object"];
  }

  const errors: string[] = [];

  if (!isRunEventType(value.eventType)) {
    errors.push(`eventType must be one of: ${RUN_EVENT_TYPES.join(", ")}`);
  }
  if (typeof value.runId !== "string" || value.runId.trim() === "") {
    errors.push("runId must be a non-empty string");
  }
  if (
    typeof value.seq !== "number" ||
    !Number.isSafeInteger(value.seq) ||
    value.seq < 1
  ) {
    errors.push("seq must be a positive safe integer");
  }
  if (!isRunEventVisibility(value.visibility)) {
    errors.push("visibility must be student or internal");
  }
  if (!isRunEventStatus(value.status)) {
    errors.push(`status must be one of: ${RUN_EVENT_STATUSES.join(", ")}`);
  }
  if (typeof value.message !== "string" || value.message.trim() === "") {
    errors.push("message must be a non-empty string");
  }
  if (!isPlainObject(value.payload)) {
    errors.push("payload must be a JSON object");
  }
  if (
    typeof value.createdAt !== "string" ||
    !isCanonicalIsoTimestamp(value.createdAt)
  ) {
    errors.push("createdAt must be an ISO-8601 UTC timestamp");
  }

  if (isRunEventType(value.eventType) && isRunEventStatus(value.status)) {
    if (isTerminalEventType(value.eventType)) {
      if (value.status !== statusForEvent(value.eventType)) {
        errors.push(`status must be ${statusForEvent(value.eventType)} for ${value.eventType}`);
      }
    } else if (value.status !== "running") {
      errors.push(`status must be running for non-terminal event ${value.eventType}`);
    }
  }

  return errors;
}

export function assertRunEvent(value: unknown): asserts value is RunEvent {
  const errors = validateRunEvent(value);
  if (errors.length > 0) {
    throw new Error(`invalid canonical run event: ${errors.join("; ")}`);
  }
}

function isPlainObject(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

function isCanonicalIsoTimestamp(value: string): boolean {
  const time = Date.parse(value);
  return Number.isFinite(time) && new Date(time).toISOString() === value;
}

export interface RunSummary {
  runId: string;
  taskId: string;
  actionType: string;
  status: RunStatus;
  createdAt: string;
  startedAt: string | null;
  finishedAt: string | null;
  lastEventSeq: number;
}
