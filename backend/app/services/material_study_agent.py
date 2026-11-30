"""Material study agent service: LLM-powered content generation for material study.

Provides summary generation, question answering, and local resource generation.
All LLM calls have rule-based fallbacks. The service works without LLM configuration
(always falls back to rule-based responses).
"""

import json
import logging
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.runtime import (
    AgentTrace,
    LearningSession,
    Material,
    MaterialQuestionAnswer,
    MaterialSegment,
)
from app.services.material_library import MaterialNotFoundError

logger = logging.getLogger(__name__)

# QA retrieval constants
QA_RETRIEVAL_TOP_K = 3
MIN_RELEVANCE_SCORE = 0.3
MAX_SUGGESTED_PROMPT_LENGTH = 36

# Number of recent QA rounds used in LLM context
QA_CONTEXT_LIMIT = 3


class MaterialStudyConflictError(Exception):
    """Raised when content generation is not possible."""


def _sanitize_suggested_prompts(raw_prompts: Any, count: int) -> list[str]:
    if not isinstance(raw_prompts, list):
        return []
    prompts: list[str] = []
    seen: set[str] = set()
    for item in raw_prompts:
        prompt = str(item).strip() if item is not None else ""
        if not prompt:
            continue
        prompt = _shorten_suggested_prompt(prompt)
        if prompt in seen:
            continue
        seen.add(prompt)
        prompts.append(prompt)
        if len(prompts) >= count:
            break
    return prompts


def _shorten_suggested_prompt(prompt: str) -> str:
    clean = prompt.strip().rstrip("？?")
    if len(clean) > MAX_SUGGESTED_PROMPT_LENGTH - 1:
        clean = clean[: MAX_SUGGESTED_PROMPT_LENGTH - 1].rstrip("，。；：、,.;: ")
    return f"{clean}？"


def _get_segments(db: Session, material_id: UUID) -> list[MaterialSegment]:
    """Return all segments for a material, ordered by index."""
    return list(
        db.scalars(
            select(MaterialSegment)
            .where(MaterialSegment.material_id == material_id)
            .order_by(MaterialSegment.segment_index)
        ).all()
    )


def _build_source_refs(material_id: str, segment_indices: list[int]) -> list[str]:
    """Build material study source refs from segment indices.

    Single index: material:{material_id}:segment:{index}
    Multiple indices: material:{material_id}:segments:{indices}
    """
    if len(segment_indices) == 1:
        return [f"material:{material_id}:segment:{segment_indices[0]}"]
    indices_str = ",".join(str(i) for i in segment_indices)
    return [f"material:{material_id}:segments:{indices_str}"]


def _simple_relevance(segment_text: str, question: str) -> float:
    """Simple keyword overlap relevance scoring.

    Handles both Chinese and English text. For Chinese, tokenizes by
    splitting on common punctuation and using character bigrams.
    Returns a score between 0 and 1. Uses the better of token-level
    and bigram-level scoring.
    """
    import re

    # Split question into tokens by punctuation
    tokens = re.split(r"[\s，。、；：！？（）【】《》,.!?;:()\[\]{}]+", question)
    q_tokens = {t.lower() for t in tokens if len(t.strip()) > 1}

    # Extract meaningful character bigrams for Chinese text
    seg_lower = segment_text.lower()
    q_alpha = "".join(t for t in q_tokens)
    bigrams = set()
    for i in range(len(q_alpha) - 1):
        bigram = q_alpha[i : i + 2]
        if any("一" <= c <= "鿿" for c in bigram):
            bigrams.add(bigram)

    if not q_tokens and not bigrams:
        return 0.0

    token_score = 0.0
    if q_tokens:
        token_matches = sum(1 for t in q_tokens if t in seg_lower)
        token_score = token_matches / len(q_tokens)

    bigram_score = 0.0
    if bigrams:
        bigram_matches = sum(1 for b in bigrams if b in seg_lower)
        bigram_score = bigram_matches / len(bigrams)

    # Return the better of the two scores
    return max(token_score, bigram_score)


def _retrieve_segments(
    segments: list[MaterialSegment],
    question: str,
    top_k: int = QA_RETRIEVAL_TOP_K,
    min_score: float = MIN_RELEVANCE_SCORE,
) -> list[dict[str, Any]]:
    """Retrieve the most relevant segments for a question.

    Returns segments scored above min_score, limited to top_k.
    """
    scored: list[dict[str, Any]] = []
    for seg in segments:
        score = _simple_relevance(seg.text, question)
        if score >= min_score:
            scored.append({
                "segment_index": seg.segment_index,
                "text": seg.text,
                "score": score,
            })

    scored.sort(key=lambda x: x["score"], reverse=True)
    return scored[:top_k]


