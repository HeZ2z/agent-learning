import type { AgentEvent } from "@earendil-works/pi-agent-core";
import type { RunEventDraft } from "./events.js";

export const RUN_STARTED_MESSAGE = "已开始处理";

/**
 * Maps the pi events that carry product meaning onto canonical run events.
 *
 * Terminal events (`run_completed` / `run_failed` / `run_cancelled`) are not
 * produced here: RunManager decides the terminal outcome after the prompt
 * settles, which guarantees exactly one terminal event per run. `agent_end`
 * and the fine-grained turn/message events are intentionally ignored.
 */
export function mapPiAgentEvent(event: AgentEvent): RunEventDraft | undefined {
  switch (event.type) {
    case "agent_start":
      return {
        eventType: "run_started",
        message: RUN_STARTED_MESSAGE,
        payload: {},
      };
    case "tool_execution_start":
      return toolStepStartedDraft(event.toolName, event.toolCallId);
    case "tool_execution_end":
      return toolStepCompletedDraft(
        event.toolName,
        event.toolCallId,
        event.isError,
        event.durationMs,
      );
    default:
      return undefined;
  }
}

/**
 * Canonical `agent_step_started` draft. Exported so deterministic action tool
 * calls report the same event shape as pi-executed tools.
 */
export function toolStepStartedDraft(
  toolName: string,
  toolCallId: string,
): RunEventDraft {
  return {
    eventType: "agent_step_started",
    message: `正在执行：${toolName}`,
    payload: { toolName, toolCallId },
  };
}

/**
 * Canonical `agent_step_completed` draft. Exported so deterministic action
 * tool calls report the same event shape as pi-executed tools.
 */
export function toolStepCompletedDraft(
  toolName: string,
  toolCallId: string,
  isError: boolean,
  durationMs?: number,
): RunEventDraft {
  return {
    eventType: "agent_step_completed",
    message: isError ? `执行失败：${toolName}` : `已完成：${toolName}`,
    payload: {
      toolName,
      toolCallId,
      isError,
      ...(durationMs === undefined ? {} : { durationMs }),
    },
  };
}
