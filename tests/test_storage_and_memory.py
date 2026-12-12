"""Tests for JSONL event/transcript persistence and SQLite WAL L1-L4 Learner Memory."""

from __future__ import annotations

import sqlite3
from contextlib import closing
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

import pytest

from src.harness.models import CanonicalMessage, ProposedMasteryUpdate, UIEvent
from src.harness.storage import JsonlSessionStore, SQLiteStore


def test_jsonl_append_replay_and_corrupt_line_tolerance(tmp_path: Path) -> None:
    store = JsonlSessionStore(tmp_path)
    sid = "sess_jsonl"
    store.append_message(
        CanonicalMessage(message_id="m1", session_id=sid, role="user", content="Hi")
    )
    # Inject a corrupt line manually
    msg_file = store.session_dir(sid) / "messages.jsonl"
    with msg_file.open("a", encoding="utf-8") as fh:
        fh.write("{broken json line\n")
    store.append_message(
        CanonicalMessage(message_id="m2", session_id=sid, role="assistant", content="Hello")
    )
    msgs = store.read_messages(sid)
    assert [m.message_id for m in msgs] == ["m1", "m2"]

    for seq in (1, 2, 3):
        store.append_event(
            UIEvent(event_id=f"e{seq}", seq=seq, session_id=sid, type="text_message_content", payload={"n": seq})
        )
    replayed = store.read_events(sid, after_seq=1)
    assert [e.seq for e in replayed] == [2, 3]


@pytest.mark.parametrize("last_text", ["end", "\u5b57" * 6000], ids=["short", "multiblock-utf8"])
def test_next_event_seq_validates_only_the_last_record(tmp_path: Path, last_text: str) -> None:
    store = JsonlSessionStore(tmp_path)
    sid = "seq"
    for event_id, seq, text in [("older", 100, "x" * 100_000), ("latest", 7, last_text)]:
        store.append_event(UIEvent(
            event_id=event_id, seq=seq, session_id=sid, type="text_message_content", payload={"delta": text},
        ))

    # Reopen the store to exercise lookup without any in-memory state from the writer.
    with patch.object(UIEvent, "model_validate_json", wraps=UIEvent.model_validate_json) as validate:
        assert JsonlSessionStore(tmp_path).next_event_seq(sid) == 8
    assert validate.call_count == 1


@pytest.mark.parametrize("suffix", [b"", b"\r\n \r\n", b"\n{broken", b'\n{"seq":999}\n'],
                         ids=["no-final-newline", "blank-lines", "partial-json", "invalid-event"])
def test_next_event_seq_keeps_the_last_valid_number(tmp_path: Path, suffix: bytes) -> None:
    store = JsonlSessionStore(tmp_path)
    event = UIEvent(event_id="valid", seq=11, session_id="seq", type="run_started")
    path = store.session_dir("seq") / "events.jsonl"
    path.write_bytes(event.model_dump_json().encode("utf-8") + suffix)
    assert store.next_event_seq("seq") == 12


def test_next_event_seq_starts_at_one_without_a_valid_record(tmp_path: Path) -> None:
    store = JsonlSessionStore(tmp_path)
    assert store.next_event_seq("empty") == 1
    path = store.session_dir("empty") / "events.jsonl"
    for contents in (b"", b"\r\n \r\n", b'{"seq":42}\n{'):
        path.write_bytes(contents)
        assert store.next_event_seq("empty") == 1


