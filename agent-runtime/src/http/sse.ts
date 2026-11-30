import type { CompletionUsage } from "../completions/types.js";
import type { RunEvent } from "../runs/events.js";

/**
 * Canonical SSE frame: `id` is the run-scoped seq, `event` is the canonical
 * eventType, and `data` is the full canonical envelope.
 */
export function formatRunEvent(event: RunEvent): string {
  return `id: ${event.seq}\nevent: ${event.eventType}\ndata: ${JSON.stringify(event)}\n\n`;
}

/**
 * Keepalive frame. It has no `id`/seq and is never appended to run history.
 */
export function formatHeartbeat(runId: string, timestamp: string): string {
  return `event: heartbeat\ndata: ${JSON.stringify({
    type: "heartbeat",
    runId,
    timestamp,
  })}\n\n`;
}

/** Internal provider completion stream frame. */
export function formatCompletionDelta(text: string): string {
  return `event: delta\ndata: ${JSON.stringify({ text })}\n\n`;
}

/** Final frame of a successful internal provider completion stream. */
export function formatCompletionDone(
  finishReason: string,
  usage: CompletionUsage | undefined,
): string {
  const payload: { finishReason: string; usage?: CompletionUsage } = { finishReason };
  if (usage !== undefined) {
    payload.usage = usage;
  }
  return `event: done\ndata: ${JSON.stringify(payload)}\n\n`;
}

/** Terminal error frame; the message never includes provider details. */
export function formatCompletionError(message: string): string {
  return `event: error\ndata: ${JSON.stringify({ code: "provider_error", message })}\n\n`;
}