def _get_recent_qa_context(db: Session, material_id: UUID) -> list[dict[str, Any]]:
    """Return the most recent 3 answered QA records for LLM context."""
    recent = list(
        db.scalars(
            select(MaterialQuestionAnswer)
            .where(
                MaterialQuestionAnswer.material_id == material_id,
                MaterialQuestionAnswer.answer_status == "answered",
            )
            .order_by(MaterialQuestionAnswer.created_at.desc())
            .limit(QA_CONTEXT_LIMIT)
        ).all()
    )
    recent.reverse()
    return [
        {
            "question": qa.question,
            "answer": qa.answer,
        }
        for qa in recent
    ]


def _write_agent_trace(
    db: Session,
    learning_session_id: UUID,
    agent: str,
    action: str,
    evidence_summary: str,
    output_summary: str,
    adopted: bool = True,
    source_material_id: UUID | None = None,
) -> AgentTrace:
    """Write an AgentTrace entry."""
    trace = AgentTrace(
        learning_session_id=learning_session_id,
        agent=agent,
        action=action,
        evidence_summary=evidence_summary,
        output_summary=output_summary,
        adopted=adopted,
        source_material_id=source_material_id,
    )
    db.add(trace)
    return trace


class MaterialStudyAgentService:
    """Content layer service for material study.

    All LLM operations have rule-based fallbacks.
    """

    def generate_suggested_prompts(
        self,
        db: Session,
        session_id: UUID,
        *,
        llm_client: Any | None = None,
        count: int = 4,
    ) -> dict[str, object]:
        """Generate material-scoped suggested questions without writing QA history."""
        session = db.get(LearningSession, session_id)
        if session is None:
            raise LookupError("learning session not found")
        material_id = session.active_material_id
        if material_id is None:
            raise MaterialStudyConflictError("No material is currently activated.")
        material = db.get(Material, material_id)
        if material is None:
            raise MaterialNotFoundError("active material not found")
        if llm_client is None:
            return {"prompts": []}

        segments = _get_segments(db, material_id)
        segment_text = "\n\n".join(
            f"[{segment.segment_index}] {segment.text[:700]}"
            for segment in segments[:4]
        )
        qa_context = _get_recent_qa_context(db, material_id)
        system_prompt = (
            "你是 408 数据结构备考资料研读助手。"
            "请基于当前材料片段和最近 QA，为学生生成下一步最值得点击追问的真实问题。"
            "只输出 JSON object，格式为 {\"prompts\": [\"问题1\", \"问题2\"]}。"
            f"每个问题不超过 {MAX_SUGGESTED_PROMPT_LENGTH} 个中文字符，适合放在快捷提问 chip 里。"
            "问题必须具体、自然、和材料内容相关，不能使用固定模板腔；不要输出答案或解释。"
        )
        prompt = json.dumps({
            "materialTitle": material.title,
            "segments": segment_text,
            "recentQa": qa_context,
            "count": count,
        }, ensure_ascii=False)
        try:
            raw = llm_client.complete_json(prompt, system_prompt=system_prompt)
        except Exception as exc:
            logger.warning("Material suggested prompt generation failed: %s", exc)
            return {"prompts": []}

        raw_prompts = raw.get("prompts") if isinstance(raw, dict) else None
        prompts = _sanitize_suggested_prompts(raw_prompts, count)
        return {"prompts": prompts}

    def generate_summary(
        self,
        db: Session,
        session_id: UUID,
        llm_client: Any = None,
    ) -> dict[str, Any]:
        """Generate or regenerate a summary for the active material.

        If LLM is available, uses it; otherwise falls back to first 200 chars.
        """
        session = db.get(LearningSession, session_id)
        if session is None:
            raise LookupError("learning session not found")

        material_id = session.active_material_id
        if material_id is None:
            raise MaterialStudyConflictError("no active material")

        material = db.get(Material, material_id)
        if material is None:
            raise MaterialNotFoundError(f"material {material_id} not found")

        segments = _get_segments(db, material_id)
        full_text = "\n\n".join(seg.text for seg in segments)

        # Try LLM first
        if llm_client is not None:
            try:
                summary = self._call_summary_llm(llm_client, full_text, material.title)
                material.summary = summary
                material.summary_status = "ready"
                material.summary_provider = "llm"
                _write_agent_trace(
                    db, session_id, "material_study_agent", "generate_summary",
                    f"Generated summary for material {material_id}",
                    f"Summary length: {len(summary)} chars",
                    source_material_id=material_id,
                )
                db.commit()
                return {
                    "summary": summary,
                    "summaryStatus": "ready",
                    "summaryProvider": "llm",
                }
            except Exception:
                logger.warning(
                    "LLM summary generation failed, falling back to rule-based",
                    exc_info=True,
                )

        # Fallback: first 200 characters
        summary = full_text[:200]
        material.summary = summary
        material.summary_status = "ready"
        material.summary_provider = "rule_fallback"
        _write_agent_trace(
            db, session_id, "material_study_agent", "generate_summary",
            f"Generated summary for material {material_id} (rule fallback)",
            f"Summary length: {len(summary)} chars",
            adopted=False,
            source_material_id=material_id,
        )
        db.commit()
        return {
            "summary": summary,
            "summaryStatus": "ready",
            "summaryProvider": "rule_fallback",
        }

    def answer_question(
        self,
        db: Session,
        session_id: UUID,
        question: str,
        llm_client: Any = None,
    ) -> dict[str, Any]:
        """Answer a question about the active material.

        Always tries to answer from the current material:
        - Prefer retrieved relevant segments when keyword overlap is found
        - Fall back to the first few material segments when retrieval is weak
        - Use LLM when available, otherwise fall back to excerpt-card style answer
        """
        session = db.get(LearningSession, session_id)
        if session is None:
            raise LookupError("learning session not found")

        material_id = session.active_material_id
        if material_id is None:
            raise MaterialStudyConflictError("no active material")

        material = db.get(Material, material_id)
        if material is None:
            raise MaterialNotFoundError(f"material {material_id} not found")

        segments = _get_segments(db, material_id)
        # Prefer relevant segments, but always provide some material context.
        hits = _retrieve_segments(segments, question)
        if not hits:
            fallback_segments = segments[:QA_RETRIEVAL_TOP_K]
            hits = [
                {
                    "segment_index": seg.segment_index,
                    "text": seg.text,
                    "score": 0.0,
                }
                for seg in fallback_segments
            ]
        source_refs = _build_source_refs(
            str(material.id),
            [h["segment_index"] for h in hits],
        )

        # Build LLM context with retrieved segments + recent QA history
        qa_context = _get_recent_qa_context(db, material_id)
        context_segments = "\n\n".join(
            f"[段落 {h['segment_index']}]\n{h['text']}" for h in hits
        )

        # Try LLM
        if llm_client is not None:
            try:
                answer = self._call_qa_llm(
                    llm_client, question, context_segments, qa_context,
                )
                # Write QA history (answered)
                qa_record = MaterialQuestionAnswer(
                    material_id=material_id,
                    question=question,
                    answer=answer,
                    answer_status="answered",
                    answer_provider="llm",
                    source_refs=source_refs,
                )
                db.add(qa_record)
                _write_agent_trace(
                    db, session_id, "material_study_agent", "answer_question",
                    f"Answered question about material {material_id}",
                    f"Answer length: {len(answer)} chars",
                    source_material_id=material_id,
                )
                db.commit()
                return {
                    "answerStatus": "answered",
                    "answer": answer,
                    "answerProvider": "llm",
                    "sourceRefs": source_refs,
                }
            except Exception:
                logger.warning(
                    "LLM QA failed, falling back to excerpt card",
                    exc_info=True,
                )

        # Fallback: excerpt card from retrieved segments
        excerpt = "\n\n".join(
            f"**相关段落 {h['segment_index']}**:\n{h['text'][:500]}"
            for h in hits
        )
        fallback_answer = f"以下为材料中与您问题相关的段落摘录：\n\n{excerpt}"
        qa_record = MaterialQuestionAnswer(
            material_id=material_id,
            question=question,
            answer=fallback_answer,
            answer_status="answered",
            answer_provider="rule_fallback",
            source_refs=source_refs,
        )
        db.add(qa_record)
        _write_agent_trace(
            db, session_id, "material_study_agent", "answer_question",
            f"Answered question about material {material_id} (rule fallback)",
            f"Answer length: {len(fallback_answer)} chars",
            adopted=False,
            source_material_id=material_id,
        )
        db.commit()
        return {
            "answerStatus": "answered",
            "answer": fallback_answer,
            "answerProvider": "rule_fallback",
            "sourceRefs": source_refs,
        }

    def _record_qa_result(
        self,
        db: Session,
        material_id: UUID,
        question: str,
        result: dict[str, Any],
    ) -> None:
        """Persist one QA result so the central dialog can refresh and display it.

        Non-answered outcomes such as question_too_broad and insufficient_source
        are also part of the student-visible dialogue and should survive refresh.
        """
        qa_record = MaterialQuestionAnswer(
            material_id=material_id,
            question=question,
            answer=str(result.get("answer") or ""),
            answer_status=str(result.get("answerStatus") or "answered"),
            answer_provider=result.get("answerProvider"),
            source_refs=list(result.get("sourceRefs") or []),
        )
        db.add(qa_record)
        db.commit()

    def generate_local_resource(
        self,
        db: Session,
        session_id: UUID,
        resource_type: str = "summary_card",
        llm_client: Any = None,
    ) -> dict[str, Any]:
        """Generate a local resource for the active material.

        LLM generates; fallback to source_excerpt_card.
        """
        session = db.get(LearningSession, session_id)
        if session is None:
            raise LookupError("learning session not found")

        material_id = session.active_material_id
        if material_id is None:
            raise MaterialStudyConflictError("no active material")

        material = db.get(Material, material_id)
        if material is None:
            raise MaterialNotFoundError(f"material {material_id} not found")

        segments = _get_segments(db, material_id)
        full_text = "\n\n".join(seg.text for seg in segments)

        # Try LLM
        if llm_client is not None:
            try:
                resource = self._call_local_resource_llm(
                    llm_client, full_text, material.title, resource_type,
                )
                # Store in session context
                ctx = dict(session.material_session_context or {})
                ctx["localResource"] = {
                    "resourceType": resource_type,
                    "content": resource,
                    "provider": "llm",
                }
                session.material_session_context = ctx
                db.commit()
                return {
                    "localResource": {
                        "resourceType": resource_type,
                        "content": resource,
                        "provider": "llm",
                    }
                }
            except Exception:
                logger.warning(
                    "LLM local resource generation failed, falling back to excerpt card",
                    exc_info=True,
                )

        # Fallback: source_excerpt_card
        excerpt = full_text[:800]
        fallback_resource = {
            "resourceType": "source_excerpt_card",
            "content": {
                "title": material.title,
                "excerpt": excerpt,
                "totalChars": material.char_count,
            },
            "provider": "rule_fallback",
        }
        ctx = dict(session.material_session_context or {})
        ctx["localResource"] = fallback_resource
        session.material_session_context = ctx
        db.commit()
        return {"localResource": fallback_resource}

    # ── LLM call methods ──

    def _complete_text(
        self,
        client: Any,
        prompt: str,
        *,
        system_prompt: str,
        preferred_field: str,
    ) -> str:
        """Bridge material-study content generation onto a text-first seam.

        Production OpenAI clients expose ``complete_text``. Older fake test
        clients only implement ``complete_json``; for those we keep a small
        compatibility path so existing tests remain valid.
        """
        if hasattr(client, "complete_text"):
            text = client.complete_text(prompt, system_prompt=system_prompt)
            return str(text).strip()

        raw = client.complete_json(prompt, system_prompt=system_prompt)
        if isinstance(raw, dict):
            value = raw.get(preferred_field)
            if isinstance(value, str) and value.strip():
                return value.strip()
            fallback = raw.get("answer")
            if isinstance(fallback, str) and fallback.strip():
                return fallback.strip()
        return str(raw).strip()

    def _call_summary_llm(self, client: Any, text: str, title: str) -> str:
        """Call LLM to generate a summary. Returns the summary text."""
        prompt = (
            f"请为以下学习材料生成一段简洁的中文摘要（200字以内）：\n\n"
            f"标题：{title}\n\n{text[:8000]}"
        )
        return self._complete_text(
            client,
            prompt,
            system_prompt="你是一位408数据结构备考助手。请只输出简洁中文摘要正文，不要使用 JSON。",
            preferred_field="summary",
        )

    def _call_qa_llm(
        self,
        client: Any,
        question: str,
        context: str,
        qa_history: list[dict[str, Any]],
    ) -> str:
        """Call LLM to answer a question. Returns the answer text."""
        history_text = ""
        if qa_history:
            history_text = "历史问答：\n" + "\n".join(
                f"问：{q['question']}\n答：{q['answer']}"
                for q in qa_history[-3:]
            )

        prompt = (
            f"你是一位408数据结构备考助手。请基于以下材料内容回答学生的问题。\n\n"
            f"材料内容：\n{context}\n\n"
            f"{history_text}\n\n"
            f"学生问题：{question}\n\n"
            f"请用中文回答。"
        )
        return self._complete_text(
            client,
            prompt,
            system_prompt="你是一位408数据结构备考助手。请直接输出中文回答正文，不要使用 JSON。",
            preferred_field="answer",
        )

    def _call_local_resource_llm(
        self, client: Any, text: str, title: str, resource_type: str,
    ) -> dict[str, Any]:
        """Call LLM to generate a local resource. Returns the resource dict."""
        prompt = (
            f"请为以下学习材料生成{resource_type}类型的学习资源：\n\n"
            f"标题：{title}\n\n{text[:8000]}"
        )
        body = self._complete_text(
            client,
            prompt,
            system_prompt=(
                "你是一位408数据结构备考助手。请直接输出该局部学习资源的正文内容，"
                "不要使用 JSON。"
            ),
            preferred_field="body",
        )
        return {"body": body[:500]}
