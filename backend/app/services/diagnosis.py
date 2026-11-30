"""Diagnosis service boundary for v0.1 rapid diagnosis.

Defines the Protocol that separates diagnosis question selection from answer
evaluation, and a deterministic rule-based implementation using a semi-fixed
question bank.
"""

from dataclasses import dataclass
from typing import Protocol

from app.models.runtime import StudentProfile


# ── Question model ──

@dataclass(frozen=True)
class DiagnosisOption:
    value: str
    label: str


@dataclass(frozen=True)
class DiagnosisQuestion:
    question_id: str
    module: str
    knowledge_point_id: str
    question_type: str  # v0.1: "single_choice" only
    prompt: str
    options: list[DiagnosisOption]
    correct_answer: str  # single option value
    explanation: str
    tags: list[str]
    difficulty: str  # "easy" | "medium" | "hard"


# ── Diagnosis result ──

@dataclass(frozen=True)
class DiagnosisProfileUpdate:
    """Incremental profile update from diagnosis — NOT a full draft.

    Other fields (error_mode_stats, style_hint_stats, code_ability,
    analysis_provider) are inherited from the previous profile version.
    """

    knowledge_point_mastery: list[dict[str, object]]
    weak_modules: list[dict[str, object]]
    stuck_point_types: list[dict[str, object]]
    path_planning_hints: dict[str, object]


@dataclass(frozen=True)
class DiagnosisResult:
    score: float
    weak_module_signals: list[dict[str, object]]
    stuck_point_signals: list[dict[str, object]]
    error_mode_tags: list[str]
    profile_update: DiagnosisProfileUpdate


# ── Protocol ──

class DiagnosisService(Protocol):
    provider_name: str

    def select_questions(
        self,
        *,
        module: str,
        profile: StudentProfile,
        count: int,
    ) -> list[DiagnosisQuestion]:
        ...

    def evaluate(
        self,
        *,
        questions: list[DiagnosisQuestion],
        answers: dict[str, str],
        profile: StudentProfile,
    ) -> DiagnosisResult:
        ...


# ── Semi-fixed question bank (v1.0: 5 modules × 18 questions) ──
# Allocation: linear_list=4, stack_queue=3, tree_binary_tree=4, searching=4, sorting=3

_DQ = DiagnosisQuestion
_DO = DiagnosisOption