def test_sqlite_4_layer_memory_and_storage_p2_enforcement(tmp_path: Path) -> None:
    db = SQLiteStore(tmp_path / "test.db")
    lid = "learner_01"
    db.get_or_create_learner(lid, display_name="Jianqu", background="CS undergrad")
    db.update_profile(lid, {"cognitive_style_summary": "Prefers analogies before math."})

    # Attempt P2 bypass via storage layer -> MUST still cap at tentative
    dec_bad, ks_bad = db.apply_gated_mastery_update(
        lid,
        ProposedMasteryUpdate(
            concept_id="qkv_scale",
            concept_name="QKV Scaling",
            proposed_status="mastered",
            evidence_type="self_report",
            evidence_quote="嗯嗯我懂了",
        ),
        session_id="s1",
    )
    assert dec_bad.gate_passed is False
    assert ks_bad.status == "tentative"

    # Valid performance evidence promotes to mastered
    dec_ok, ks_ok = db.apply_gated_mastery_update(
        lid,
        ProposedMasteryUpdate(
            concept_id="qkv_scale",
            concept_name="QKV Scaling",
            proposed_status="mastered",
            evidence_type="counterexample",
            evidence_quote="如果不除以sqrt(d_k)，高维点积方差放大导致softmax梯度趋近于零。",
            solo_level=4,
        ),
        session_id="s1",
    )
    assert dec_ok.gate_passed is True
    assert ks_ok.status == "mastered"

    # L3 Proposition Graph
    p1 = db.upsert_proposition(lid, statement="Dot-product variance grows linearly with d_k", domain_tag="transformer")
    p2 = db.upsert_proposition(lid, statement="Dividing by sqrt(d_k) keeps softmax gradients healthy", domain_tag="transformer")
    db.add_reasoning_chain(lid, premise_prop_ids=[p1.prop_id], conclusion_prop_id=p2.prop_id, justification="Unit variance")

    # L4 User-editable & deletable Insights
    ins1 = db.add_user_insight(
        lid,
        category="effective_analogy",
        summary="Library search query/key analogy clicked quickly.",
        evidence_quote="用图书馆检索目录来比喻 Query/Key 我一下子就通了",
    )
    ins2 = db.add_user_insight(
        lid,
        category="friction_trigger",
        summary="Temporary note to delete",
        evidence_quote="这里有点快",
    )
    db.update_user_insight(lid, ins1.insight_id, summary="Library search analogy works very well.", pinned=True)
    db.delete_user_insight(lid, ins2.insight_id)

    state = db.get_full_learner_state(lid)
    assert state.profile.cognitive_style_summary == "Prefers analogies before math."
    assert state.knowledge_states["qkv_scale"].status == "mastered"
    assert len(state.proposition_graph.propositions) == 2
    assert len(state.proposition_graph.chains) == 1
    assert len(state.user_insights) == 1
    assert state.user_insights[0].user_edited is True
    assert state.user_insights[0].pinned is True


def _performance_update(**changes) -> ProposedMasteryUpdate:
    return ProposedMasteryUpdate(
        concept_id="matrix", concept_name="Matrix product", proposed_status="mastered",
        evidence_type="independent_solve",
        evidence_quote="I take row two from A and column one from B, then compute their dot product.",
        solo_level=4,
    ).model_copy(update=changes)


@pytest.mark.parametrize("variant", ["same_quote", "different_excerpt", "different_type"])
def test_review_advances_once_per_learner_turn_not_evidence_excerpt(tmp_path: Path, variant: str) -> None:
    path = tmp_path / "reviews.db"
    now = datetime(2026, 1, 1, tzinfo=timezone.utc)
    excerpts = ["I take row two from A", "column one from B", "compute their dot product"]
    types = ["teach_back", "counterexample", "explain_in_own_words"]
    update = _performance_update()
    for index in range(4):
        store = SQLiteStore(path)  # Dedup must survive reopening, not rely on process state.
        candidate = update
        if index and variant == "different_excerpt":
            candidate = update.model_copy(update={"evidence_quote": excerpts[index - 1]})
        elif index and variant == "different_type":
            candidate = update.model_copy(update={"evidence_type": types[index - 1]})
        decision, state = store.apply_gated_mastery_update(
            "learner", candidate, session_id="lesson", turn_id="answer", now=now + timedelta(hours=index),
        )
        assert decision.gate_passed and state.status == "mastered"
        assert (state.interval_days, state.review_count, state.next_review_at) == (1, 1, now + timedelta(days=1))

    persisted = SQLiteStore(path).get_full_learner_state("learner")
    assert persisted.knowledge_states["matrix"] == state
    assert len(persisted.evidence_records) == len(state.evidence_ids) == 4

    # Identical text from a genuinely later turn remains an independent retrieval.
    for count, interval in enumerate((3, 7, 21), start=2):
        later = now + timedelta(days=count)
        _, state = store.apply_gated_mastery_update(
            "learner", update, session_id="lesson", turn_id=f"answer_{count}", now=later,
        )
        assert (state.interval_days, state.review_count, state.next_review_at) == (
            interval, count, later + timedelta(days=interval),
        )
    assert SQLiteStore(path).get_full_learner_state("learner").knowledge_states["matrix"] == state


