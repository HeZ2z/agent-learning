import { afterEach, describe, expect, it } from "vitest";
import {
  ToolBridgeError,
  createToolBridgeClient,
  type ToolBridgeClient,
} from "../src/tools/bridge-client.js";
import {
  UnknownToolError,
  createAgentTool,
  createAgentTools,
} from "../src/tools/agent-tools.js";
import {
  TOOL_DEFINITIONS,
  TOOL_NAMES,
  type ToolName,
} from "../src/tools/definitions.js";
import { buildRunSpec, createTestAgent } from "./helpers.js";
import {
  respondJson,
  startMockToolServer,
  type MockToolServer,
} from "./tool-bridge-helpers.js";

const RUN_ID = "run-tools-1";
const RUN_TOKEN = "run-token-secret";

const NODE_ID = "00000000-0000-4000-8000-000000000101";
const OTHER_NODE_ID = "00000000-0000-4000-8000-000000000102";
const SESSION_ID = "00000000-0000-4000-8000-000000000103";
const PROFILE_ID = "00000000-0000-4000-8000-000000000104";

interface ExpectedField {
  type: string;
  format?: string;
  additionalProperties?: boolean;
  items?: unknown;
}

interface ExpectedToolContract {
  required: string[];
  properties: Record<string, ExpectedField>;
}

/**
 * Truth table copied from `backend/app/agent_runtime/tool_pool.py`
 * (`ToolDef.input_schema`). A runtime schema change that drifts from this
 * table should be treated as a contract change.
 */
const BACKEND_CONTRACTS: Record<ToolName, ExpectedToolContract> = {
  vector_retrieval_tool: {
    required: ["learning_path_node_id"],
    properties: {
      learning_path_node_id: { type: "string", format: "uuid" },
      query_text: { type: "string" },
      top_k: { type: "integer" },
      allow_one_hop: { type: "boolean" },
    },
  },
  read_learning_session: {
    required: ["learning_session_id"],
    properties: {
      learning_session_id: { type: "string", format: "uuid" },
    },
  },
  read_student_profile: {
    required: ["profile_id"],
    properties: {
      profile_id: { type: "string", format: "uuid" },
    },
  },
  read_learning_path_node: {
    required: ["node_id"],
    properties: {
      node_id: { type: "string", format: "uuid" },
    },
  },
  read_resource_studio_context: {
    required: ["learning_session_id", "learning_path_node_id"],
    properties: {
      learning_session_id: { type: "string", format: "uuid" },
      learning_path_node_id: { type: "string", format: "uuid" },
    },
  },
  create_resource_studio_version: {
    required: ["learning_session_id", "learning_path_node_id", "title", "content"],
    properties: {
      learning_session_id: { type: "string", format: "uuid" },
      learning_path_node_id: { type: "string", format: "uuid" },
      title: { type: "string" },
      content: { type: "object", additionalProperties: true },
      citations: { type: "array" },
      generation_input: { type: "object", additionalProperties: true },
    },
  },
};

const ARGS_BY_TOOL: Record<ToolName, Record<string, unknown>> = {
  vector_retrieval_tool: {
    learning_path_node_id: NODE_ID,
    query_text: "quick sort",
    top_k: 2,
    allow_one_hop: true,
  },
  read_learning_session: { learning_session_id: SESSION_ID },
  read_student_profile: { profile_id: PROFILE_ID },
  read_learning_path_node: { node_id: OTHER_NODE_ID },
  read_resource_studio_context: {
    learning_session_id: SESSION_ID,
    learning_path_node_id: NODE_ID,
  },
  create_resource_studio_version: {
    learning_session_id: SESSION_ID,
    learning_path_node_id: NODE_ID,
    title: "快速排序解释",
    content: { sections: [{ heading: "复杂度", body: "O(n log n)" }] },
    citations: [{ citationId: "citation-1", sourceRef: "segment-1" }],
    generation_input: { agentRunId: RUN_ID, nested: { temperature: 0.2 } },
  },
};

interface JsonSchemaObject {
  type?: string;
  required?: string[];
  properties?: Record<string, ExpectedField>;
}

