import type { AgentEvent } from "@earendil-works/pi-agent-core";
import { describe, expect, it } from "vitest";
import {
  assertRunEvent,
  validateRunEvent,
  type RunEvent,
} from "../src/runs/events.js";
import { mapPiAgentEvent } from "../src/runs/pi-event-mapper.js";

const VALID_EVENT: RunEvent = {
  eventType: "run_started",
  runId: "run-1",
  seq: 1,
  visibility: "student",
  status: "running",
  message: "已开始处理",
  payload: { taskId: "task-1" },
  createdAt: "2026-10-19T13:00:00.000Z",
};

describe("validateRunEvent", () => {
  it("accepts a canonical envelope", () => {
    expect(validateRunEvent(VALID_EVENT)).toEqual([]);
    expect(() => assertRunEvent(VALID_EVENT)).not.toThrow();
  });

  it.each([
    ["non-object", "not-an-event"],
    ["array", []],
    ["unknown eventType", { ...VALID_EVENT, eventType: "turn_started" }],
    ["empty runId", { ...VALID_EVENT, runId: "  " }],
    ["zero seq", { ...VALID_EVENT, seq: 0 }],
    ["fractional seq", { ...VALID_EVENT, seq: 1.5 }],
    ["unknown visibility", { ...VALID_EVENT, visibility: "public" }],
    ["unknown status", { ...VALID_EVENT, status: "cancelling" }],
    ["empty message", { ...VALID_EVENT, message: "" }],
    ["null payload", { ...VALID_EVENT, payload: null }],
    ["array payload", { ...VALID_EVENT, payload: [] }],
    ["invalid createdAt", { ...VALID_EVENT, createdAt: "2026-10-19" }],
    ["non-terminal with terminal status", { ...VALID_EVENT, status: "completed" }],
    [
      "terminal with wrong status",
      { ...VALID_EVENT, eventType: "run_completed", status: "running" },
    ],
  ])("rejects %s", (_label, value) => {
    expect(validateRunEvent(value).length).toBeGreaterThan(0);
    expect(() => assertRunEvent(value)).toThrow("invalid canonical run event");
  });

  it("accepts terminal envelopes with their matching status", () => {
    for (const [eventType, status] of [
      ["run_completed", "completed"],
      ["run_failed", "failed"],
      ["run_cancelled", "cancelled"],
    ] as const) {
      expect(
        validateRunEvent({
          ...VALID_EVENT,
          eventType,
          status,
          seq: 2,
        }),
      ).toEqual([]);
    }
  });
});

describe("mapPiAgentEvent", () => {
  it("maps agent_start to run_started", () => {
    const event: AgentEvent = { type: "agent_start" };

    expect(mapPiAgentEvent(event)).toEqual({
      eventType: "run_started",
      message: "已开始处理",
      payload: {},
    });
  });

  it("maps tool_execution_start to agent_step_started", () => {
    const event: AgentEvent = {
      type: "tool_execution_start",
      toolCallId: "call-1",
      toolName: "lookup_tool",
      args: { query: "quick sort" },
    };

    expect(mapPiAgentEvent(event)).toEqual({
      eventType: "agent_step_started",
      message: "正在执行：lookup_tool",
      payload: { toolName: "lookup_tool", toolCallId: "call-1" },
    });
  });

  it("maps successful tool_execution_end to agent_step_completed", () => {
    const event: AgentEvent = {
      type: "tool_execution_end",
      toolCallId: "call-1",
      toolName: "lookup_tool",
      result: {},
      isError: false,
      durationMs: 12,
    };

    expect(mapPiAgentEvent(event)).toEqual({
      eventType: "agent_step_completed",
      message: "已完成：lookup_tool",
      payload: {
        toolName: "lookup_tool",
        toolCallId: "call-1",
        isError: false,
        durationMs: 12,
      },
    });
  });

  it("maps failed tool_execution_end to an error message", () => {
    const event: AgentEvent = {
      type: "tool_execution_end",
      toolCallId: "call-2",
      toolName: "lookup_tool",
      result: {},
      isError: true,
    };

    expect(mapPiAgentEvent(event)).toMatchObject({
      eventType: "agent_step_completed",
      message: "执行失败：lookup_tool",
      payload: { toolName: "lookup_tool", isError: true },
    });
  });

  it("leaves turn/message/agent_end events to the registry or ignores them", () => {
    expect(mapPiAgentEvent({ type: "turn_start" })).toBeUndefined();
    expect(mapPiAgentEvent({ type: "agent_end", messages: [] })).toBeUndefined();
  });
});