def test_review_turn_identity_is_scoped_by_learner_session_and_concept(tmp_path: Path) -> None:
    store = SQLiteStore(tmp_path / "reviews.db")
    for learner, session, concept, interval, count in (
        ("a", "lesson", "matrix", 1, 1),
        ("b", "lesson", "matrix", 1, 1),
        ("a", "other_lesson", "matrix", 3, 2),
        ("a", "lesson", "vectors", 1, 1),
    ):
        _, state = store.apply_gated_mastery_update(
            learner, _performance_update(concept_id=concept), session_id=session, turn_id="same_id",
        )
        assert (state.interval_days, state.review_count) == (interval, count)
        assert SQLiteStore(store.db_path).get_full_learner_state(learner).knowledge_states[concept] == state


@pytest.mark.parametrize("initial", [
    {"evidence_type": "self_report"},
    {"evidence_type": "recall"},
    {"evidence_quote": "short"},
    {"evidence_quote": "  \t\n"},
    {"proposed_status": "tentative"},
    {"misconception_detected": "Reverses row and column"},
])
def test_rejected_or_nonpassing_evidence_does_not_consume_a_successful_review(tmp_path: Path, initial: dict) -> None:
    store = SQLiteStore(tmp_path / "reviews.db")
    now = datetime(2026, 1, 1, tzinfo=timezone.utc)
    _, rejected = store.apply_gated_mastery_update(
        "learner", _performance_update(**initial), session_id="lesson", turn_id="answer", now=now,
    )
    assert rejected.status == "tentative" and rejected.review_count == 0
    store = SQLiteStore(store.db_path)
    _, accepted = store.apply_gated_mastery_update(
        "learner", _performance_update(), session_id="lesson", turn_id="answer", now=now,
    )
    assert accepted.status == "mastered"
    assert (accepted.interval_days, accepted.review_count) == (
        3 if initial.get("misconception_detected") else 1, 1,
    )
    # Another valid excerpt of that corrected assessment is still only one success.
    _, repeated = store.apply_gated_mastery_update(
        "learner", _performance_update(evidence_quote="compute their dot product"),
        session_id="lesson", turn_id="answer", now=now + timedelta(hours=1),
    )
    assert (repeated.interval_days, repeated.review_count, repeated.next_review_at) == (
        accepted.interval_days, accepted.review_count, accepted.next_review_at,
    )
    persisted = SQLiteStore(store.db_path).get_full_learner_state("learner")
    assert persisted.knowledge_states["matrix"] == repeated
    assert len(persisted.evidence_records) == 3


@pytest.mark.parametrize("grade", ["failed", "partial", "passed"])
def test_practice_review_outcomes_are_distinguished_from_stored_evidence(tmp_path: Path, grade: str) -> None:
    store = SQLiteStore(tmp_path / "reviews.db")
    now = datetime(2026, 1, 1, tzinfo=timezone.utc)
    # Exercise the same transactional writer used by close_practice_problem.
    with store._conn() as conn:
        _, initial = store._apply_gated_mastery_update(
            conn, "learner", _performance_update(), session_id="practice", turn_id="answer",
            topic="Matrix product", now=now, review_grade=grade,
        )
    assert initial.review_count == (1 if grade == "passed" else 0)
    _, reassessed = SQLiteStore(store.db_path).apply_gated_mastery_update(
        "learner", _performance_update(evidence_quote="compute their dot product"),
        session_id="practice", turn_id="answer", now=now + timedelta(hours=1),
    )
    assert (reassessed.interval_days, reassessed.review_count) == (3 if grade == "failed" else 1, 1)
    if grade == "passed":
        assert reassessed.next_review_at == initial.next_review_at
    assert SQLiteStore(store.db_path).get_full_learner_state("learner").knowledge_states["matrix"] == reassessed


