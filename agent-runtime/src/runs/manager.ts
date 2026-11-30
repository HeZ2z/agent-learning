import { randomUUID } from "node:crypto";
import type { Agent, AgentEvent } from "@earendil-works/pi-agent-core";
import { contentText } from "@earendil-works/pi-ai";
import type { ActionDependencies, ActionRegistry } from "../actions/types.js";
import { ActionError } from "../actions/types.js";
import {
  createBackendEventReporter,
  type BackendEventReporter,
} from "../events/reporter.js";
import type { Logger } from "../logger.js";
import { findLastAssistantMessage } from "./assistant-message.js";
import {
  DEFAULT_RUN_EVENT_VISIBILITY,
  assertRunEvent,
  isTerminalEventType,
  statusForEvent,
  type RunEvent,
  type RunEventDraft,
  type RunEventPayload,
  type RunEventStatus,
  type RunEventType,
  type RunStatus,
  type RunSummary,
  type TerminalRunEventType,
} from "./events.js";
import {
  RUN_STARTED_MESSAGE,
  mapPiAgentEvent,
  toolStepCompletedDraft,
  toolStepStartedDraft,
} from "./pi-event-mapper.js";
import type { RunSpec } from "./spec.js";

export type RunListener = (event: RunEvent) => void;

const DEFAULT_MAX_CONCURRENT_RUNS = 20;
const DEFAULT_RUN_RETENTION_MS = 900_000;
const DEFAULT_RUN_RETENTION_MAX = 200;
const DEFAULT_EVENT_PAYLOAD_LIMIT_BYTES = 256 * 1024;
const MIN_EVENT_PAYLOAD_LIMIT_BYTES = 1024;
const DEFAULT_SWEEP_INTERVAL_CAP_MS = 60_000;
const DEFAULT_EVENT_REPORTER_FLUSH_TIMEOUT_MS = 5_000;

/**
 * Runtime context handed to the action layer. Actions may report artifacts
 * produced during the run through `emitArtifact`; the runtime owns envelope
 * construction, sequencing, and terminal ordering.
 *
 * `signal` aborts on `POST /cancel` or graceful shutdown and is forwarded to
 * deterministic bridge calls. `runToolStep` executes one such call while
 * emitting the same `agent_step_started` / `agent_step_completed` events as
 * pi-executed tools.
 */
export interface RunContext {
  runId: string;
  taskId: string;
  signal: AbortSignal;
  emitArtifact: (payload: RunEventPayload) => void;
  runToolStep: <T>(
    toolName: string,
    execute: (signal: AbortSignal) => Promise<T>,
  ) => Promise<T>;
}

/** Minimal timer abstraction so retention sweeps are deterministic in tests. */
export interface RunManagerTimer {
  unref?: () => void;
}

export interface RunManagerTimers {
  setInterval: (callback: () => void, intervalMs: number) => RunManagerTimer;
  clearInterval: (timer: RunManagerTimer) => void;
}

export interface RunManagerOptions {
  actions: ActionRegistry;
  dependencies: ActionDependencies;
  logger: Logger;
  now?: () => Date;
  maxConcurrentRuns?: number;
  runRetentionMs?: number;
  runRetentionMax?: number;
  eventPayloadLimitBytes?: number;
  /** 0 disables the periodic sweep; `finish()` still sweeps. */
  sweepIntervalMs?: number;
  timers?: RunManagerTimers;
  /**
   * Builds the optional per-run backend event reporter. The default derives a
   * reporter from `spec.toolBridge`; runs without a tool bridge are not
   * reported, so bootstrap behavior is unchanged. Tests and embedders may
   * override this to inject fetch/logger or disable reporting.
   */
  eventReporterFactory?: (spec: RunSpec) => BackendEventReporter | undefined;
  /**
   * Maximum time `execute()` waits for terminal event delivery before it
   * returns. 0 disables the wait. Defaults to 5s.
   */
  eventReporterFlushTimeoutMs?: number;
}

export interface RunSubscription {
  backlog: RunEvent[];
  terminal: boolean;
  unsubscribe: () => void;
}

/** `duplicate` keeps POST /v1/runs idempotent even when at capacity. */
export type AcceptResult =
  | { created: true }
  | { created: false; reason: "duplicate" | "capacity_exceeded" };

