import { Type, type TSchema } from "typebox";

/**
 * The six domain tools implemented by the backend tool pool. The runtime only
 * declares schemas and bridges execution; all domain logic and authorization
 * remain in the backend.
 */
export const TOOL_NAMES = [
  "vector_retrieval_tool",
  "read_learning_session",
  "read_student_profile",
  "read_learning_path_node",
  "read_resource_studio_context",
  "create_resource_studio_version",
] as const;

export type ToolName = (typeof TOOL_NAMES)[number];

export interface ToolDefinition<TParameters extends TSchema = TSchema> {
  readonly name: ToolName;
  readonly label: string;
  readonly description: string;
  readonly parameters: TParameters;
}

/**
 * Parameter schemas mirror the backend's `ToolDef.input_schema` entries in
 * `app/agent_runtime/tool_pool.py`. Optional fields stay optional and loose
 * object shapes are used where the backend owns the inner structure.
 */
export const TOOL_DEFINITIONS = {
  vector_retrieval_tool: {
    name: "vector_retrieval_tool",
    label: "学习来源检索",
    description:
      "Retrieve trusted learning source citations anchored at the current node.",
    parameters: Type.Object({
      learning_path_node_id: uuid("Learning path node UUID that anchors retrieval."),
      query_text: Type.Optional(
        Type.String({ description: "Natural-language retrieval query." }),
      ),
      top_k: Type.Optional(
        Type.Integer({
          description: "Maximum number of citations to return.",
          default: 5,
        }),
      ),
      allow_one_hop: Type.Optional(
        Type.Boolean({
          description:
            "Whether prerequisite or same-module one-hop sources may be included.",
          default: true,
        }),
      ),
    }),
  },
  read_learning_session: {
    name: "read_learning_session",
    label: "读取学习会话",
    description: "Read a learning session by ID.",
    parameters: Type.Object({
      learning_session_id: uuid("Learning session UUID."),
    }),
  },
  read_student_profile: {
    name: "read_student_profile",
    label: "读取学生画像",
    description: "Read a student profile by ID.",
    parameters: Type.Object({
      profile_id: uuid("Student profile UUID."),
    }),
  },
  read_learning_path_node: {
    name: "read_learning_path_node",
    label: "读取学习路径节点",
    description: "Read a learning path node by ID.",
    parameters: Type.Object({
      node_id: uuid("Learning path node UUID."),
    }),
  },
  read_resource_studio_context: {
    name: "read_resource_studio_context",
    label: "读取资源工作室上下文",
    description: "Read the resource studio context for a given node and session.",
    parameters: Type.Object({
      learning_session_id: uuid("Learning session UUID."),
      learning_path_node_id: uuid("Learning path node UUID."),
    }),
  },
  create_resource_studio_version: {
    name: "create_resource_studio_version",
    label: "创建资源工作室版本",
    description: "Create a new version (concept_explanation) in Resource Studio.",
    parameters: Type.Object({
      learning_session_id: uuid("Learning session UUID."),
      learning_path_node_id: uuid("Learning path node UUID."),
      title: Type.String({ description: "Version title." }),
      content: looseObject(
        "Structured concept explanation content; the backend owns this shape.",
      ),
      citations: Type.Optional(
        Type.Array(looseObject("A citation object returned by the retrieval tool."), {
          description: "Citations attached to this version.",
        }),
      ),
      generation_input: Type.Optional(
        looseObject("Generation trace metadata; the backend owns this shape."),
      ),
    }),
  },
} satisfies Record<ToolName, ToolDefinition>;

export function isToolName(value: string): value is ToolName {
  return (TOOL_NAMES as readonly string[]).includes(value);
}

export function getToolDefinition(name: string): ToolDefinition | undefined {
  return isToolName(name) ? TOOL_DEFINITIONS[name] : undefined;
}

function uuid(description: string) {
  return Type.String({ format: "uuid", description });
}

function looseObject(description: string) {
  return Type.Object({}, { additionalProperties: true, description });
}
