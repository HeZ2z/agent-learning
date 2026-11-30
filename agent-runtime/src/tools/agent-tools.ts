import type { AgentTool } from "@earendil-works/pi-agent-core";
import type { ToolBridgeClient } from "./bridge-client.js";
import {
  TOOL_DEFINITIONS,
  getToolDefinition,
  type ToolDefinition,
  type ToolName,
} from "./definitions.js";

/** Raised when a run asks for a tool the runtime does not declare. */
export class UnknownToolError extends Error {
  readonly toolName: string;

  constructor(toolName: string) {
    super(`unknown backend tool: ${toolName}`);
    this.name = "UnknownToolError";
    this.toolName = toolName;
  }
}

/**
 * Adapts one backend tool to pi's AgentTool contract. A thrown
 * ToolBridgeError is recorded by pi as a tool error; successful results are
 * rendered as JSON text for the model with the tool name kept as details.
 */
export function createAgentTool(name: ToolName, client: ToolBridgeClient): AgentTool {
  return buildAgentTool(TOOL_DEFINITIONS[name], client);
}

/**
 * Maps the run's allowed tool names to pi tools. Unknown names fail fast so a
 * backend/runtime contract drift cannot silently drop a granted capability.
 * Duplicate names are registered once.
 */
export function createAgentTools(
  toolNames: readonly string[],
  client: ToolBridgeClient,
): AgentTool[] {
  const tools: AgentTool[] = [];
  const seen = new Set<string>();

  for (const name of toolNames) {
    if (seen.has(name)) {
      continue;
    }
    const definition = getToolDefinition(name);
    if (!definition) {
      throw new UnknownToolError(name);
    }
    tools.push(buildAgentTool(definition, client));
    seen.add(name);
  }

  return tools;
}

function buildAgentTool(definition: ToolDefinition, client: ToolBridgeClient): AgentTool {
  return {
    name: definition.name,
    label: definition.label,
    description: definition.description,
    parameters: definition.parameters,
    execute: async (_toolCallId, params, signal) => {
      const result = await client.callTool(
        definition.name,
        params as Record<string, unknown>,
        signal,
      );
      return {
        content: [{ type: "text", text: JSON.stringify(result) ?? "null" }],
        details: { toolName: definition.name },
      };
    },
  };
}