export type CancelResult = "accepted" | "not_found" | "already_terminal";

export type CancellationReason = "cancelled_by_request" | "shutdown";

export type SettlementOutcome = "settled" | "timeout";

/**
 * Raised when a canonical event payload exceeds the configured serialized
 * size limit. The event is never written; the run is failed with
 * `event_payload_too_large` instead of silently truncating the payload.
 */
export class RunEventPayloadTooLargeError extends Error {
  readonly eventType: RunEventType;
  readonly payloadBytes: number;
  readonly limitBytes: number;

  constructor(eventType: RunEventType, payloadBytes: number, limitBytes: number) {
    super(
      `event payload for ${eventType} is ${payloadBytes} bytes; limit is ${limitBytes} bytes`,
    );
    this.name = "RunEventPayloadTooLargeError";
    this.eventType = eventType;
    this.payloadBytes = payloadBytes;
    this.limitBytes = limitBytes;
  }
}

interface RunRecord {
  spec: RunSpec;
  status: RunStatus;
  createdAt: Date;
  startedAt: Date | null;
  finishedAt: Date | null;
  events: RunEvent[];
  listeners: Set<RunListener>;
  agent: Agent | null;
  unsubscribeAgent: (() => void) | null;
  abortController: AbortController;
  runStarted: boolean;
  cancelRequested: boolean;
  cancelReason: CancellationReason;
  terminal: boolean;
  seq: number;
  eventReporter: BackendEventReporter | undefined;
}

const ARTIFACT_CREATED_MESSAGE = "已生成学习产物";

const TERMINAL_MESSAGES: Record<TerminalRunEventType, string> = {
  run_completed: "处理完成",
  run_failed: "处理失败",
  run_cancelled: "已取消处理",
};

const DEFAULT_TIMERS: RunManagerTimers = {
  setInterval: (callback, intervalMs) => {
    const timer = setInterval(callback, intervalMs);
    timer.unref();
    return timer;
  },
  clearInterval: (timer) => {
    clearInterval(timer as NodeJS.Timeout);
  },
};

/**
 * In-memory, bounded run registry. Active runs are capped by
 * `MAX_CONCURRENT_RUNS`; terminal runs are retained for SSE replay until their
 * TTL or the terminal-run count limit is exceeded. After a restart the backend
 * watchdog is responsible for reconciling orphaned runs.
 */
export class RunManager {
  private readonly runs = new Map<string, RunRecord>();
  private readonly actions: ActionRegistry;
  private readonly dependencies: ActionDependencies;
  private readonly logger: Logger;
  private readonly now: () => Date;
  private readonly maxConcurrentRuns: number;
  private readonly runRetentionMs: number;
  private readonly runRetentionMax: number;
  private readonly eventPayloadLimitBytes: number;
  private readonly sweepIntervalMs: number;
  private readonly timers: RunManagerTimers;
  private readonly eventReporterFactory: (spec: RunSpec) => BackendEventReporter | undefined;
  private readonly eventReporterFlushTimeoutMs: number;
  private sweepTimer: RunManagerTimer | null = null;

  constructor(options: RunManagerOptions) {
    this.actions = options.actions;
    this.dependencies = options.dependencies;
    this.logger = options.logger;
    this.now = options.now ?? (() => new Date());
    this.maxConcurrentRuns = options.maxConcurrentRuns ?? DEFAULT_MAX_CONCURRENT_RUNS;
    this.runRetentionMs = options.runRetentionMs ?? DEFAULT_RUN_RETENTION_MS;
    this.runRetentionMax = options.runRetentionMax ?? DEFAULT_RUN_RETENTION_MAX;
    this.eventPayloadLimitBytes = Math.max(
      MIN_EVENT_PAYLOAD_LIMIT_BYTES,
      options.eventPayloadLimitBytes ?? DEFAULT_EVENT_PAYLOAD_LIMIT_BYTES,
    );
    this.timers = options.timers ?? DEFAULT_TIMERS;
    this.sweepIntervalMs =
      options.sweepIntervalMs ?? defaultSweepIntervalMs(this.runRetentionMs);
    this.eventReporterFactory =
      options.eventReporterFactory ??
      ((spec) => defaultEventReporter(spec, this.logger));
    this.eventReporterFlushTimeoutMs =
      options.eventReporterFlushTimeoutMs ?? DEFAULT_EVENT_REPORTER_FLUSH_TIMEOUT_MS;

    if (this.sweepIntervalMs > 0) {
      this.sweepTimer = this.timers.setInterval(() => {
        try {
          this.sweep();
        } catch (error) {
          this.logger.error("run retention sweep failed", {
            reason: describeError(error),
          });
        }
      }, this.sweepIntervalMs);
      this.sweepTimer.unref?.();
    }
  }