_DIAGNOSIS_QUESTION_BANK: dict[str, list[DiagnosisQuestion]] = {
    # ── linear_list (4 questions) ──
    "linear_list": [
        _DQ(
            question_id="DQ_lin_001",
            module="linear_list",
            knowledge_point_id="KB/linear_list/sequential_list_ops",
            question_type="single_choice",
            prompt="顺序表中，第 i 个元素地址公式 LOC(ai) = LOC(a1) + (i-1)×L，其中 L 是？",
            options=[
                _DO("A", "每个元素占用的存储单元数"),
                _DO("B", "数组的长度"),
                _DO("C", "元素个数"),
                _DO("D", "起始地址"),
            ],
            correct_answer="A",
            explanation="L 是每个数据元素所占用的存储单元数，顺序表依靠这个公式实现随机存取。",
            tags=["sequential_list", "addressing"],
            difficulty="easy",
        ),
        _DQ(
            question_id="DQ_lin_002",
            module="linear_list",
            knowledge_point_id="KB/linear_list/sequential_list_ops",
            question_type="single_choice",
            prompt="在长度为 n 的顺序表第 i 个位置插入元素，需要移动多少个元素？",
            options=[
                _DO("A", "n - i"),
                _DO("B", "n - i + 1"),
                _DO("C", "i"),
                _DO("D", "n"),
            ],
            correct_answer="B",
            explanation="插入时第 i 到第 n 个元素都需后移一位，共 n-i+1 个元素。",
            tags=["sequential_list", "insertion"],
            difficulty="medium",
        ),
        _DQ(
            question_id="DQ_lin_003",
            module="linear_list",
            knowledge_point_id="KB/linear_list/singly_linked_list_ops",
            question_type="single_choice",
            prompt="单链表中删除结点 p 的后继结点，正确操作是？",
            options=[
                _DO("A", "p.next = p.next.next"),
                _DO("B", "p = p.next.next"),
                _DO("C", "p.next.next = p"),
                _DO("D", "p.next = p"),
            ],
            correct_answer="A",
            explanation="让 p 的 next 指针跳过被删结点，直接指向被删结点的下一个结点。",
            tags=["linked_list", "deletion"],
            difficulty="easy",
        ),
        _DQ(
            question_id="DQ_lin_004",
            module="linear_list",
            knowledge_point_id="KB/linear_list/singly_linked_list_ops",
            question_type="single_choice",
            prompt="单链表与顺序表相比，主要优势是什么？",
            options=[
                _DO("A", "插入删除不需要移动元素"),
                _DO("B", "随机存取更快"),
                _DO("C", "存储密度更高"),
                _DO("D", "查找效率更高"),
            ],
            correct_answer="A",
            explanation="单链表插入删除只需修改指针，不需要像顺序表那样移动大量元素。",
            tags=["linked_list", "comparison"],
            difficulty="medium",
        ),
    ],
    # ── stack_queue (3 questions) ──
    "stack_queue": [
        _DQ(
            question_id="DQ_sq_001",
            module="stack_queue",
            knowledge_point_id="KB/stack_queue/stack_bracket_match",
            question_type="single_choice",
            prompt="括号匹配算法中，遇到左括号时应执行什么操作？",
            options=[
                _DO("A", "压入栈中"),
                _DO("B", "弹出栈顶元素"),
                _DO("C", "忽略"),
                _DO("D", "与栈顶匹配"),
            ],
            correct_answer="A",
            explanation="左括号应压入栈中保存，等待后续右括号来匹配。",
            tags=["stack", "bracket_matching"],
            difficulty="easy",
        ),
        _DQ(
            question_id="DQ_sq_002",
            module="stack_queue",
            knowledge_point_id="KB/stack_queue/stack_bracket_match",
            question_type="single_choice",
            prompt="用栈判断 \"{[(])}\" 是否合法，发现不匹配的时刻是？",
            options=[
                _DO("A", "遇到 ] 时栈顶为 )"),
                _DO("B", "遇到 } 时栈为空"),
                _DO("C", "扫描结束栈非空"),
                _DO("D", "序列长度不是偶数"),
            ],
            correct_answer="A",
            explanation="当遇到 ] 时栈顶是 ) 而不是 [，说明括号不匹配。",
            tags=["stack", "bracket_matching", "edge_case"],
            difficulty="medium",
        ),
        _DQ(
            question_id="DQ_sq_003",
            module="stack_queue",
            knowledge_point_id="KB/stack_queue/queue_level_order",
            question_type="single_choice",
            prompt="二叉树的层次遍历必须使用哪种数据结构？",
            options=[
                _DO("A", "栈"),
                _DO("B", "队列"),
                _DO("C", "数组"),
                _DO("D", "二叉链表"),
            ],
            correct_answer="B",
            explanation="层次遍历按层访问，需要先进先出的队列辅助——先访问的结点其孩子先入队。",
            tags=["queue", "level_order"],
            difficulty="easy",
        ),
    ],
    # ── tree_binary_tree (4 questions, reduced from 7) ──
    "tree_binary_tree": [
        _DQ(
            question_id="DQ_tree_001",
            module="tree_binary_tree",
            knowledge_point_id="KB/tree_binary_tree/preorder_recursive",
            question_type="single_choice",
            prompt="二叉树前序遍历的访问顺序是什么？",
            options=[
                _DO("A", "左子树 → 根 → 右子树"),
                _DO("B", "根 → 左子树 → 右子树"),
                _DO("C", "左子树 → 右子树 → 根"),
                _DO("D", "根 → 右子树 → 左子树"),
            ],
            correct_answer="B",
            explanation="前序遍历：访问根节点 → 递归遍历左子树 → 递归遍历右子树。",
            tags=["preorder", "traversal_order", "base_case"],
            difficulty="easy",
        ),
        _DQ(
            question_id="DQ_tree_002",
            module="tree_binary_tree",
            knowledge_point_id="KB/tree_binary_tree/preorder_recursive",
            question_type="single_choice",
            prompt="二叉树前序序列为 [A, B, C]，中序序列为 [B, A, C]，则后序序列为？",
            options=[
                _DO("A", "[B, C, A]"),
                _DO("B", "[C, B, A]"),
                _DO("C", "[A, C, B]"),
                _DO("D", "[B, A, C]"),
            ],
            correct_answer="A",
            explanation="前序首为根 A，中序中 B | A | C，左子树只有 B，右子树只有 C。后序为左→右→根 = [B, C, A]。",
            tags=["preorder", "inorder", "postorder", "tree_recovery"],
            difficulty="hard",
        ),
        _DQ(
            question_id="DQ_tree_003",
            module="tree_binary_tree",
            knowledge_point_id="KB/tree_binary_tree/inorder_postorder",
            question_type="single_choice",
            prompt="二叉树中序遍历的访问顺序是？",
            options=[
                _DO("A", "根 → 左 → 右"),
                _DO("B", "左 → 根 → 右"),
                _DO("C", "左 → 右 → 根"),
                _DO("D", "根 → 右 → 左"),
            ],
            correct_answer="B",
            explanation="中序遍历：递归遍历左子树 → 访问根节点 → 递归遍历右子树。",
            tags=["inorder", "traversal_order"],
            difficulty="easy",
        ),
        _DQ(
            question_id="DQ_tree_004",
            module="tree_binary_tree",
            knowledge_point_id="KB/tree_binary_tree/threaded_binary_tree",
            question_type="single_choice",
            prompt="线索二叉树中，ltag=1 表示什么？",
            options=[
                _DO("A", "左指针指向左孩子"),
                _DO("B", "左指针指向前驱线索"),
                _DO("C", "该节点没有左子树"),
                _DO("D", "该节点是叶子节点"),
            ],
            correct_answer="B",
            explanation="ltag=1 时，左指针不再指向左孩子，而是指向该节点在中序遍历中的直接前驱。",
            tags=["threaded_tree", "concept", "null_safety"],
            difficulty="medium",
        ),
    ],
    # ── searching (4 questions) ──
    "searching": [
        _DQ(
            question_id="DQ_src_001",
            module="searching",
            knowledge_point_id="KB/searching/sequential_binary_search",
            question_type="single_choice",
            prompt="折半查找的前提条件是什么？",
            options=[
                _DO("A", "查找表必须有序且顺序存储"),
                _DO("B", "查找表必须用链表存储"),
                _DO("C", "查找表可以无序"),
                _DO("D", "查找表必须是散列表"),
            ],
            correct_answer="A",
            explanation="折半查找要求查找表有序且支持随机存取（顺序存储结构），链表无法折半。",
            tags=["binary_search", "precondition"],
            difficulty="easy",
        ),
        _DQ(
            question_id="DQ_src_002",
            module="searching",
            knowledge_point_id="KB/searching/sequential_binary_search",
            question_type="single_choice",
            prompt="在长度为 15 的有序表中折半查找，查找失败时最多比较几次？",
            options=[
                _DO("A", "3"),
                _DO("B", "4"),
                _DO("C", "5"),
                _DO("D", "15"),
            ],
            correct_answer="B",
            explanation="折半查找的判定树高度为 ⌈log₂(15+1)⌉ = 4，查找失败时比较次数不超过树高。",
            tags=["binary_search", "complexity"],
            difficulty="medium",
        ),
        _DQ(
            question_id="DQ_src_003",
            module="searching",
            knowledge_point_id="KB/searching/bst_intro",
            question_type="single_choice",
            prompt="二叉排序树的中序遍历序列有什么特点？",
            options=[
                _DO("A", "递增有序"),
                _DO("B", "递减有序"),
                _DO("C", "层次顺序"),
                _DO("D", "无规律"),
            ],
            correct_answer="A",
            explanation="BST 定义保证左 < 根 < 右，中序遍历（左→根→右）得到递增有序序列。",
            tags=["bst", "inorder", "property"],
            difficulty="easy",
        ),
        _DQ(
            question_id="DQ_src_004",
            module="searching",
            knowledge_point_id="KB/searching/bst_intro",
            question_type="single_choice",
            prompt="在 BST 中插入一个新结点，它一定是？",
            options=[
                _DO("A", "叶子结点"),
                _DO("B", "根结点"),
                _DO("C", "分支结点"),
                _DO("D", "不确定"),
            ],
            correct_answer="A",
            explanation="BST 插入总是从根开始比较，最终落到一个空指针位置，因此新插入结点一定是叶子。",
            tags=["bst", "insertion"],
            difficulty="medium",
        ),
    ],
    # ── sorting (3 questions) ──
    "sorting": [
        _DQ(
            question_id="DQ_srt_001",
            module="sorting",
            knowledge_point_id="KB/sorting/quick_sort",
            question_type="single_choice",
            prompt="快速排序的核心操作是什么？",
            options=[
                _DO("A", "划分（Partition）"),
                _DO("B", "归并（Merge）"),
                _DO("C", "建堆"),
                _DO("D", "折半插入"),
            ],
            correct_answer="A",
            explanation="快速排序通过一趟划分将序列分为左右两部分，再递归排序，划分是核心。",
            tags=["quick_sort", "partition"],
            difficulty="easy",
        ),
        _DQ(
            question_id="DQ_srt_002",
            module="sorting",
            knowledge_point_id="KB/sorting/quick_sort",
            question_type="single_choice",
            prompt="快速排序在什么情况下时间复杂度退化为 O(n²)？",
            options=[
                _DO("A", "待排序序列已经有序"),
                _DO("B", "待排序序列完全逆序"),
                _DO("C", "序列元素全部相等"),
                _DO("D", "以上都会退化"),
            ],
            correct_answer="D",
            explanation="当每次划分都极不均匀（如已排序序列选首元素为基准），递归深度为 n，复杂度退化为 O(n²)。",
            tags=["quick_sort", "worst_case"],
            difficulty="medium",
        ),
        _DQ(
            question_id="DQ_srt_003",
            module="sorting",
            knowledge_point_id="KB/sorting/heap_sort",
            question_type="single_choice",
            prompt="堆排序中建堆操作的时间复杂度是？",
            options=[
                _DO("A", "O(n)"),
                _DO("B", "O(n log n)"),
                _DO("C", "O(n²)"),
                _DO("D", "O(log n)"),
            ],
            correct_answer="A",
            explanation="从最后一个非叶节点开始向下调整，建堆总时间复杂度为 O(n)。排序阶段每次 O(log n)，共 n 次。",
            tags=["heap_sort", "build_heap", "complexity"],
            difficulty="medium",
        ),
    ],
}

