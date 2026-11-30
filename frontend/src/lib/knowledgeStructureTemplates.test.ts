import { describe, expect, it } from "vitest";
import {
  generateNodeExplainQuestion,
  type KnowledgeNodeKind,
} from "./knowledgeStructureTemplates";

describe("generateNodeExplainQuestion", () => {
  const knownKinds: KnowledgeNodeKind[] = [
    "current_node",
    "prerequisite",
    "next_node",
    "related_node",
  ];

  it.each(knownKinds)("generates template for known kind: %s", (kind) => {
    const result = generateNodeExplainQuestion(kind, "二叉树");
    expect(result).toBeTruthy();
    expect(result).toContain("二叉树");
    expect(result.length).toBeGreaterThan(5);
  });

  it("uses current_node template for current_node kind", () => {
    const result = generateNodeExplainQuestion("current_node", "线性表");
    expect(result).toContain("当前学习节点");
    expect(result).toContain("线性表");
  });

  it("uses prerequisite template for prerequisite kind", () => {
    const result = generateNodeExplainQuestion("prerequisite", "递归");
    expect(result).toContain("前置知识");
    expect(result).toContain("递归");
  });

  it("uses next_node template for next_node kind", () => {
    const result = generateNodeExplainQuestion("next_node", "图遍历");
    expect(result).toContain("过渡关系");
    expect(result).toContain("图遍历");
  });

  it("uses related_node template for related_node kind", () => {
    const result = generateNodeExplainQuestion("related_node", "排序算法");
    expect(result).toContain("相似点");
    expect(result).toContain("排序算法");
  });

  it("falls back to related_node template for unknown kind", () => {
    const result = generateNodeExplainQuestion("unknown_kind", "堆");
    expect(result).toContain("相似点");
    expect(result).toContain("堆");
  });

  it("falls back to related_node template for empty kind", () => {
    const result = generateNodeExplainQuestion("", "哈希表");
    expect(result).toContain("相似点");
    expect(result).toContain("哈希表");
  });

  it("falls back to related_node template for null kind", () => {
    const result = generateNodeExplainQuestion(null, "哈希表");
    expect(result).toContain("相似点");
    expect(result).toContain("哈希表");
  });

  it("falls back to related_node template for undefined kind", () => {
    const result = generateNodeExplainQuestion(undefined, "哈希表");
    expect(result).toContain("相似点");
    expect(result).toContain("哈希表");
  });

  it("uses fallback label when label is empty", () => {
    const result = generateNodeExplainQuestion("current_node", "");
    expect(result).toContain("这个知识节点");
  });

  it("uses fallback label when label is null", () => {
    const result = generateNodeExplainQuestion("prerequisite", null);
    expect(result).toContain("这个知识节点");
  });

  it("uses fallback label when label is undefined", () => {
    const result = generateNodeExplainQuestion("next_node", undefined);
    expect(result).toContain("这个知识节点");
  });

  it("uses fallback label when label is whitespace only", () => {
    const result = generateNodeExplainQuestion("related_node", "   ");
    expect(result).toContain("这个知识节点");
  });

  it("trims whitespace from kind", () => {
    const result = generateNodeExplainQuestion("  current_node  ", "树");
    expect(result).toContain("当前学习节点");
    expect(result).toContain("树");
  });

  it("trims whitespace from label", () => {
    const result = generateNodeExplainQuestion("prerequisite", "  栈  ");
    expect(result).toContain("栈");
  });

  it("produces different text for each known kind", () => {
    const results = knownKinds.map((kind) =>
      generateNodeExplainQuestion(kind, "测试节点"),
    );
    const unique = new Set(results);
    expect(unique.size).toBe(knownKinds.length);
  });
});