  /**
   * Registers a run and starts executing it. Repeating the same runId is a
   * no-op so the endpoint is idempotent, including while the registry is at
   * capacity. A new run beyond the concurrency cap is rejected without being
   * registered.
   */
  accept(spec: RunSpec): AcceptResult {
    if (this.runs.has(spec.runId)) {
      this.logger.info("run already registered; ignoring duplicate", {
        runId: spec.runId,
        taskId: spec.taskId,
      });
      return { created: false, reason: "duplicate" };
    }

    const activeRunCount = this.activeRunCount();
    if (activeRunCount >= this.maxConcurrentRuns) {
      this.logger.warn("run rejected: concurrency capacity exceeded", {
        runId: spec.runId,
        taskId: spec.taskId,
        actionType: spec.actionType,
        activeRunCount,
        maxConcurrentRuns: this.maxConcurrentRuns,
      });
      return { created: false, reason: "capacity_exceeded" };
    }

    const record: RunRecord = {
      spec,
      status: "running",
      createdAt: this.now(),
      startedAt: null,
      finishedAt: null,
      events: [],
      listeners: new Set(),
      agent: null,
      unsubscribeAgent: null,
      abortController: new AbortController(),
      runStarted: false,
      cancelRequested: false,
      cancelReason: "cancelled_by_request",
      terminal: false,
      seq: 0,
      eventReporter: this.createEventReporter(spec),
    };
    this.runs.set(spec.runId, record);
    this.logger.info("run accepted", {
      runId: spec.runId,
      taskId: spec.taskId,
      actionType: spec.actionType,
    });

    void this.execute(record);
    return { created: true };
  }

  has(runId: string): boolean {
    return this.runs.has(runId);
  }

  /** Number of runs in `running` or `cancelling` state. */
  activeRunCount(): number {
    let count = 0;
    for (const record of this.runs.values()) {
      if (record.status === "running" || record.status === "cancelling") {
        count += 1;
      }
    }
    return count;
  }

  list(): RunSummary[] {
    return [...this.runs.values()].map((record) => ({
      runId: record.spec.runId,
      taskId: record.spec.taskId,
      actionType: record.spec.actionType,
      status: record.status,
      createdAt: record.createdAt.toISOString(),
      startedAt: record.startedAt?.toISOString() ?? null,
      finishedAt: record.finishedAt?.toISOString() ?? null,
      lastEventSeq: record.seq,
    }));
  }

  /**
   * Requests cancellation of a run by aborting the active pi Agent. The
   * terminal `run_cancelled` event is emitted after the in-flight prompt
   * settles, so canonical lifecycle ordering stays intact.
   */
  cancel(runId: string): CancelResult {
    return this.requestCancel(runId, "cancelled_by_request");
  }

  /**
   * Aborts every in-flight run with the `shutdown` cancellation reason and
   * returns the affected run ids. Callers should follow with
   * `waitForSettlement()` so `run_cancelled` events reach SSE clients before
   * the process exits.
   */
  beginShutdown(): string[] {
    const activeRunIds: string[] = [];
    for (const [runId, record] of this.runs) {
      if (record.terminal) {
        continue;
      }
      activeRunIds.push(runId);
      this.requestCancel(runId, "shutdown");
    }
    return activeRunIds;
  }

