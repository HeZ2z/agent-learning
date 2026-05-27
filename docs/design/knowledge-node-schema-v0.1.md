# v0.1 KnowledgeNode Schema

## Purpose

`KnowledgeNode` is the minimum source-reference unit in the structured knowledge base. It is used by learning-path planning, resource generation, code-lab judging feedback, mistake analysis, and sourceRefs validation.

Algorithm specification nodes and error-pattern explanation nodes share the same reference system. They are distinguished by `type`, not by separate stores.

## Node Types

v0.1 supports at least:

- `concept`
- `algorithm_spec`
- `error_pattern`
- `style_hint`
- `practice_target`

## Minimal Schema

```json
{
  "id": "KB/tree/preorder_recursive",
  "type": "algorithm_spec",
  "module": "tree_binary_tree",
  "title": "二叉树前序遍历递归实现",
  "cognitiveLevel": "application",
  "summary": "使用根、左、右的递归顺序遍历二叉树，并在空节点处返回空列表。",
  "prerequisites": [
    "KB/tree/binary_tree_node",
    "KB/recursion/base_case"
  ],
  "keyPoints": [
    "先访问当前节点",
    "再递归遍历左子树",
    "最后递归遍历右子树",
    "空树返回空列表"
  ],
  "commonPitfalls": [
    "遗漏空节点处理",
    "左右子树递归顺序写反",
    "返回 None 而不是空列表"
  ],
  "sourceRefs": [
    {
      "label": "系统标准知识库：树与二叉树/前序遍历",
      "uri": "internal://kb/tree/preorder_recursive"
    }
  ]
}
```

## Error Pattern Node Example

```json
{
  "id": "KB/error_patterns/base_case_missing",
  "type": "error_pattern",
  "module": "cross_module",
  "title": "缺少递归基例",
  "cognitiveLevel": "application",
  "summary": "递归实现中没有正确处理终止条件，导致空输入、边界输入或递归终止失败。",
  "prerequisites": [
    "KB/recursion/base_case"
  ],
  "keyPoints": [
    "递归函数必须先处理最小输入",
    "树递归中空节点通常是基例",
    "基例返回值必须符合函数输出类型"
  ],
  "commonPitfalls": [
    "访问 root.val 前没有判断 root 是否为空",
    "空树返回 None 而不是 []",
    "递归调用没有收敛到可处理的基例"
  ],
  "sourceRefs": [
    {
      "label": "系统标准知识库：递归错误模式/缺少基例",
      "uri": "internal://kb/error_patterns/base_case_missing"
    }
  ]
}
```

## Validation Rules

- Every `KnowledgeNode.id` must be globally unique.
- Every `sourceRefs` entry on a `ResourceItem` or judge result must resolve to an existing `KnowledgeNode.id`.
- `algorithm_spec` nodes may be used as learning-node anchors.
- `error_pattern` nodes may be used in mistake analysis and code-lab feedback.
- `error_pattern` nodes must not become learning-path modules by themselves.
- `style_hint` nodes may explain passing-but-non-expected implementation styles.
- `style_hint` nodes must not become learning-path modules by themselves.
- `prerequisites` must point to existing `KnowledgeNode.id` values or be empty.

## v0.1 Required Nodes for First Code Lab

- `KB/tree/preorder_recursive`
- `KB/error_patterns/base_case_missing`
- `KB/error_patterns/null_safety`
- `KB/error_patterns/recursion_order_wrong`
- `KB/style_hints/iterative_not_expected`