def test_a_later_failure_does_not_make_an_old_success_a_new_review(tmp_path: Path) -> None:
    store = SQLiteStore(tmp_path / "reviews.db")
    now = datetime(2026, 1, 1, tzinfo=timezone.utc)
    store.apply_gated_mastery_update("learner", _performance_update(), session_id="lesson", turn_id="answer", now=now)
    store.apply_gated_mastery_update(
        "learner", _performance_update(misconception_detected="Reverses row and column"),
        session_id="lesson", turn_id="later_failure", now=now + timedelta(hours=1),
    )
    _, repeated = SQLiteStore(store.db_path).apply_gated_mastery_update(
        "learner", _performance_update(evidence_type="teach_back"), session_id="lesson", turn_id="answer",
        evidence_at=now, now=now + timedelta(hours=2),
    )
    assert (repeated.interval_days, repeated.review_count) == (1, 0)
    learner = SQLiteStore(store.db_path).get_full_learner_state("learner")
    assert learner.knowledge_states["matrix"] == repeated
    assert not learner.misconceptions[0].resolved


@pytest.mark.parametrize("op", ["merge", "supersede"])
def test_automation_cannot_replace_a_user_corrected_insight(tmp_path: Path, op: str) -> None:
    store = SQLiteStore(tmp_path / "memory.db")
    original = store.add_user_insight(
        "learner", category="preference", summary="The learner invented the examples −3 and 3.",
        evidence_quote="I used −3 and 3 to check the result.", source_session_id="R02",
    )
    corrected = store.update_user_insight(
        "learner", original.insight_id, summary="−3 and 3 were the teacher's examples; I checked them.", pinned=True,
    )
    assert corrected is not None and corrected.user_edited
    inserted = store.apply_consolidated_insight(
        "learner", op=op, insight_id=original.insight_id, category="preference",
        summary="Invents example problems and evaluates solutions.",
        evidence_quote="Here is my own pixel shop problem.", confidence=0.9, source_session_id="R03",
    )
    assert not inserted
    assert SQLiteStore(store.db_path).list_user_insights("learner", include_deleted=True) == [corrected]


def test_review_outcome_migration_preserves_existing_memory(tmp_path: Path) -> None:
    store = SQLiteStore(tmp_path / "legacy.db")
    store.update_profile("learner", {"background": "Existing learner background"})
    store.add_user_insight("learner", category="preference", summary="Likes diagrams", evidence_quote="Draw it first")
    store.upsert_proposition("learner", statement="Matrix product uses row-column dot products")
    store.apply_gated_mastery_update("learner", _performance_update(), session_id="lesson", turn_id="answer")
    store.apply_gated_mastery_update(
        "learner", _performance_update(concept_id="rejected", evidence_type="self_report"),
        session_id="lesson", turn_id="answer",
    )
    before = store.get_full_learner_state("learner")
    with closing(sqlite3.connect(store.db_path)) as conn:
        conn.execute("ALTER TABLE evidence_records DROP COLUMN review_advanced")
        conn.commit()
    reopened = SQLiteStore(store.db_path)
    assert reopened.get_full_learner_state("learner").model_dump(exclude={"updated_at"}) == before.model_dump(
        exclude={"updated_at"},
    )
    for concept in ("matrix", "rejected"):
        _, state = reopened.apply_gated_mastery_update(
            "learner", _performance_update(concept_id=concept, evidence_quote="compute their dot product"),
            session_id="lesson", turn_id="answer",
        )
        assert (state.interval_days, state.review_count) == (1, 1)
    after = SQLiteStore(store.db_path).get_full_learner_state("learner")
    assert after.profile == before.profile
    assert after.user_insights == before.user_insights
    assert after.proposition_graph == before.proposition_graph
    assert {e.evidence_id for e in before.evidence_records} < {e.evidence_id for e in after.evidence_records}