  /**
   * Waits until every listed run is terminal or the timeout elapses. The
   * terminal event (and therefore the prompt settle) must already have
   * happened for a run to count as settled.
   */
  waitForSettlement(
    runIds: readonly string[],
    timeoutMs: number,
  ): Promise<SettlementOutcome> {
    const pending = new Set<string>();
    for (const runId of runIds) {
      const record = this.runs.get(runId);
      if (record && !record.terminal) {
        pending.add(runId);
      }
    }

    if (pending.size === 0) {
      return Promise.resolve("settled");
    }
    if (timeoutMs <= 0) {
      return Promise.resolve("timeout");
    }

    return new Promise<SettlementOutcome>((resolve) => {
      let finished = false;
      let timer: NodeJS.Timeout | undefined;
      const unsubscribers: Array<() => void> = [];

      const complete = (outcome: SettlementOutcome): void => {
        if (finished) {
          return;
        }
        finished = true;
        if (timer !== undefined) {
          clearTimeout(timer);
        }
        for (const unsubscribe of unsubscribers) {
          unsubscribe();
        }
        resolve(outcome);
      };

      for (const runId of [...pending]) {
        const subscription = this.subscribe(runId, 0, (event) => {
          if (!isTerminalEventType(event.eventType)) {
            return;
          }
          pending.delete(runId);
          if (pending.size === 0) {
            complete("settled");
          }
        });

        if (!subscription || subscription.terminal) {
          pending.delete(runId);
          continue;
        }
        unsubscribers.push(subscription.unsubscribe);
      }

      if (pending.size === 0) {
        complete("settled");
        return;
      }

      timer = setTimeout(() => complete("timeout"), timeoutMs);
    });
  }

  /**
   * Reclaims terminal runs that outlived `runRetentionMs` or exceed
   * `runRetentionMax`, oldest terminal run first. Returns the reclaimed ids.
   */
  sweep(): string[] {
    const nowMs = this.now().getTime();
    const reclaimed: string[] = [];

    if (this.runRetentionMs > 0) {
      for (const [runId, record] of this.runs) {
        if (!record.terminal || record.finishedAt === null) {
          continue;
        }
        if (nowMs - record.finishedAt.getTime() >= this.runRetentionMs) {
          this.reclaim(runId, record, "ttl");
          reclaimed.push(runId);
        }
      }
    }

    if (this.runRetentionMax > 0) {
      const terminalRuns: Array<{ runId: string; finishedAt: number }> = [];
      for (const [runId, record] of this.runs) {
        if (!record.terminal) {
          continue;
        }
        terminalRuns.push({
          runId,
          finishedAt: record.finishedAt?.getTime() ?? 0,
        });
      }

      const overflow = terminalRuns.length - this.runRetentionMax;
      if (overflow > 0) {
        // Array#sort is stable, so equally-old runs fall back to insertion
        // order (the oldest accepted run first).
        terminalRuns.sort((left, right) => left.finishedAt - right.finishedAt);
        for (let index = 0; index < overflow; index += 1) {
          const candidate = terminalRuns[index];
          if (!candidate) {
            continue;
          }
          const record = this.runs.get(candidate.runId);
          if (!record) {
            continue;
          }
          this.reclaim(candidate.runId, record, "max");
          reclaimed.push(candidate.runId);
        }
      }
    }

    return reclaimed;
  }

  /** Stops the periodic retention sweep. Safe to call more than once. */
  dispose(): void {
    if (this.sweepTimer !== null) {
      this.timers.clearInterval(this.sweepTimer);
      this.sweepTimer = null;
    }
  }

  /**
   * Adds a listener and returns the replay backlog atomically, so no event can
   * slip between snapshot and subscription. Only events with a greater seq are
   * replayed, which is the reconnect contract for `Last-Event-ID`.
   */
  subscribe(runId: string, afterSeq: number, listener: RunListener): RunSubscription | undefined {
    const record = this.runs.get(runId);
    if (!record) {
      return undefined;
    }

    if (!record.terminal) {
      record.listeners.add(listener);
    }

    return {
      backlog: record.events.filter((event) => event.seq > afterSeq),
      terminal: record.terminal,
      unsubscribe: () => {
        record.listeners.delete(listener);
      },
    };
  }

  private requestCancel(runId: string, reason: CancellationReason): CancelResult {
    const record = this.runs.get(runId);
    if (!record) {
      return "not_found";
    }
    if (record.terminal) {
      return "already_terminal";
    }

    record.cancelReason = reason;
    if (!record.cancelRequested) {
      record.cancelRequested = true;
      record.status = "cancelling";
      this.logger.info("run cancellation requested", { runId, reason });
    }

    try {
      record.abortController.abort();
    } catch (error) {
      this.logger.warn("run abort signal failed", {
        runId,
        reason: describeError(error),
      });
    }

    try {
      record.agent?.abort();
    } catch (error) {
      this.logger.warn("agent abort failed", { runId, reason: describeError(error) });
    }

    return "accepted";
  }

