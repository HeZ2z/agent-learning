"""Build certified-material RAG segments from the repository-local for-rag files.

The output is an intermediate JSONL file for review before embeddings are
generated. It deliberately does not write to the runtime database.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable

from docx import Document
from pypdf import PdfReader


PROJECT_ROOT = Path(__file__).resolve().parents[2]
BACKEND_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_INPUT_DIR = BACKEND_ROOT / "course_fact_source" / "for-rag"
DEFAULT_OUTPUT = (
    BACKEND_ROOT
    / "course_fact_source"
    / "certified_materials"
    / "for_rag_segments.jsonl"
)
DEFAULT_MANIFEST = BACKEND_ROOT / "course_fact_source" / "for_rag_manifest.json"

TEXTBOOK_CHAPTER_MODULES = [
    (range(12, 62), "linear_list"),
    (range(62, 110), "stack_queue"),
    (range(110, 212), "tree_binary_tree"),
    (range(212, 292), "graph"),
    (range(292, 350), "searching"),
    (range(350, 413), "sorting"),
]

WATERMARK_RE = re.compile(r"(?:王道计算机考研\s*)+")
DOT_LEADER_RE = re.compile(r"[．.。·•]{4,}")
SPACE_RE = re.compile(r"\s+")
CJK_RE = r"\u3400-\u4dbf\u4e00-\u9fff"
CJK_BETWEEN_SPACE_RE = re.compile(rf"(?<=[{CJK_RE}])\s+(?=[{CJK_RE}])")
CJK_BEFORE_PUNCT_SPACE_RE = re.compile(rf"(?<=[{CJK_RE}])\s+(?=[，。；：！？、）】》])")
CJK_AFTER_PUNCT_SPACE_RE = re.compile(rf"(?<=[（【《])\s+(?=[{CJK_RE}])")
SITE_NOISE_RE = re.compile(
    r"(?:w\s*\.?\s*){0,3}c\s*\.?\s*s\s*k\s*a\s*o\s*y\s*a\s*n\s*\.?\s*c\s*o\s*m",
    re.IGNORECASE,
)
DOMAIN_FRAGMENT_RE = re.compile(
    r"(?:ln\s*)?\.?\s*c\s*o\s*m\b|\bc\s*o\s*m\b",
    re.IGNORECASE,
)
CODE_TOKEN_FIXES = (
    (re.compile(r"\bElemTy\s+pe\b"), "ElemType"),
    (re.compile(r"\bMaxSiz\s+e\b"), "MaxSize"),
    (re.compile(r"\bm\s+alloc\b"), "malloc"),
    (re.compile(r"\bsiz\s+eof\b"), "sizeof"),
    (re.compile(r"\bret\s+urn\b"), "return"),
    (re.compile(r"\bfa\s+lse\b"), "false"),
    (re.compile(r"\btru\s+e\b"), "true"),
    (re.compile(r"\bL\.\s*da\s*ta\b"), "L.data"),
    (re.compile(r"\bp\s*-\s*>\s*next\b"), "p->next"),
    (re.compile(r"\bLinkLis\s+t\b"), "LinkList"),
)
OCR_WORD_FIXES = {
    "容鼠": "容量",
    "变鼠": "变量",
    "变犹": "变量",
    "变扯": "变量",
    "砓大": "最大",
    "砐大": "最大",
}
HEADER_FOOTER_RE = re.compile(
    r"^(?:\d{1,3}\s+2026年数据结构考研复习指导|第[0-9一二三四五六七八九十]+章[^，。；：！？]{0,30}\s+\d{1,3})\s+"
)


@dataclass
class PageText:
    page: int
    text: str


@dataclass
class TextSpan:
    text: str
    page_start: int
    page_end: int
    start: int
    end: int


@dataclass(frozen=True)
class SourceSpec:
    file_name: str
    source_id: str
    source_kind: str
    title: str


def _require_manifest_str(raw: dict[str, object], field: str) -> str:
    value = raw.get(field)
    if not isinstance(value, str) or not value:
        raise ValueError(f"manifest source field {field} must be a non-empty string")
    return value


def load_manifest(path: Path) -> list[SourceSpec]:
    raw = json.loads(path.read_text(encoding="utf-8"))
    sources = raw.get("sources") if isinstance(raw, dict) else None
    if not isinstance(sources, list):
        raise ValueError("manifest must contain a sources array")

    specs: list[SourceSpec] = []
    for source in sources:
        if not isinstance(source, dict):
            raise ValueError("manifest sources must be objects")
        specs.append(
            SourceSpec(
                file_name=_require_manifest_str(source, "fileName"),
                source_id=_require_manifest_str(source, "sourceId"),
                source_kind=_require_manifest_str(source, "sourceKind"),
                title=_require_manifest_str(source, "title"),
            )
        )

    duplicate_names = {
        spec.file_name
        for spec in specs
        if sum(item.file_name == spec.file_name for item in specs) > 1
    }
    if duplicate_names:
        raise ValueError(f"manifest has duplicate fileName values: {sorted(duplicate_names)}")
    return specs


def clean_ocr_text(text: str) -> str:
    """Apply conservative cleanup that is safe before human review."""
    text = WATERMARK_RE.sub(" ", text)
    text = SITE_NOISE_RE.sub(" ", text)
    text = re.sub(r"cskaoyan", " ", text, flags=re.IGNORECASE)
    text = DOMAIN_FRAGMENT_RE.sub(" ", text)
    text = text.replace("\u3000", " ")
    text = text.replace("笫", "第")
    text = text.replace("丨", "1")
    text = text.replace("�", " ")
    text = text.replace("／／", "//")
    text = text.replace("＃define", "#define")
    text = text.replace("＃ define", "#define")
    text = text.replace("© o", " ")
    text = text.replace("＠", " ")
    for pattern, replacement in CODE_TOKEN_FIXES:
        text = pattern.sub(replacement, text)
    for wrong, right in OCR_WORD_FIXES.items():
        text = text.replace(wrong, right)
    text = DOT_LEADER_RE.sub(" ", text)
    text = SPACE_RE.sub(" ", text)
    text = HEADER_FOOTER_RE.sub("", text)
    text = CJK_BETWEEN_SPACE_RE.sub("", text)
    text = CJK_BEFORE_PUNCT_SPACE_RE.sub("", text)
    text = CJK_AFTER_PUNCT_SPACE_RE.sub("", text)
    text = re.sub(r"第\s*([0-9一二三四五六七八九十]+)\s*章", r"第\1章", text)
    text = re.sub(r"([0-9]{4})\s+年", r"\1年", text)
    text = re.sub(r"(?<=\s)8(?=\.\s*[A-Z(（])", "B", text)
    text = re.sub(r"(?:^|\s)[。o·O0]{2,}(?=\s|$)", " ", text)
    text = SPACE_RE.sub(" ", text)
    return text.strip()


def content_hash(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def textbook_module_for_page(page: int) -> str | None:
    if page < 12:
        return None
    for page_range, module in TEXTBOOK_CHAPTER_MODULES:
        if page in page_range:
            return module
    return None


def infer_module(text: str) -> str | None:
    rules = [
        ("linear_list", ("线性表", "顺序表", "链表", "单链表")),
        ("stack_queue", ("栈", "队列", "数组", "矩阵", "括号匹配")),
        ("tree_binary_tree", ("树", "二叉树", "森林", "哈夫曼", "线索")),
        ("graph", ("图", "拓扑", "关键路径", "最小生成树", "广度优先", "深度优先")),
        ("searching", ("查找", "折半", "二叉排序树", "B树", "B+树", "散列", "哈希")),
        ("sorting", ("排序", "快排", "快速排序", "堆排序", "归并", "基数", "插入排序", "选择排序")),
    ]
    for module, keywords in rules:
        if any(keyword in text for keyword in keywords):
            return module
    return None


def infer_knowledge_refs(text: str, module: str | None = None) -> list[str]:
    candidates = [
        ("linear_list", "KB/linear_list/sequential_list_ops", ("顺序表", "顺序存储", "线性表")),
        ("linear_list", "KB/linear_list/singly_linked_list_ops", ("单链表", "链表", "头插", "尾插")),
        ("stack_queue", "KB/stack_queue/stack_bracket_match", ("括号匹配", "进栈", "出栈")),
        ("stack_queue", "KB/stack_queue/queue_level_order", ("层次遍历", "循环队列")),
        ("tree_binary_tree", "KB/tree_binary_tree/preorder_recursive", ("先序", "前序", "递归遍历")),
        ("tree_binary_tree", "KB/tree_binary_tree/inorder_postorder", ("中序", "后序")),
        ("tree_binary_tree", "KB/tree_binary_tree/threaded_binary_tree", ("线索二叉树", "线索化")),
        ("searching", "KB/searching/sequential_binary_search", ("顺序查找", "折半查找", "二分查找")),
        ("searching", "KB/searching/bst_intro", ("二叉排序树", "二叉搜索树", "BST")),
        ("sorting", "KB/sorting/quick_sort", ("快速排序", "快排", "划分")),
        ("sorting", "KB/sorting/heap_sort", ("堆排序", "大根堆", "小根堆")),
    ]
    refs = [
        ref
        for candidate_module, ref, keywords in candidates
        if (module is None or module == candidate_module)
        and any(keyword in text for keyword in keywords)
    ]
    return refs[:4]


def has_site_noise(text: str) -> bool:
    compact = re.sub(r"[\s.·。,:：;；_-]+", "", text).lower()
    return "cskaoyan" in compact or "wwwcskaoyancom" in compact


def noise_score(text: str) -> int:
    patterns = (
        "逻钳",
        "梊合",
        "蚌漕",
        "ret urn",
        "fa lse",
        "voi.d",
        "i.nt",
        "in七",
        "g巨",
        "寻又",
        "尸",
        "�",
    )
    return sum(text.count(pattern) for pattern in patterns)


def is_low_quality_text(text: str) -> bool:
    if len(text) < 120:
        return True
    if has_site_noise(text):
        return True
    if noise_score(text) >= 1:
        return True
    cjk_count = len(re.findall(rf"[{CJK_RE}]", text))
    return cjk_count < max(40, len(text) * 0.25)


def is_textbook_exercise_or_answer(text: str) -> bool:
    markers = (
        "本节试题精选",
        "答案与解析",
        "单项选择题",
        "综合应用题",
        "参考答案",
        "【解答】",
        "[解析",
        "解析）",
        "归纳总结",
    )
    return any(marker in text for marker in markers)


def read_pdf_pages(path: Path) -> list[PageText]:
    reader = PdfReader(str(path))
    pages: list[PageText] = []
    for index, page in enumerate(reader.pages, start=1):
        extracted = page.extract_text() or ""
        cleaned = clean_ocr_text(extracted)
        if cleaned:
            pages.append(PageText(page=index, text=cleaned))
    return pages


def split_long_text(text: str, max_chars: int = 900, overlap: int = 0) -> list[str]:
    if len(text) <= max_chars:
        return [text]
    chunks: list[str] = []
    start = 0
    while start < len(text):
        end = min(len(text), start + max_chars)
        if end < len(text):
            window = text[start:end]
            split_at = max(window.rfind("。"), window.rfind("；"), window.rfind(";"))
            if split_at > max_chars * 0.55:
                end = start + split_at + 1
        chunk = text[start:end].strip()
        if chunk:
            chunks.append(chunk)
        if end >= len(text):
            break
        start = max(0, end - overlap)
    return chunks


def build_segment(
    *,
    source_id: str,
    source_kind: str,
    title: str,
    segment_index: int,
    text: str,
    label: str,
    page_start: int | None = None,
    page_end: int | None = None,
    module: str | None = None,
    knowledge_node_refs: list[str] | None = None,
    metadata: dict[str, object] | None = None,
) -> dict[str, object]:
    suffix = f"segment:{segment_index:04d}"
    if page_start is not None:
        suffix = f"page:{page_start:03d}:{suffix}"
    return {
        "sourceType": "certified_material",
        "sourceKind": source_kind,
        "sourceId": source_id,
        "segmentId": f"{source_id}#{suffix}",
        "title": title,
        "label": label,
        "module": module,
        "knowledgeNodeRefs": knowledge_node_refs if knowledge_node_refs is not None else infer_knowledge_refs(text, module),
        "pageStart": page_start,
        "pageEnd": page_end,
        "text": text,
        "charCount": len(text),
        "contentHash": content_hash(text),
        "metadata": metadata or {},
    }


def build_textbook_segments(path: Path, spec: SourceSpec) -> list[dict[str, object]]:
    pages = read_pdf_pages(path)
    segments: list[dict[str, object]] = []
    segment_index = 1

    for page in pages:
        if page.page < 13:
            continue
        if is_textbook_exercise_or_answer(page.text) or is_low_quality_text(page.text):
            continue
        module = textbook_module_for_page(page.page) or infer_module(page.text)
        for chunk in split_long_text(page.text, max_chars=850, overlap=0):
            if is_low_quality_text(chunk) or is_textbook_exercise_or_answer(chunk):
                continue
            segments.append(
                build_segment(
                    source_id=spec.source_id,
                    source_kind=spec.source_kind,
                    title=spec.title,
                    segment_index=segment_index,
                    text=chunk,
                    label=f"{spec.title} p.{page.page}",
                    page_start=page.page,
                    page_end=page.page,
                    module=module,
                    metadata={
                        "fileName": path.name,
                        "quality": "reviewed_ocr",
                        "contentRole": "concept_body",
                    },
                )
            )
            segment_index += 1
    return segments


QUESTION_START_RE = re.compile(
    r"(?=(?:^|\s)(?P<num>[1-9]|1\d|2[0-5])\s*(?:[.．、]|(?=[\u4e00-\u9fff])))"
)


def split_exam_questions(text: str) -> list[tuple[int | None, str]]:
    matches = list(QUESTION_START_RE.finditer(text))
    filtered: list[re.Match[str]] = []
    expected = 1
    for match in matches:
        number = int(match.group("num"))
        if number == expected:
            filtered.append(match)
            expected += 1
        if expected > 25:
            break

    matches = filtered
    if len(matches) < 6:
        return [(None, text)]
    parts: list[tuple[int | None, str]] = []
    for idx, match in enumerate(matches):
        start = match.start()
        end = matches[idx + 1].start() if idx + 1 < len(matches) else len(text)
        part = text[start:end].strip()
        if len(part) < 8:
            continue
        number = int(match.group("num"))
        parts.append((number, part))
    return parts or [(None, text)]


def combine_pages_with_spans(pages: list[PageText]) -> tuple[str, list[tuple[int, int, int]]]:
    parts: list[str] = []
    spans: list[tuple[int, int, int]] = []
    offset = 0
    for page in pages:
        if not page.text:
            continue
        if parts:
            parts.append(" ")
            offset += 1
        start = offset
        parts.append(page.text)
        offset += len(page.text)
        spans.append((start, offset, page.page))
    return "".join(parts), spans


def page_range_for_span(
    page_spans: list[tuple[int, int, int]],
    start: int,
    end: int,
) -> tuple[int | None, int | None]:
    pages = [page for page_start, page_end, page in page_spans if page_start < end and page_end > start]
    if not pages:
        return None, None
    return min(pages), max(pages)


def split_exam_question_spans(
    text: str,
    page_spans: list[tuple[int, int, int]],
) -> list[tuple[int | None, str, int | None, int | None]]:
    matches = list(QUESTION_START_RE.finditer(text))
    filtered: list[re.Match[str]] = []
    expected = 1
    for match in matches:
        number = int(match.group("num"))
        if number == expected:
            filtered.append(match)
            expected += 1
        if expected > 25:
            break

    if len(filtered) < 6:
        page_start, page_end = page_range_for_span(page_spans, 0, len(text))
        return [(None, text, page_start, page_end)]

    parts: list[tuple[int | None, str, int | None, int | None]] = []
    for idx, match in enumerate(filtered):
        start = match.start()
        end = filtered[idx + 1].start() if idx + 1 < len(filtered) else len(text)
        part = text[start:end].strip()
        if len(part) < 8:
            continue
        page_start, page_end = page_range_for_span(page_spans, start, end)
        parts.append((int(match.group("num")), part, page_start, page_end))
    return parts or [(None, text, *page_range_for_span(page_spans, 0, len(text)))]


def build_exam_segments(path: Path, spec: SourceSpec) -> list[dict[str, object]]:
    pages = read_pdf_pages(path)
    text, page_spans = combine_pages_with_spans(pages)
    question_parts = split_exam_question_spans(text, page_spans)
    segments: list[dict[str, object]] = []

    for index, (question_no, part, page_start, page_end) in enumerate(question_parts, start=1):
        if is_low_quality_text(part):
            continue
        for sub_index, chunk in enumerate(split_long_text(part, max_chars=1100, overlap=0), start=1):
            if is_low_quality_text(chunk):
                continue
            label = spec.title
            metadata: dict[str, object] = {
                "fileName": path.name,
                "quality": "reviewed_ocr",
                "contentRole": "question" if spec.source_kind == "exam_paper" else "explanation",
            }
            if question_no is not None:
                label = f"{spec.title} 第{question_no}题"
                metadata["questionNo"] = question_no
            if re.search(r"如图|下图|图示|图中", chunk):
                metadata["requiresImageContext"] = True
            if len(question_parts) == 1:
                label = f"{spec.title} OCR 文本"
            if sub_index > 1:
                label = f"{label} part {sub_index}"
            segments.append(
                build_segment(
                    source_id=spec.source_id,
                    source_kind=spec.source_kind,
                    title=spec.title,
                    segment_index=index * 10 + sub_index,
                    text=chunk,
                    label=label,
                    page_start=page_start,
                    page_end=page_end,
                    module=infer_module(chunk),
                    metadata=metadata,
                )
            )
    return segments


def iter_docx_sections(path: Path, title: str) -> Iterable[tuple[str, str]]:
    document = Document(str(path))
    current_heading = title
    buffer: list[str] = []

    def flush() -> tuple[str, str] | None:
        if not buffer:
            return None
        text = clean_ocr_text(" ".join(buffer))
        if len(text) < 80 or text.upper() == "NULL":
            return None
        return current_heading, text

    for paragraph in document.paragraphs:
        text = paragraph.text.strip()
        if not text:
            continue
        style_name = paragraph.style.name if paragraph.style is not None else ""
        if style_name.startswith("Heading") or style_name == "Title":
            section = flush()
            if section is not None:
                yield section
            current_heading = text
            buffer = []
        else:
            buffer.append(text)

    section = flush()
    if section is not None:
        yield section


def build_guidance_segments(path: Path, spec: SourceSpec) -> list[dict[str, object]]:
    segments: list[dict[str, object]] = []
    segment_index = 1
    for heading, text in iter_docx_sections(path, spec.title):
        for chunk in split_long_text(text, max_chars=1300):
            segments.append(
                build_segment(
                    source_id=spec.source_id,
                    source_kind=spec.source_kind,
                    title=spec.title,
                    segment_index=segment_index,
                    text=chunk,
                    label=heading,
                    module=infer_module(f"{heading} {chunk}"),
                    metadata={"fileName": path.name, "heading": heading},
                )
            )
            segment_index += 1
    return segments


def build_segments(input_dir: Path, manifest_path: Path) -> list[dict[str, object]]:
    segments: list[dict[str, object]] = []
    specs = sorted(load_manifest(manifest_path), key=lambda item: item.file_name)
    for spec in specs:
        path = input_dir / spec.file_name
        if not path.is_file():
            continue
        if spec.source_kind == "certified_textbook":
            segments.extend(build_textbook_segments(path, spec))
        elif path.suffix.lower() == ".docx":
            segments.extend(build_guidance_segments(path, spec))
        elif path.suffix.lower() == ".pdf":
            segments.extend(build_exam_segments(path, spec))
    return segments


def write_jsonl(segments: list[dict[str, object]], output_path: Path) -> None:
    output_path.parent.mkdir(parents=True, exist_ok=True)
    with output_path.open("w", encoding="utf-8", newline="\n") as f:
        for segment in segments:
            f.write(
                json.dumps(
                    segment,
                    ensure_ascii=False,
                    separators=(",", ":"),
                    sort_keys=True,
                )
            )
            f.write("\n")


def write_split_jsonl(segments: list[dict[str, object]], output_path: Path) -> dict[str, str]:
    by_kind: dict[str, list[dict[str, object]]] = {}
    for segment in segments:
        by_kind.setdefault(str(segment["sourceKind"]), []).append(segment)

    outputs: dict[str, str] = {}
    for kind, kind_segments in sorted(by_kind.items()):
        kind_output = output_path.with_name(f"{output_path.stem}.{kind}{output_path.suffix}")
        write_jsonl(kind_segments, kind_output)
        outputs[kind] = str(kind_output)
    return outputs


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Build reviewed JSONL RAG segments from for-rag source files.",
    )
    parser.add_argument("--input-dir", type=Path, default=DEFAULT_INPUT_DIR)
    parser.add_argument("--manifest", type=Path, default=DEFAULT_MANIFEST)
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    args = parser.parse_args(argv)

    if not args.input_dir.is_dir():
        parser.error(f"input directory not found: {args.input_dir}")
    if not args.manifest.is_file():
        parser.error(f"manifest file not found: {args.manifest}")

    segments = build_segments(args.input_dir, args.manifest)
    if not segments:
        parser.error(f"no supported source files found in: {args.input_dir}")

    write_jsonl(segments, args.output)
    split_outputs = write_split_jsonl(segments, args.output)

    by_kind: dict[str, int] = {}
    for segment in segments:
        kind = str(segment["sourceKind"])
        by_kind[kind] = by_kind.get(kind, 0) + 1
    print(
        json.dumps(
            {
                "output": str(args.output),
                "splitOutputs": split_outputs,
                "segmentCount": len(segments),
                "bySourceKind": by_kind,
            },
            ensure_ascii=False,
            sort_keys=True,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
