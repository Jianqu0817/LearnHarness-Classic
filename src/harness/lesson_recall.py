"""Local retrieval through concept/evidence links and visible classroom messages."""

from __future__ import annotations

import unicodedata
from collections import defaultdict
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from ..grounding.document_store import _search_terms
from .models.session import SessionState
from .output_filter import sanitize_user_text
from .providers.base import ToolDefinition
from .storage.jsonl_store import JsonlSessionStore
from .storage.sqlite_store import SQLiteStore


class RecallQuery(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    query: str = Field(min_length=1, max_length=240)
    aliases: list[str] = Field(default_factory=list, max_length=3, description="至多三个同义说法、术语或译名。")
    scope: Literal["previous", "current"] = "previous"


RECALL_TOOL = ToolDefinition(
    name="recall_lesson",
    description="按概念、推理关联和原话回查同一学习者的课堂。主动给出意译或近义术语。previous 查往课，"
                "current 查本课较早的内容，包括压缩前的原话。只作背景，不能代替本次作答。",
    parameters=RecallQuery.model_json_schema(),
)


def _normal(text: str) -> str:
    return unicodedata.normalize("NFKC", text).casefold()


def recall_lessons(
    store: SQLiteStore, log: JsonlSessionStore, learner_id: str, args: dict, *,
    current: SessionState | None = None, limit: int = 3,
) -> list[dict]:
    query = RecallQuery.model_validate(args)
    phrases = [_normal(query.query), *(_normal(a[:100]) for a in query.aliases if a)]
    terms = set(_search_terms(" ".join(phrases))) | set(phrases)
    terms.discard("")

    def score(text: str) -> int:
        value = _normal(text)
        return sum(min(len(term), 12) for term in terms if term in value)

    # A student may have answered "2x" without ever typing "瞬时变化率".
    # Map the learned concept and its misconceptions to their original answer,
    # and propagate a proposition match one edge across its reasoning chain.
    memory = store.get_full_learner_state(learner_id, create_if_missing=False)
    links: dict[str, list[tuple[str, str, int]]] = defaultdict(list)
    descriptions: dict[str, list[str]] = defaultdict(list)
    for item in memory.misconceptions:
        descriptions[item.concept_id].append(item.description)
    for evidence in memory.evidence_records:
        concept = memory.knowledge_states.get(evidence.concept_id)
        if concept:
            weight = score(" ".join([concept.concept_name, concept.concept_id, *descriptions[concept.concept_id]]))
            if weight:
                links[evidence.session_id].append((evidence.evidence_quote, concept.concept_name, weight))
    for insight in memory.user_insights:
        if insight.source_session_id and not insight.deleted and (weight := score(insight.summary)):
            links[insight.source_session_id].append((insight.evidence_quote, "学习观察", weight))

    graph = memory.proposition_graph
    nodes = {node.prop_id: node for node in graph.propositions}
    weights = {key: score(node.statement + " " + node.domain_tag) for key, node in nodes.items()}
    related: dict[str, int] = {}
    for chain in graph.chains:
        ids = [chain.conclusion_prop_id, *chain.premise_prop_ids]
        weight = max(score(chain.justification), *(weights.get(key, 0) for key in ids))
        if weight:
            for key in ids:
                related[key] = max(related.get(key, 0), weight)
    for key, node in nodes.items():
        weight = weights[key] * 2 or related.get(key, 0)
        if node.source_session_id and weight:
            links[node.source_session_id].append(("", node.statement[:80], weight))

    after = store.learner_memory_reset_at(learner_id)
    ranked = []
    for session in store.list_sessions(learner_id=learner_id):
        sid = session.session_id
        if session.kind != "teaching" or (after and session.updated_at <= after):
            continue
        if current and (query.scope == "current") != (sid == current.session_id):
            continue
        records = log.read_visible_messages(sid, after=after)
        if not any(m.role == "user" and not m.partial and (not m.turn_id or m.turn_id != session.active_turn_id)
                   for m in records):
            continue
        # One source per hit: neither synthetic summaries nor hidden tool traces
        # are eligible as quotations. Prefer a specific answer over the title.
        topic_score = score(session.topic)
        best = 0
        hit = None
        for message in reversed(records):
            if message.partial or message.role not in ("user", "assistant") or not message.content.strip():
                continue
            if message.turn_id and message.turn_id == session.active_turn_id:
                continue
            body = message.content if message.role == "user" else sanitize_user_text(message.content)
            direct = score(body)
            reason, anchor = "课堂原话" if direct else "课程主题", ""
            weight = direct * 2 + topic_score
            for quote, label, strength in links[sid]:
                if quote and quote not in body:
                    continue
                link_score = strength * (3 if quote else 1) + direct + topic_score
                if link_score > weight:
                    weight, reason, anchor = link_score, label, quote
            if weight <= best or not body:
                continue
            if not anchor:
                lowered = body.casefold()
                anchor = max((term for term in terms if term in lowered), key=len, default="")
            offset = max(0, body.casefold().find(anchor.casefold()) - 80)
            best = weight
            hit = {
                "session_id": sid, "topic": session.topic, "message_id": message.message_id,
                "turn_id": message.turn_id, "role": message.role, "excerpt": body[offset:offset + 320],
                "reason": reason, "created_at": message.created_at.isoformat(),
            }
        if hit:
            ranked.append((best, hit))
    ranked.sort(key=lambda pair: pair[0], reverse=True)
    return [hit for _, hit in ranked[:limit]]