  private async execute(record: RunRecord): Promise<void> {
    record.startedAt = this.now();
    record.status = "running";

    try {
      const context: RunContext = {
        runId: record.spec.runId,
        taskId: record.spec.taskId,
        signal: record.abortController.signal,
        emitArtifact: (payload) => {
          this.emitArtifact(record, payload);
        },
        runToolStep: (toolName, executeTool) =>
          this.runToolStep(record, toolName, executeTool),
      };

      const createAction = this.actions[record.spec.actionType];
      if (!createAction) {
        this.finish(record, "run_failed", {
          code: "unsupported_action",
          message: `unsupported actionType: ${record.spec.actionType}`,
        });
        return;
      }

      const action = createAction(record.spec, context, this.dependencies);
      const agent = action.agent;
      record.agent = agent;
      record.unsubscribeAgent = agent.subscribe((event) => {
        this.handleAgentEvent(record, event);
      });

      if (record.cancelRequested) {
        agent.abort();
        this.finish(record, "run_cancelled", { reason: record.cancelReason });
        return;
      }

      await action.execute(agent);

      if (record.cancelRequested) {
        this.finish(record, "run_cancelled", { reason: record.cancelReason });
        return;
      }

      const assistant = findLastAssistantMessage(agent.state.messages);
      if (!assistant) {
        this.finish(record, "run_failed", {
          code: "missing_assistant_message",
          message: "agent run finished without an assistant message",
        });
        return;
      }
      if (assistant.stopReason === "error") {
        this.finish(record, "run_failed", {
          code: "agent_error",
          message: assistant.errorMessage ?? "agent returned an error",
        });
        return;
      }
      if (assistant.stopReason === "aborted") {
        this.finish(record, "run_failed", {
          code: "agent_aborted",
          message: assistant.errorMessage ?? "agent run was aborted without a cancel request",
        });
        return;
      }

      this.finish(record, "run_completed", {
        output: contentText(assistant.content),
        stopReason: assistant.stopReason,
      });
    } catch (error) {
      if (record.cancelRequested) {
        this.safeFinish(record, "run_cancelled", { reason: record.cancelReason });
      } else if (error instanceof RunEventPayloadTooLargeError) {
        this.safeFinish(record, "run_failed", {
          code: "event_payload_too_large",
          message: error.message,
        });
      } else if (error instanceof ActionError) {
        this.safeFinish(record, "run_failed", {
          code: error.code,
          message: error.message,
        });
      } else {
        this.safeFinish(record, "run_failed", {
          code: "execution_error",
          message: describeError(error),
        });
      }
    } finally {
      record.unsubscribeAgent?.();
      record.unsubscribeAgent = null;
      record.agent = null;
      if (record.terminal) {
        await this.flushEventReporter(record);
      }
    }
  }

  private async runToolStep<T>(
    record: RunRecord,
    toolName: string,
    executeTool: (signal: AbortSignal) => Promise<T>,
  ): Promise<T> {
    this.ensureRunStarted(record);
    const toolCallId = randomUUID();
    const startedAt = Date.now();
    this.emit(record, toolStepStartedDraft(toolName, toolCallId));

    try {
      const result = await executeTool(record.abortController.signal);
      this.emit(
        record,
        toolStepCompletedDraft(toolName, toolCallId, false, Date.now() - startedAt),
      );
      return result;
    } catch (error) {
      this.emit(
        record,
        toolStepCompletedDraft(toolName, toolCallId, true, Date.now() - startedAt),
      );
      throw error;
    }
  }

  private handleAgentEvent(record: RunRecord, event: AgentEvent): void {
    if (record.terminal) {
      return;
    }

    const draft = mapPiAgentEvent(event);
    if (!draft) {
      return;
    }

    this.ensureRunStarted(record);
    if (draft.eventType === "run_started") {
      return;
    }
    this.emit(record, draft);
  }

