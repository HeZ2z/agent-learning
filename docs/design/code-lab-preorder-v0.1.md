# v0.1 Code Lab Prototype: Binary Tree Preorder Traversal

## Purpose

This code lab is the first gate for proving code-level learning evidence in the v0.1 happy path. It must be implemented and verified before the first happy path can pass acceptance.

## Resource Type

`code_lab`

## Title

二叉树前序遍历函数补全

## Prompt

给定一棵二叉树的根节点 `root`，请你补全 `preorder_traversal` 函数，返回该二叉树的前序遍历结果。

前序遍历顺序：

1. 访问当前节点
2. 遍历左子树
3. 遍历右子树

请优先按照递归思路完成实现。

## Provided Node Definition

```python
class TreeNode:
    def __init__(self, val=0, left=None, right=None):
        self.val = val
        self.left = left
        self.right = right
```

## Function Signature

```python
def preorder_traversal(root):
```

The prompt may display type intent such as `Optional[TreeNode]` and `List[int]`, but the runtime wrapper does not require student submissions to resolve those names.
The platform provides `TreeNode`, the function wrapper when needed, and all test code.
Students must submit either a complete `preorder_traversal(root)` function definition or the function body only.

## Input

- `root` 表示二叉树根节点。
- 当二叉树为空时，`root = None`。

## Output

- 返回一个 `List[int]`，表示前序遍历得到的节点值序列。
- 如果输入为空树，返回空列表 `[]`。

## Examples

```python
root = TreeNode(1, TreeNode(2), TreeNode(3))
# expected: [1, 2, 3]

root = None
# expected: []
```

## Requirements

- 返回结果必须严格符合前序遍历顺序。
- 教学期望是递归实现。
- 如果学生提交能通过测试的迭代实现，判题仍通过，但返回 `ITERATIVE_NOT_EXPECTED` 风格提示标签。
- 学生可以提交完整函数定义或纯函数体；后端必须规范化成同一个 `preorder_traversal(root)` 可执行单元后判题。
- 学生不应提交 `TreeNode` 类定义、typing 依赖、测试代码或完整程序。
- 前端必须支持多行代码输入。
- 后端必须持久化学生提交的原始代码字符串。
- 后端必须持久化服务端生成的规范化代码、输入形态和规范化版本；判题只执行规范化代码。

## Test Cases

| id | kind | input | expected |
| --- | --- | --- | --- |
| `standard_tree` | standard | `TreeNode(1, TreeNode(2), TreeNode(3))` | `[1, 2, 3]` |
| `empty_tree` | mutation | `None` | `[]` |
| `right_skewed_tree` | mutation | `TreeNode(1, None, TreeNode(2, None, TreeNode(3)))` | `[1, 2, 3]` |

All test cases must pass for `passed=true`. Any failed test case makes `passed=false`.

## Error Mode Tags

The judge must return predefined tags only. Free-text tags are not allowed.
The global error-mode enum is a vocabulary, not the allowed return set for every code lab. This preorder code lab may only return the tags listed in this section.

| tag | meaning | initial detection rule |
| --- | --- | --- |
| `BASE_CASE_MISSING` | 缺少递归基例 | Empty-tree handling is absent or recursion fails due to missing base case. |
| `RECURSION_ORDER_WRONG` | 递归顺序错误 | Output contains expected values but order differs from preorder, such as right-before-left. |
| `NULL_SAFETY` | 未处理空节点/空指针 | `empty_tree` raises an exception or returns `None`. |

Global profile schema must also support at least `OFF_BY_ONE` and `COMPLEXITY_WRONG`, even if this first code lab does not commonly trigger them.
The preorder judge must not return `OFF_BY_ONE` or `COMPLEXITY_WRONG` unless a future version explicitly adds those tags to this code lab's allowed set.

## Style Hints

`styleHints` captures passing submissions whose implementation style differs from the teaching expectation. Style hints are not failure reasons and must not appear in `errorModeTags`.

| tag | meaning | initial detection rule |
| --- | --- | --- |
| `ITERATIVE_NOT_EXPECTED` | 使用了非期望的迭代风格 | Submission passes tests but appears to use explicit stack/loop instead of recursion. |

## Source Refs

Every returned judge result and generated feedback must include source refs.

Required refs for this code lab:

- `KB/tree/preorder_recursive`
- `KB/error_patterns/base_case_missing`
- `KB/error_patterns/null_safety`
- `KB/error_patterns/recursion_order_wrong`

When `ITERATIVE_NOT_EXPECTED` is returned, add:

- `KB/style_hints/iterative_not_expected`

## Judge Result Schema

```json
{
  "passed": false,
  "failedCases": ["empty_tree"],
  "errorModeTags": ["NULL_SAFETY"],
  "styleHints": [],
  "sourceRefs": [
    "KB/tree/preorder_recursive",
    "KB/error_patterns/null_safety"
  ]
}
```

## Judge Flow

1. Receive the student's raw code string and persist it with the code-lab submission.
2. Detect whether the raw code is a single complete `preorder_traversal` function definition or a function body.
3. Normalize the accepted input into one executable `def preorder_traversal(root):` unit and record the normalizer version.
4. Build the provided `TreeNode` runtime and test wrapper around the normalized submission.
5. Execute `preorder_traversal` independently against `standard_tree`, `empty_tree`, and `right_skewed_tree`.
6. Compare returned lists strictly by value and order.
7. If any case fails, set `passed=false` and include every failed case id.
8. Map failures to predefined `errorModeTags`.
9. If all cases pass and the implementation appears iterative, return `ITERATIVE_NOT_EXPECTED` in `styleHints` without changing `passed=true`.
10. Return `passed`, `failedCases`, `errorModeTags`, `styleHints`, and `sourceRefs`.

## Acceptance

This prototype is accepted only when:

- The frontend can capture and submit multi-line student code.
- The backend stores the raw submitted code.
- The backend accepts both complete function definitions and function bodies, then judges only the normalized executable function.
- The backend stores the normalized executable function, detected input mode, and normalizer version as immutable submission snapshot data.
- The judge runs all three test cases.
- The response includes `passed`, `failedCases`, `errorModeTags`, `styleHints`, and `sourceRefs`.
- The profile analysis agent consumes `errorModeTags` as error evidence and treats `styleHints` as style evidence.
