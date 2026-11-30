"""Tests for the for-rag certified-material segmentation helpers."""

import pytest

from scripts.build_for_rag_segments import (
    clean_ocr_text,
    has_site_noise,
    infer_knowledge_refs,
    is_low_quality_text,
    load_manifest,
    split_exam_questions,
    split_long_text,
)


def test_clean_ocr_text_removes_repeated_watermark() -> None:
    text = "王道计算机考研 王道计算机考研  第5章  树与二叉树．．．．正文"

    cleaned = clean_ocr_text(text)

    assert "王道计算机考研" not in cleaned
    assert cleaned == "第5章树与二叉树正文"


def test_clean_ocr_text_removes_spaces_between_chinese_characters() -> None:
    text = "数据 结构 的 时间 复杂 度 是 O (n)， www .cskaoyan .com 2026 年"

    cleaned = clean_ocr_text(text)

    assert "数据结构的时间复杂度" in cleaned
    assert "O (n)" in cleaned
    assert "cskaoyan" not in cleaned.lower()
    assert "2026年" in cleaned


def test_clean_ocr_text_repairs_mechanical_code_and_ocr_noise() -> None:
    text = (
        "ElemTy pe MaxSiz e m alloc siz eof ret urn fa lse tru e "
        "L. da ta p- >next p - >next LinkLis t 容鼠 变鼠 变犹 变扯 砓大 砐大 "
        "／／ comment ＃define MAX ＠ © o 。 。o· o O 0 O(n)"
    )

    cleaned = clean_ocr_text(text)

    assert "ElemType" in cleaned
    assert "MaxSize" in cleaned
    assert "malloc" in cleaned
    assert "sizeof" in cleaned
    assert "return" in cleaned
    assert "false" in cleaned
    assert "true" in cleaned
    assert "L.data" in cleaned
    assert "p->next" in cleaned
    assert "p- >next" not in cleaned
    assert "p - >next" not in cleaned
    assert "LinkList" in cleaned
    assert "容量" in cleaned
    assert cleaned.count("变量") == 3
    assert cleaned.count("最大") == 2
    assert "// comment" in cleaned
    assert "#define MAX" in cleaned
    assert "＠" not in cleaned
    assert "© o" not in cleaned
    assert "O(n)" in cleaned


def test_clean_ocr_text_removes_domain_fragments() -> None:
    cleaned = clean_ocr_text("ln .c o m c o m .c o m w. cskao yan c o m")

    assert "c o m" not in cleaned
    assert "cskao" not in cleaned.lower()


def test_split_exam_questions_ignores_ocr_option_b_as_number_8() -> None:
    text = (
        "1．下列程序段的时间复杂度是（） A. 0(1) 8. O(log2n) C. O(n) "
        "2不同程序的时间函数如下，时间复杂度最大的是（） A T(n)=n "
        "3．下列叙述中正确的是（） A. 仅一项 "
        "4若线性表最常用的操作是插入删除，则应选（） "
        "5．栈的特点是（） "
        "6．队列的特点是（）"
    )

    parts = split_exam_questions(text)

    assert [number for number, _ in parts] == [1, 2, 3, 4, 5, 6]
    assert "8. O(log2n)" in parts[0][1]


def test_infer_knowledge_refs_maps_known_topics() -> None:
    refs = infer_knowledge_refs("快速排序需要通过一趟划分确定枢轴位置，堆排序需要建堆。")

    assert "KB/sorting/quick_sort" in refs
    assert "KB/sorting/heap_sort" in refs


def test_noise_guards_reject_site_and_bad_ocr_text() -> None:
    assert has_site_noise("w. cskao yan c o m")
    assert is_low_quality_text("逻钳结构 梊合存储结构 g巨机寻又旨荀 知识框架")


def test_split_long_text_preserves_short_text() -> None:
    text = "顺序表支持随机访问。"

    assert split_long_text(text) == [text]


def test_load_manifest_reads_source_specs(tmp_path) -> None:
    manifest = tmp_path / "manifest.json"
    manifest.write_text(
        """
        {
          "sources": [
            {
              "fileName": "textbook.pdf",
              "sourceId": "CM/demo/textbook",
              "sourceKind": "certified_textbook",
              "title": "Demo Textbook"
            }
          ]
        }
        """,
        encoding="utf-8",
    )

    specs = load_manifest(manifest)

    assert len(specs) == 1
    assert specs[0].file_name == "textbook.pdf"
    assert specs[0].source_id == "CM/demo/textbook"
    assert specs[0].source_kind == "certified_textbook"
    assert specs[0].title == "Demo Textbook"


def test_load_manifest_rejects_duplicate_file_names(tmp_path) -> None:
    manifest = tmp_path / "manifest.json"
    manifest.write_text(
        """
        {
          "sources": [
            {
              "fileName": "same.pdf",
              "sourceId": "CM/demo/a",
              "sourceKind": "exam_paper",
              "title": "A"
            },
            {
              "fileName": "same.pdf",
              "sourceId": "CM/demo/b",
              "sourceKind": "exam_paper",
              "title": "B"
            }
          ]
        }
        """,
        encoding="utf-8",
    )

    with pytest.raises(ValueError, match="duplicate"):
        load_manifest(manifest)