  /**
   * Emits the single `run_started` event. In the normal path this is triggered
   * by pi's `agent_start`; the fallback keeps the invariant (started first)
   * when an agent fails before emitting any pi event.
   */
  private ensureRunStarted(record: RunRecord): void {
    if (record.runStarted || record.terminal) {
      return;
    }

    record.runStarted = true;
    this.emit(record, {
      eventType: "run_started",
      message: RUN_STARTED_MESSAGE,
      payload: {
        taskId: record.spec.taskId,
        actionType: record.spec.actionType,
        capabilitySet: record.spec.capabilitySet,
        allowedTools: record.spec.allowedTools,
      },
    });
  }

  private emitArtifact(record: RunRecord, payload: RunEventPayload): void {
    if (record.terminal) {
      this.logger.debug("ignoring artifact for terminal run", { runId: record.spec.runId });
      return;
    }
    if (!isPlainObject(payload)) {
      this.logger.warn("ignoring non-object artifact payload", { runId: record.spec.runId });
      return;
    }

    this.ensureRunStarted(record);
    this.emit(record, {
      eventType: "artifact_created",
      message: ARTIFACT_CREATED_MESSAGE,
      payload,
    });
  }

  private finish(
    record: RunRecord,
    type: TerminalRunEventType,
    payload: RunEventPayload,
  ): void {
    if (record.terminal) {
      return;
    }

    this.ensureRunStarted(record);
    // Validate before mutating status/finishedAt so an oversized terminal
    // payload can be downgraded to run_failed without a torn lifecycle.
    this.assertPayloadWithinLimit(record, type, payload);
    record.status = statusForEvent(type);
    record.finishedAt = this.now();
    this.emit(record, {
      eventType: type,
      message: TERMINAL_MESSAGES[type],
      payload,
    });
    record.listeners.clear();

    const fields = {
      runId: record.spec.runId,
      taskId: record.spec.taskId,
      status: record.status,
    };
    if (type === "run_failed") {
      this.logger.error("run failed", { ...fields, reason: String(payload.message ?? "unknown") });
    } else {
      this.logger.info(type === "run_completed" ? "run completed" : "run cancelled", fields);
    }

    this.sweep();
  }

  /**
   * Finalizes a failed/cancelled run without letting a secondary failure
   * escape the async executor. The fallback marks the run terminal so the
   * registry can still reclaim it.
   */
  private safeFinish(
    record: RunRecord,
    type: TerminalRunEventType,
    payload: RunEventPayload,
  ): void {
    try {
      this.finish(record, type, payload);
    } catch (error) {
      this.logger.error("failed to finalize run", {
        runId: record.spec.runId,
        taskId: record.spec.taskId,
        status: type,
        reason: describeError(error),
      });
      if (!record.terminal) {
        record.terminal = true;
        record.status = statusForEvent(type);
        record.finishedAt = this.now();
        record.listeners.clear();
        this.sweep();
      }
    }
  }

  private emit(record: RunRecord, draft: RunEventDraft): void {
    if (record.terminal) {
      return;
    }

    this.assertPayloadWithinLimit(record, draft.eventType, draft.payload);

    const terminal = isTerminalEventType(draft.eventType);
    let status: RunEventStatus = "running";
    if (isTerminalEventType(draft.eventType)) {
      status = statusForEvent(draft.eventType);
    }

    const seq = record.seq + 1;
    const event: RunEvent = {
      eventType: draft.eventType,
      runId: record.spec.runId,
      seq,
      visibility: draft.visibility ?? DEFAULT_RUN_EVENT_VISIBILITY,
      status,
      message: draft.message,
      payload: draft.payload ?? {},
      createdAt: this.now().toISOString(),
    };
    assertRunEvent(event);
    record.seq = seq;
    record.events.push(event);
    this.reportEvent(record, event);

    // Mark terminal before notifying listeners so re-entrant emissions from a
    // listener cannot append another event after the terminal one.
    if (terminal) {
      record.terminal = true;
    }

    for (const listener of [...record.listeners]) {
      try {
        listener(event);
      } catch (error) {
        this.logger.warn("run event listener failed", {
          runId: record.spec.runId,
          reason: describeError(error),
        });
      }
    }

    if (terminal) {
      record.listeners.clear();
    }
  }