# Difficulty ordering for stable selection
_DIFFICULTY_ORDER = {"easy": 0, "medium": 1, "hard": 2}


def _stable_sort(questions: list[DiagnosisQuestion]) -> list[DiagnosisQuestion]:
    """Sort by difficulty (easy → medium → hard), then by question_id."""
    return sorted(
        questions,
        key=lambda q: (_DIFFICULTY_ORDER.get(q.difficulty, 99), q.question_id),
    )


# ── Rule-based implementation ──

class RuleBasedDiagnosisService:
    provider_name = "rule_based"

    def select_questions(
        self,
        *,
        module: str,
        profile: StudentProfile,
        count: int,
    ) -> list[DiagnosisQuestion]:
        """Select questions from the semi-fixed bank for the given module.

        Priority: questions matching low-mastery knowledge points first,
        then fill remaining slots from the bank in stable difficulty order.
        No randomization.
        """
        bank = _DIAGNOSIS_QUESTION_BANK.get(module, [])
        if not bank:
            return []

        selected: list[DiagnosisQuestion] = []
        remaining: list[DiagnosisQuestion] = []

        # Read existing low-mastery knowledge points from profile
        low_mastery_kp_ids: set[str] = set()
        for kp in profile.knowledge_point_mastery:
            if isinstance(kp, dict):
                mastery = kp.get("mastery", 0)
                if isinstance(mastery, (int, float)) and mastery < 0.6:
                    kp_id = kp.get("knowledgePointId", "")
                    if kp_id:
                        low_mastery_kp_ids.add(str(kp_id))

        # Priority: questions touching low-mastery KPs
        for q in _stable_sort(bank):
            if q.knowledge_point_id in low_mastery_kp_ids:
                selected.append(q)

        # Fill remaining with other questions in stable order
        for q in _stable_sort(bank):
            if q not in selected:
                remaining.append(q)

        result = selected + remaining
        return result[:count]

    def evaluate(
        self,
        *,
        questions: list[DiagnosisQuestion],
        answers: dict[str, str],
        profile: StudentProfile,
    ) -> DiagnosisResult:
        """Evaluate single-choice answers against the correct answers.

        Produces weak_module_signals, error_mode_tags, and a
        DiagnosisProfileUpdate for incremental profile merging.
        """
        if not questions:
            return DiagnosisResult(
                score=0.0,
                weak_module_signals=[],
                stuck_point_signals=[],
                error_mode_tags=[],
                profile_update=DiagnosisProfileUpdate(
                    knowledge_point_mastery=[],
                    weak_modules=[],
                    stuck_point_types=[],
                    path_planning_hints={},
                ),
            )

        total = len(questions)
        correct = 0
        correct_kp_ids: set[str] = set()
        incorrect_kp_ids: set[str] = set()
        weak_module_set: set[str] = set()

        for q in questions:
            student_answer = answers.get(q.question_id)
            if student_answer is not None and student_answer.strip().upper() == q.correct_answer.strip().upper():
                correct += 1
                correct_kp_ids.add(q.knowledge_point_id)
            else:
                incorrect_kp_ids.add(q.knowledge_point_id)
                weak_module_set.add(q.module)

        score = correct / total

        # Build knowledge_point_mastery updates from diagnosis
        knowledge_point_mastery: list[dict[str, object]] = []
        for kp_id in sorted(correct_kp_ids | incorrect_kp_ids):
            knowledge_point_mastery.append({
                "knowledgePointId": kp_id,
                "mastery": 0.75 if kp_id in correct_kp_ids else 0.35,
                "confidence": 0.65,
                "evidenceCount": 1,
                "source": "diagnosis",
            })

        # weak_module_signals based on incorrect answers
        weak_module_signals: list[dict[str, object]] = []
        for mod in sorted(weak_module_set):
            weak_module_signals.append({
                "module": mod,
                "confidence": 0.65,
                "source": "diagnosis",
            })

        # stuck_point_signals: if any incorrect answers, flag code-related
        stuck_point_signals: list[dict[str, object]] = []
        if incorrect_kp_ids:
            has_code_kp = any("preorder" in kp or "implementation" in kp for kp in incorrect_kp_ids)
            if has_code_kp:
                stuck_point_signals.append({
                    "type": "code_implementation",
                    "confidence": 0.6,
                    "source": "diagnosis",
                })
            if any("recursion" in q.tags or "base_case" in q.tags for q in questions if q.knowledge_point_id in incorrect_kp_ids):
                stuck_point_signals.append({
                    "type": "recursion_understanding",
                    "confidence": 0.6,
                    "source": "diagnosis",
                })

        # error_mode_tags from incorrect answers
        error_mode_tags: list[str] = []
        from app.models.runtime import ERROR_MODE_TAGS
        valid_tags = set(ERROR_MODE_TAGS)
        for q in questions:
            if q.knowledge_point_id in incorrect_kp_ids:
                if "base_case" in q.tags:
                    tag = "BASE_CASE_MISSING"
                    if tag in valid_tags:
                        error_mode_tags.append(tag)
                if "null_safety" in q.tags:
                    tag = "NULL_SAFETY"
                    if tag in valid_tags:
                        error_mode_tags.append(tag)

        path_planning_hints: dict[str, object] = {
            "needsReplan": True,
            "diagnosisCompleted": True,
            "diagnosisScore": score,
        }

        return DiagnosisResult(
            score=score,
            weak_module_signals=weak_module_signals,
            stuck_point_signals=stuck_point_signals,
            error_mode_tags=error_mode_tags,
            profile_update=DiagnosisProfileUpdate(
                knowledge_point_mastery=knowledge_point_mastery,
                weak_modules=weak_module_signals,
                stuck_point_types=stuck_point_signals,
                path_planning_hints=path_planning_hints,
            ),
        )