describe("backend tool definitions", () => {
  it("declares the six backend tools with aligned schemas", () => {
    expect([...TOOL_NAMES].sort()).toEqual(Object.keys(BACKEND_CONTRACTS).sort());

    for (const name of TOOL_NAMES) {
      const definition = TOOL_DEFINITIONS[name];
      const contract = BACKEND_CONTRACTS[name];
      const schema = definition.parameters as unknown as JsonSchemaObject;

      expect(definition.name).toBe(name);
      expect(definition.label.length).toBeGreaterThan(0);
      expect(definition.description.length).toBeGreaterThan(0);
      expect(schema.type).toBe("object");
      expect(schema.required ?? []).toEqual(contract.required);
      expect(Object.keys(schema.properties ?? {}).sort()).toEqual(
        Object.keys(contract.properties).sort(),
      );

      for (const [field, expected] of Object.entries(contract.properties)) {
        const actual = schema.properties?.[field];
        expect(actual, `${name}.${field}`).toMatchObject({ type: expected.type });
        if (expected.format !== undefined) {
          expect(actual?.format).toBe(expected.format);
        }
        if (expected.additionalProperties !== undefined) {
          expect(actual?.additionalProperties).toBe(expected.additionalProperties);
        }
      }

      for (const requiredField of contract.required) {
        if (requiredField.endsWith("_id")) {
          expect(schema.properties?.[requiredField]?.format).toBe("uuid");
        }
      }
    }
  });

  it("keeps optional create fields loose and optional", () => {
    const schema = TOOL_DEFINITIONS.create_resource_studio_version
      .parameters as unknown as JsonSchemaObject;

    expect(schema.required).not.toContain("citations");
    expect(schema.required).not.toContain("generation_input");
    expect(schema.properties?.content).toMatchObject({
      type: "object",
      additionalProperties: true,
    });
    expect(schema.properties?.generation_input).toMatchObject({
      type: "object",
      additionalProperties: true,
    });
    expect(schema.properties?.citations?.type).toBe("array");
  });

  it("constructs pi AgentTool instances for every backend tool", async () => {
    const server = await startMockToolServer();
    try {
      const client = createClient(server.baseUrl, RUN_ID);
      const tools = createAgentTools([...TOOL_NAMES], client);

      expect(tools.map((tool) => tool.name)).toEqual([...TOOL_NAMES]);
      for (const tool of tools) {
        const definition = TOOL_DEFINITIONS[tool.name as ToolName];
        expect(tool.label).toBe(definition.label);
        expect(tool.description).toBe(definition.description);
        expect(tool.parameters).toBe(definition.parameters);
        expect(typeof tool.execute).toBe("function");
      }

      const single = createAgentTool("vector_retrieval_tool", client);
      expect(single.name).toBe("vector_retrieval_tool");
      expect(createAgentTools([], client)).toEqual([]);
    } finally {
      await server.close();
    }
  });

  it("rejects unknown tools and de-duplicates repeated names", async () => {
    const server = await startMockToolServer();
    try {
      const client = createClient(server.baseUrl, RUN_ID);

      expect(() => createAgentTools(["not_a_tool"], client)).toThrow(UnknownToolError);
      expect(() => createAgentTools(["not_a_tool"], client)).toThrow(/not_a_tool/);
      expect(
        createAgentTools(["read_student_profile", "read_student_profile"], client),
      ).toHaveLength(1);
    } finally {
      await server.close();
    }
  });
});

describe("tool bridge pi adapter", () => {
  let server: MockToolServer | undefined;

  afterEach(async () => {
    await server?.close();
    server = undefined;
  });

  it("executes all six tools through the bridge", async () => {
    server = await startMockToolServer({
      handler: (request, response) => {
        const toolName = decodeURIComponent(request.path.split("/").at(-1) ?? "");
        const body = request.body as { args?: unknown };
        respondJson(response, 200, {
          ok: true,
          result: { toolName, args: body.args },
        });
      },
    });
    const client = createClient(server.baseUrl, RUN_ID);
    const tools = createAgentTools([...TOOL_NAMES], client);

    for (const tool of tools) {
      const args = ARGS_BY_TOOL[tool.name as ToolName];
      const result = await tool.execute(`call-${tool.name}`, args);

      expect(result).toEqual({
        content: [
          {
            type: "text",
            text: JSON.stringify({ toolName: tool.name, args }),
          },
        ],
        details: { toolName: tool.name },
      });
    }

    expect(server.requests).toHaveLength(TOOL_NAMES.length);
    TOOL_NAMES.forEach((name, index) => {
      const request = server?.requests[index];
      expect(request?.path).toBe(`/internal/agent-tools/${name}`);
      expect(request?.body).toEqual({ runId: RUN_ID, args: ARGS_BY_TOOL[name] });
    });
  });

  it("is callable by a pi agent through the faux provider", async () => {
    const result = { profileId: PROFILE_ID, displayName: "Ada" };
    server = await startMockToolServer({
      handler: (_request, response) => {
        respondJson(response, 200, { ok: true, result });
      },
    });
    const spec = buildRunSpec({ runId: "run-pi-tool-call" });
    const tool = createAgentTool(
      "read_student_profile",
      createClient(server.baseUrl, spec.runId),
    );
    const agent = createTestAgent(spec, {
      toolCall: { tool, args: { profile_id: PROFILE_ID } },
    });

    await agent.prompt("read the student profile");

    const toolResults = agent.state.messages.filter(
      (message) => message.role === "toolResult",
    );
    expect(toolResults).toHaveLength(1);
    const toolResult = toolResults[0];
    if (!toolResult || toolResult.role !== "toolResult") {
      throw new Error("pi did not record a tool result");
    }
    expect(toolResult.toolName).toBe("read_student_profile");
    expect(toolResult.isError).toBe(false);
    expect(toolResult.content).toEqual([
      { type: "text", text: JSON.stringify(result) },
    ]);
    expect(server.requests[0]?.body).toEqual({
      runId: spec.runId,
      args: { profile_id: PROFILE_ID },
    });
  });

  it("surfaces backend tool failures to pi as tool errors", async () => {
    server = await startMockToolServer({
      handler: (_request, response) => {
        respondJson(response, 200, {
          ok: false,
          error: { code: "profile_not_found", message: "student profile not found" },
        });
      },
    });
    const spec = buildRunSpec({ runId: "run-pi-tool-error" });
    const tool = createAgentTool(
      "read_student_profile",
      createClient(server.baseUrl, spec.runId),
    );
    const agent = createTestAgent(spec, {
      toolCall: { tool, args: { profile_id: PROFILE_ID } },
    });

    await agent.prompt("read the missing profile");

    const toolResult = agent.state.messages.find(
      (message) => message.role === "toolResult",
    );
    if (!toolResult || toolResult.role !== "toolResult") {
      throw new Error("pi did not record a tool result");
    }
    expect(toolResult.isError).toBe(true);
    expect(toolResult.content).toEqual([
      { type: "text", text: "student profile not found" },
    ]);

    await expect(
      tool.execute("direct-call", { profile_id: PROFILE_ID }),
    ).rejects.toBeInstanceOf(ToolBridgeError);
  });
});

function createClient(baseUrl: string, runId: string): ToolBridgeClient {
  return createToolBridgeClient({
    baseUrl,
    runId,
    runToken: RUN_TOKEN,
    timeoutMs: 1_000,
  });
}