  private createEventReporter(spec: RunSpec): BackendEventReporter | undefined {
    try {
      return this.eventReporterFactory(spec);
    } catch (error) {
      this.logger.warn("event reporter initialization failed", {
        runId: spec.runId,
        reason: describeError(error),
      });
      return undefined;
    }
  }

  /**
   * Hands one canonical event to the backend reporter. Reporting is
   * best-effort: a faulty reporter must never break emission or the run.
   */
  private reportEvent(record: RunRecord, event: RunEvent): void {
    const reporter = record.eventReporter;
    if (!reporter) {
      return;
    }
    try {
      reporter.report(event);
    } catch (error) {
      this.logger.warn("event reporter rejected canonical event", {
        runId: record.spec.runId,
        eventType: event.eventType,
        reason: describeError(error),
      });
    }
  }

  /**
   * Waits for the terminal event to settle before `execute()` returns, bounded
   * by `eventReporterFlushTimeoutMs` so an unreachable backend cannot keep a
   * run executor pending. Eventually the best-effort packets continue on their
   * own; the backend event log remains the persistence authority.
   */
  private async flushEventReporter(record: RunRecord): Promise<void> {
    const reporter = record.eventReporter;
    if (!reporter) {
      return;
    }
    const timeoutMs = this.eventReporterFlushTimeoutMs;
    if (timeoutMs <= 0) {
      return;
    }

    let timer: NodeJS.Timeout | undefined;
    const timedOut = new Promise<"timeout">((resolve) => {
      timer = setTimeout(() => resolve("timeout"), timeoutMs);
      timer.unref?.();
    });
    const flushed = reporter.flush().then(
      () => "flushed" as const,
      (error: unknown) => {
        this.logger.warn("event reporter flush failed", {
          runId: record.spec.runId,
          reason: describeError(error),
        });
        return "failed" as const;
      },
    );

    try {
      const outcome = await Promise.race([flushed, timedOut]);
      if (outcome === "timeout") {
        this.logger.warn("event reporter flush timed out", {
          runId: record.spec.runId,
          timeoutMs,
        });
      }
    } finally {
      if (timer !== undefined) {
        clearTimeout(timer);
      }
    }
  }

  private assertPayloadWithinLimit(
    record: RunRecord,
    eventType: RunEventType,
    payload: RunEventPayload | undefined,
  ): void {
    const serialized = JSON.stringify(payload ?? {});
    const payloadBytes = serialized === undefined ? 0 : Buffer.byteLength(serialized, "utf8");
    if (payloadBytes <= this.eventPayloadLimitBytes) {
      return;
    }

    this.logger.error("run event payload exceeds limit", {
      runId: record.spec.runId,
      eventType,
      payloadBytes,
      limitBytes: this.eventPayloadLimitBytes,
    });
    throw new RunEventPayloadTooLargeError(
      eventType,
      payloadBytes,
      this.eventPayloadLimitBytes,
    );
  }

  private reclaim(
    runId: string,
    record: RunRecord,
    reason: "ttl" | "max",
  ): void {
    record.events.length = 0;
    record.listeners.clear();
    record.unsubscribeAgent?.();
    record.unsubscribeAgent = null;
    record.agent = null;
    this.runs.delete(runId);
    this.logger.info("run removed from registry", {
      runId,
      taskId: record.spec.taskId,
      reason,
      ...(reason === "ttl"
        ? { retentionMs: this.runRetentionMs }
        : { retentionMax: this.runRetentionMax }),
    });
  }
}

function defaultSweepIntervalMs(runRetentionMs: number): number {
  if (runRetentionMs <= 0) {
    return 0;
  }
  return Math.max(100, Math.min(runRetentionMs, DEFAULT_SWEEP_INTERVAL_CAP_MS));
}

/**
 * Canonical events are reported through the same run-scoped backend connection
 * as tool calls. Without `toolBridge` (bootstrap) the run stays local.
 */
function defaultEventReporter(
  spec: RunSpec,
  logger: Logger,
): BackendEventReporter | undefined {
  if (!spec.toolBridge) {
    return undefined;
  }
  return createBackendEventReporter({
    baseUrl: spec.toolBridge.baseUrl,
    runId: spec.runId,
    runToken: spec.toolBridge.runToken,
    logger,
  });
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
