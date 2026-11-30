/**
 * Question template pure functions for knowledge structure node explanation.
 *
 * These templates generate visible student messages when a student clicks
 * a knowledge node in the knowledge structure view. The messages are sent
 * to the 学习向导 Leader via the existing conversation flow.
 */

export type KnowledgeNodeKind =
  | "current_node"
  | "prerequisite"
  | "next_node"
  | "related_node";

const TEMPLATES: Record<KnowledgeNodeKind, (label: string) => string> = {
  current_node: (label) =>
    `请结合当前学习节点，解释「${label}」的核心概念、常见误区，以及它和本学习包的关系。`,
  prerequisite: (label) =>
    `请解释为什么「${label}」是当前学习内容的前置知识。如果我这里掌握不牢，会影响哪些理解或题型？`,
  next_node: (label) =>
    `请说明「${label}」和当前学习内容之间的过渡关系。学完当前节点后，我应该如何衔接到它？`,
  related_node: (label) =>
    `请比较「${label}」和当前学习内容的相似点、差异点和容易混淆的地方。`,
};

const FALLBACK_TEMPLATE = TEMPLATES.related_node;
const FALLBACK_LABEL = "这个知识节点";

/**
 * Generate a question text for a knowledge structure node explanation.
 *
 * - Known kinds (current_node, prerequisite, next_node, related_node) use dedicated templates.
 * - Unknown kinds fall back to related_node template.
 * - Empty or missing labels use "这个知识节点" as the display name.
 */
export function generateNodeExplainQuestion(
  kind: string | undefined | null,
  label: string | undefined | null,
): string {
  const normalizedKind = (kind ?? "").trim();
  const normalizedLabel = (label ?? "").trim() || FALLBACK_LABEL;

  const templateFn =
    TEMPLATES[normalizedKind as KnowledgeNodeKind] ?? FALLBACK_TEMPLATE;

  return templateFn(normalizedLabel);
}
