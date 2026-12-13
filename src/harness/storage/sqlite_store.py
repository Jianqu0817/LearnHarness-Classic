"""SQLite WAL-mode store for 4-layer Learner Memory, Blueprints, Reports, Jobs, Usage, and Grounding."""

from __future__ import annotations

import json
import sqlite3
import uuid
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Iterator, Literal

from ..gates import MIN_EVIDENCE_QUOTE_CHARS, PERFORMANCE_EVIDENCE_TYPES, EvidenceGate, GateDecision
from ..models.assessment_report import AssessmentReport, ProposedMasteryUpdate, RevisionDirective
from ..models.course_intake import CourseIntake
from ..models.learner_state import (
    EvidenceRecord,
    InsightCategory,
    KnowledgeConceptState,
    LearnerProfile,
    LearnerState,
    MisconceptionRecord,
    PropositionGraph,
    PropositionNode,
    ReasoningChain,
    UserInsight,
)
from ..models.lesson_blueprint import CoursePlan, LessonBlueprint, PracticePreference
from ..models.session import JobRecord, PracticeProblem, SessionState, UsageRecord
from .jsonl_store import JsonlSessionStore


_REVIEW_INTERVALS = (1, 3, 7, 21)


def _utc_iso(dt: datetime | None = None) -> str:
    return (dt or datetime.now(timezone.utc)).isoformat()


def _parse_dt(val: str | None) -> datetime | None:
    if not val:
        return None
    return datetime.fromisoformat(val)


def _knowledge_state(row: sqlite3.Row) -> KnowledgeConceptState:
    return KnowledgeConceptState(
        concept_id=row["concept_id"],
        concept_name=row["concept_name"],
        status=row["status"],
        confidence=row["confidence"],
        solo_level=row["solo_level"],
        evidence_ids=json.loads(row["evidence_ids_json"]),
        misconception_ids=json.loads(row["misconception_ids_json"]),
        next_review_at=_parse_dt(row["next_review_at"]),
        interval_days=row["interval_days"],
        review_count=row["review_count"],
        last_assessed_at=_parse_dt(row["last_assessed_at"]),
    )


def _review_schedule(
    interval_days: int, review_count: int, passed: bool, now: datetime,
) -> tuple[int, int, datetime]:
    if passed:
        interval_days = next((days for days in _REVIEW_INTERVALS if days > interval_days), _REVIEW_INTERVALS[-1])
        review_count += 1
    else:
        interval_days, review_count = _REVIEW_INTERVALS[0], 0
    return interval_days, review_count, now + timedelta(days=interval_days)


class SQLiteStore:
    """Thread-safe local SQLite store with WAL mode and code-enforced P2 Evidence Gate."""

    def __init__(self, db_path: Path, *, session_log: JsonlSessionStore | None = None) -> None:
        self.db_path = Path(db_path)
        self._session_log = session_log
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_schema()

    @contextmanager
    def _conn(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(str(self.db_path), timeout=30.0)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL;")
        conn.execute("PRAGMA foreign_keys=ON;")
        try:
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    def _init_schema(self) -> None:
        with self._conn() as conn:
            review_topics_existed = conn.execute(
                "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'concept_review_topics'"
            ).fetchone()
            conn.executescript(
                """
                BEGIN IMMEDIATE;

                CREATE TABLE IF NOT EXISTS learners (
                    learner_id TEXT PRIMARY KEY,
                    profile_json TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS learner_memory_resets (
                    learner_id TEXT PRIMARY KEY,
                    reset_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS knowledge_states (
                    learner_id TEXT NOT NULL,
                    concept_id TEXT NOT NULL,
                    concept_name TEXT NOT NULL,
                    status TEXT NOT NULL,
                    confidence REAL NOT NULL,
                    solo_level INTEGER NOT NULL,
                    evidence_ids_json TEXT NOT NULL,
                    misconception_ids_json TEXT NOT NULL,
                    next_review_at TEXT,
                    last_assessed_at TEXT,
                    interval_days INTEGER NOT NULL DEFAULT 0,
                    review_count INTEGER NOT NULL DEFAULT 0,
                    PRIMARY KEY (learner_id, concept_id)
                );

                CREATE TABLE IF NOT EXISTS concept_review_topics (
                    learner_id TEXT NOT NULL,
                    concept_id TEXT NOT NULL,
                    topic TEXT NOT NULL,
                    PRIMARY KEY (learner_id, concept_id, topic)
                );

                CREATE TABLE IF NOT EXISTS evidence_records (
                    evidence_id TEXT PRIMARY KEY,
                    learner_id TEXT NOT NULL,
                    concept_id TEXT NOT NULL,
                    evidence_type TEXT NOT NULL,
                    evidence_quote TEXT NOT NULL,
                    solo_level INTEGER,
                    session_id TEXT NOT NULL,
                    turn_id TEXT,
                    verified_at TEXT NOT NULL,
                    review_advanced INTEGER
                );

                CREATE TABLE IF NOT EXISTS misconceptions (
                    misconception_id TEXT PRIMARY KEY,
                    learner_id TEXT NOT NULL,
                    concept_id TEXT NOT NULL,
                    description TEXT NOT NULL,
                    repair_strategy TEXT,
                    resolved INTEGER NOT NULL DEFAULT 0,
                    recurrence_count INTEGER NOT NULL DEFAULT 0,
                    evidence_quote TEXT NOT NULL,
                    first_seen_at TEXT NOT NULL,
                    resolved_at TEXT
                );

                CREATE TABLE IF NOT EXISTS propositions (
                    prop_id TEXT PRIMARY KEY,
                    learner_id TEXT NOT NULL,
                    statement TEXT NOT NULL,
                    domain_tag TEXT NOT NULL,
                    source_session_id TEXT,
                    source_anchor TEXT,
                    created_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS reasoning_chains (
                    chain_id TEXT PRIMARY KEY,
                    learner_id TEXT NOT NULL,
                    premise_prop_ids_json TEXT NOT NULL,
                    conclusion_prop_id TEXT NOT NULL,
                    justification TEXT NOT NULL,
                    source_session_id TEXT,
                    created_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS user_insights (
                    insight_id TEXT PRIMARY KEY,
                    learner_id TEXT NOT NULL,
                    category TEXT NOT NULL,
                    summary TEXT NOT NULL,
                    evidence_quote TEXT NOT NULL,
                    confidence REAL NOT NULL,
                    pinned INTEGER NOT NULL DEFAULT 0,
                    user_edited INTEGER NOT NULL DEFAULT 0,
                    deleted INTEGER NOT NULL DEFAULT 0,
                    source_session_id TEXT,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS blueprints (
                    blueprint_id TEXT PRIMARY KEY,
                    session_id TEXT,
                    data_json TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS course_intakes (
                    course_id TEXT PRIMARY KEY,
                    learner_id TEXT NOT NULL,
                    title TEXT NOT NULL,
                    ready INTEGER NOT NULL,
                    data_json TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS course_plans (
                    plan_id TEXT PRIMARY KEY,
                    data_json TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS active_directives (
                    directive_id TEXT PRIMARY KEY,
                    course_key TEXT NOT NULL,
                    session_id TEXT NOT NULL,
                    target_role TEXT NOT NULL,
                    action TEXT NOT NULL,
                    trigger_condition TEXT NOT NULL,
                    acceptance_check TEXT NOT NULL,
                    status TEXT NOT NULL DEFAULT 'open' CHECK(status IN ('open', 'closed')),
                    created_at TEXT NOT NULL,
                    closed_at TEXT
                );

                CREATE UNIQUE INDEX IF NOT EXISTS one_open_directive_per_course
                    ON active_directives (course_key) WHERE status = 'open';

                CREATE TABLE IF NOT EXISTS practice_problems (
                    problem_id TEXT PRIMARY KEY,
                    session_id TEXT NOT NULL,
                    phase TEXT NOT NULL,
                    data_json TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );

                CREATE INDEX IF NOT EXISTS practice_problems_by_session
                    ON practice_problems (session_id, created_at);

                CREATE TABLE IF NOT EXISTS sessions (
                    session_id TEXT PRIMARY KEY,
                    learner_id TEXT NOT NULL,
                    blueprint_id TEXT NOT NULL,
                    topic TEXT NOT NULL,
                    scenario TEXT NOT NULL,
                    data_json TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS assessment_reports (
                    report_id TEXT PRIMARY KEY,
                    session_id TEXT NOT NULL,
                    blueprint_id TEXT NOT NULL,
                    data_json TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS background_jobs (
                    job_id TEXT PRIMARY KEY,
                    session_id TEXT NOT NULL,
                    job_type TEXT NOT NULL,
                    status TEXT NOT NULL,
                    data_json TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS usage_ledger (
                    usage_id TEXT PRIMARY KEY,
                    session_id TEXT NOT NULL,
                    data_json TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS source_documents (
                    doc_id TEXT PRIMARY KEY,
                    title TEXT NOT NULL,
                    source_path TEXT,
                    tier TEXT NOT NULL,
                    chunk_count INTEGER NOT NULL,
                    data_json TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );
                """
            )
            columns = {row["name"] for row in conn.execute("PRAGMA table_info(knowledge_states)")}
            if "interval_days" not in columns:
                conn.execute("ALTER TABLE knowledge_states ADD COLUMN interval_days INTEGER NOT NULL DEFAULT 0")
            if "review_count" not in columns:
                conn.execute("ALTER TABLE knowledge_states ADD COLUMN review_count INTEGER NOT NULL DEFAULT 0")
            evidence_columns = {row["name"] for row in conn.execute("PRAGMA table_info(evidence_records)")}
            if "review_advanced" not in evidence_columns:
                # NULL retains legacy evidence without inventing a historical review outcome.
                conn.execute("ALTER TABLE evidence_records ADD COLUMN review_advanced INTEGER")
            if not review_topics_existed:
                rows = conn.execute(
                    """
                    SELECT DISTINCT ks.learner_id, ks.concept_id, s.topic
                    FROM knowledge_states ks
                    JOIN evidence_records e ON e.learner_id = ks.learner_id AND e.concept_id = ks.concept_id
                    JOIN sessions s ON s.session_id = e.session_id AND s.learner_id = ks.learner_id
                    WHERE ks.next_review_at IS NOT NULL
                    """
                )
                conn.executemany(
                    "INSERT OR IGNORE INTO concept_review_topics (learner_id, concept_id, topic) VALUES (?, ?, ?)",
                    ((row["learner_id"], row["concept_id"], row["topic"].strip().casefold()) for row in rows),
                )

    # -------- L1: Profile --------
    def get_or_create_learner(
        self,
        learner_id: str,
        *,
        display_name: str = "Learner",
        background: str = "",
        target_depth: str = "apply",
        preferred_control_mode: str = "guided",
        practice_preference: PracticePreference = "dual_track",
    ) -> LearnerProfile:
        with self._conn() as conn:
            row = conn.execute(
                "SELECT profile_json FROM learners WHERE learner_id = ?",
                (learner_id,),
            ).fetchone()
            if row is not None:
                return LearnerProfile.model_validate_json(row["profile_json"])
            profile = LearnerProfile(
                learner_id=learner_id,
                display_name=display_name,
                background=background,
                target_depth=target_depth,  # type: ignore[arg-type]
                preferred_control_mode=preferred_control_mode,  # type: ignore[arg-type]
                practice_preference=practice_preference,
            )
            conn.execute(
                "INSERT INTO learners (learner_id, profile_json, updated_at) VALUES (?, ?, ?)",
                (learner_id, profile.model_dump_json(), _utc_iso()),
            )
            return profile

    def update_profile(self, learner_id: str, patch: dict[str, Any]) -> LearnerProfile:
        profile = self.get_or_create_learner(learner_id)
        updated = LearnerProfile.model_validate({**profile.model_dump(), **patch})
        with self._conn() as conn:
            conn.execute(
                "UPDATE learners SET profile_json = ?, updated_at = ? WHERE learner_id = ?",
                (updated.model_dump_json(), _utc_iso(), learner_id),
            )
        return updated

    _LEARNER_TABLES = (
        "learners", "knowledge_states", "concept_review_topics", "evidence_records",
        "misconceptions", "propositions", "reasoning_chains", "user_insights",
    )

    def clear_learner_memory(self, learner_id: str) -> dict[str, int]:
        """Delete one learner's L1-L4 memory. Courses and sessions are left untouched."""
        removed: dict[str, int] = {}
        with self._conn() as conn:
            for table in self._LEARNER_TABLES:
                removed[table] = conn.execute(f"DELETE FROM {table} WHERE learner_id = ?", (learner_id,)).rowcount
            conn.execute("""
                INSERT INTO learner_memory_resets (learner_id, reset_at) VALUES (?, ?)
                ON CONFLICT(learner_id) DO UPDATE SET reset_at = excluded.reset_at
                """, (learner_id, _utc_iso()))
        return removed

    def learner_memory_reset_at(self, learner_id: str) -> datetime | None:
        with self._conn() as conn:
            row = conn.execute("SELECT reset_at FROM learner_memory_resets WHERE learner_id = ?", (learner_id,)).fetchone()
        return _parse_dt(row["reset_at"]) if row else None

    def clear_all_user_data(self) -> dict[str, int]:
        """Delete every row of every table (memory, courses, sessions, documents). The schema is kept."""
        removed: dict[str, int] = {}
        with self._conn() as conn:
            tables = [row["name"] for row in conn.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%'"
            )]
            for table in tables:
                removed[table] = conn.execute(f'DELETE FROM "{table}"').rowcount
        return removed

    # -------- L2: Evidence-Gated Knowledge State & Misconceptions --------
    def apply_gated_mastery_update(
        self,
        learner_id: str,
        update: ProposedMasteryUpdate,
        *,
        session_id: str,
        turn_id: str | None = None,
        evidence_at: datetime | None = None,
        misconception_quote: str = "",
        misconception_at: datetime | None = None,
        topic: str | None = None,
        now: datetime | None = None,
        already_reviewed: bool = False,
    ) -> tuple[GateDecision, KnowledgeConceptState]:
        """Write performance evidence and update mastery and review scheduling together."""
        self.get_or_create_learner(learner_id)
        with self._conn() as conn:
            conn.execute("BEGIN IMMEDIATE")
            # Only a successful review consumes a turn's retrieval opportunity.
            if turn_id is not None:
                performance_types = tuple(sorted(PERFORMANCE_EVIDENCE_TYPES))
                placeholders = ",".join("?" for _ in performance_types)
                duplicate = conn.execute(
                    f"""
                    SELECT 1 FROM evidence_records e
                    WHERE learner_id=? AND concept_id=? AND session_id=? AND turn_id=?
                      AND (review_advanced=1 OR (
                        review_advanced IS NULL
                        AND evidence_type IN ({placeholders})
                        AND length(trim(evidence_quote)) >= ?
                        AND evidence_quote != '(no verbatim quote)'
                        AND NOT EXISTS (
                            SELECT 1 FROM misconceptions m
                            WHERE m.learner_id=e.learner_id AND m.concept_id=e.concept_id
                              AND m.evidence_quote=e.evidence_quote AND m.first_seen_at=e.verified_at
                        )
                      )) LIMIT 1
                    """,
                    (learner_id, update.concept_id, session_id, turn_id,
                     *performance_types, MIN_EVIDENCE_QUOTE_CHARS),
                ).fetchone()
                # Legacy performance evidence counts as consumed unless rejection or error is known.
                already_reviewed = already_reviewed or duplicate is not None
            return self._apply_gated_mastery_update(
                conn, learner_id, update, session_id=session_id, turn_id=turn_id,
                topic=topic, now=now or datetime.now(timezone.utc), already_reviewed=already_reviewed,
                evidence_at=evidence_at, misconception_quote=misconception_quote, misconception_at=misconception_at,
            )

    @staticmethod
    def _apply_gated_mastery_update(
        conn: sqlite3.Connection,
        learner_id: str,
        update: ProposedMasteryUpdate,
        *,
        session_id: str,
        turn_id: str | None,
        topic: str | None,
        now: datetime,
        review_grade: Literal["passed", "partial", "failed"] | None = None,
        already_reviewed: bool = False,
        evidence_at: datetime | None = None,
        misconception_quote: str = "",
        misconception_at: datetime | None = None,
    ) -> tuple[GateDecision, KnowledgeConceptState]:
        decision = EvidenceGate.evaluate_update(update)
        ev_id = f"ev_{uuid.uuid4().hex[:12]}"
        quote = (update.evidence_quote or "").strip() or "(no verbatim quote)"
        conn.execute(
            """
            INSERT INTO evidence_records
            (evidence_id, learner_id, concept_id, evidence_type, evidence_quote, solo_level, session_id, turn_id, verified_at,
             review_advanced)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 0)
            """,
            (
                ev_id,
                learner_id,
                update.concept_id,
                update.evidence_type,
                quote,
                update.solo_level,
                session_id,
                turn_id,
                now.isoformat(),
            ),
        )

        row = conn.execute(
            "SELECT * FROM knowledge_states WHERE learner_id = ? AND concept_id = ?",
            (learner_id, update.concept_id),
        ).fetchone()

        existing_ev_ids: list[str] = json.loads(row["evidence_ids_json"]) if row else []
        existing_misc_ids: list[str] = json.loads(row["misconception_ids_json"]) if row else []
        existing_ev_ids.append(ev_id)

        # Prevent accidental downgrade from previously verified mastered unless misconception detected
        final_status = decision.final_status
        if row and row["status"] == "mastered" and not update.misconception_detected:
            final_status = "mastered"

        if update.misconception_detected:
            misc_id = f"misc_{uuid.uuid4().hex[:10]}"
            existing_misc_ids.append(misc_id)
            conn.execute(
                """
                INSERT INTO misconceptions
                (misconception_id, learner_id, concept_id, description, resolved, recurrence_count, evidence_quote, first_seen_at)
                VALUES (?, ?, ?, ?, 0, 1, ?, ?)
                """,
                (
                    misc_id,
                    learner_id,
                    update.concept_id,
                    update.misconception_detected,
                    misconception_quote,
                    _utc_iso(misconception_at or now),
                ),
            )
            if final_status == "mastered":
                final_status = "tentative"

        interval_days = row["interval_days"] if row else 0
        review_count = row["review_count"] if row else 0
        next_review_at = _parse_dt(row["next_review_at"]) if row else None
        if update.misconception_detected or review_grade == "failed":
            interval_days, review_count, next_review_at = _review_schedule(interval_days, review_count, False, now)
        elif review_grade in (None, "passed") and decision.gate_passed and decision.final_status == "mastered":
            if not already_reviewed:
                interval_days, review_count, next_review_at = _review_schedule(interval_days, review_count, True, now)
                conn.execute("UPDATE evidence_records SET review_advanced = 1 WHERE evidence_id = ?", (ev_id,))
            # A known answer time can establish a repair even if warmup already advanced the schedule.
            if evidence_at is not None or not already_reviewed:
                conn.execute(
                    """
                    UPDATE misconceptions SET resolved = 1, resolved_at = ?
                    WHERE learner_id = ? AND concept_id = ? AND resolved = 0 AND first_seen_at < ?
                    """,
                    (_utc_iso(now), learner_id, update.concept_id, _utc_iso(evidence_at or now)),
                )
        if topic is None:
            lesson = conn.execute("SELECT topic FROM sessions WHERE session_id = ?", (session_id,)).fetchone()
            topic = lesson["topic"] if lesson else None
        if topic:
            conn.execute(
                "INSERT OR IGNORE INTO concept_review_topics (learner_id, concept_id, topic) VALUES (?, ?, ?)",
                (learner_id, update.concept_id, topic.strip().casefold()),
            )

        confidence = (
            0.88 if final_status == "mastered" else (0.45 if final_status == "tentative" else 0.1)
        )
        state = KnowledgeConceptState(
            concept_id=update.concept_id,
            concept_name=update.concept_name,
            status=final_status,
            confidence=confidence,
            solo_level=update.solo_level,
            evidence_ids=existing_ev_ids,
            misconception_ids=existing_misc_ids,
            next_review_at=next_review_at,
            interval_days=interval_days,
            review_count=review_count,
            last_assessed_at=now,
        )

        conn.execute(
            """
            INSERT INTO knowledge_states
            (learner_id, concept_id, concept_name, status, confidence, solo_level, evidence_ids_json,
             misconception_ids_json, next_review_at, interval_days, review_count, last_assessed_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(learner_id, concept_id) DO UPDATE SET
                concept_name=excluded.concept_name,
                status=excluded.status,
                confidence=excluded.confidence,
                solo_level=excluded.solo_level,
                evidence_ids_json=excluded.evidence_ids_json,
                misconception_ids_json=excluded.misconception_ids_json,
                next_review_at=excluded.next_review_at,
                interval_days=excluded.interval_days,
                review_count=excluded.review_count,
                last_assessed_at=excluded.last_assessed_at
            """,
            (
                learner_id,
                state.concept_id,
                state.concept_name,
                state.status,
                state.confidence,
                state.solo_level,
                json.dumps(state.evidence_ids),
                json.dumps(state.misconception_ids),
                _utc_iso(state.next_review_at) if state.next_review_at else None,
                state.interval_days,
                state.review_count,
                now.isoformat(),
            ),
        )
        return decision, state

    def record_review_outcome(
        self, learner_id: str, concept_id: str, passed: bool, *, now: datetime | None = None,
    ) -> KnowledgeConceptState | None:
        """Advance or reset a known concept's review interval; mastery remains evidence-gated."""
        with self._conn() as conn:
            conn.execute("BEGIN IMMEDIATE")
            return self._record_review_outcome(conn, learner_id, concept_id, passed, now or datetime.now(timezone.utc))

    @staticmethod
    def _record_review_outcome(
        conn: sqlite3.Connection, learner_id: str, concept_id: str, passed: bool, now: datetime,
    ) -> KnowledgeConceptState | None:
        row = conn.execute(
            "SELECT * FROM knowledge_states WHERE learner_id = ? AND concept_id = ?", (learner_id, concept_id),
        ).fetchone()
        if row is None:
            return None
        state = _knowledge_state(row)
        state.interval_days, state.review_count, state.next_review_at = _review_schedule(
            state.interval_days, state.review_count, passed, now,
        )
        conn.execute(
            """
            UPDATE knowledge_states SET interval_days = ?, review_count = ?, next_review_at = ?
            WHERE learner_id = ? AND concept_id = ?
            """,
            (state.interval_days, state.review_count, _utc_iso(state.next_review_at), learner_id, concept_id),
        )
        return state

    def list_due_reviews(
        self, learner_id: str, *, topic: str = "", limit: int = 3, now: datetime | None = None,
    ) -> list[KnowledgeConceptState]:
        """Due local concepts, including tentative items after a documented mistake."""
        sql = """
            SELECT ks.* FROM knowledge_states ks
            WHERE ks.learner_id = ? AND julianday(ks.next_review_at) <= julianday(?)
        """
        args: list[str | int] = [learner_id, _utc_iso(now)]
        if topic.strip():
            sql += """
                AND EXISTS (
                    SELECT 1 FROM concept_review_topics t
                    WHERE t.learner_id = ks.learner_id AND t.concept_id = ks.concept_id AND t.topic = ?
                )
            """
            args.append(topic.strip().casefold())
        sql += " ORDER BY julianday(ks.next_review_at), ks.concept_id LIMIT ?"
        args.append(limit)
        with self._conn() as conn:
            return [_knowledge_state(row) for row in conn.execute(sql, args)]

    # -------- L3: Proposition Graph --------
    def upsert_proposition(
        self,
        learner_id: str,
        *,
        statement: str,
        domain_tag: str = "general",
        source_session_id: str | None = None,
        source_anchor: str | None = None,
        prop_id: str | None = None,
    ) -> PropositionNode:
        self.get_or_create_learner(learner_id)
        with self._conn() as conn:
            existing = conn.execute(
                "SELECT * FROM propositions WHERE learner_id = ? AND statement = ?",
                (learner_id, statement.strip()),
            ).fetchone()
            if existing is not None:
                return PropositionNode(
                    prop_id=existing["prop_id"],
                    statement=existing["statement"],
                    domain_tag=existing["domain_tag"],
                    source_session_id=existing["source_session_id"],
                    source_anchor=existing["source_anchor"],
                    created_at=_parse_dt(existing["created_at"]) or datetime.now(timezone.utc),
                )
            node = PropositionNode(
                prop_id=prop_id or f"prop_{uuid.uuid4().hex[:10]}",
                statement=statement.strip(),
                domain_tag=domain_tag,
                source_session_id=source_session_id,
                source_anchor=source_anchor,
            )
            conn.execute(
                """
                INSERT INTO propositions (prop_id, learner_id, statement, domain_tag, source_session_id, source_anchor, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    node.prop_id,
                    learner_id,
                    node.statement,
                    node.domain_tag,
                    node.source_session_id,
                    node.source_anchor,
                    node.created_at.isoformat(),
                ),
            )
            return node

    def add_reasoning_chain(
        self,
        learner_id: str,
        *,
        premise_prop_ids: list[str],
        conclusion_prop_id: str,
        justification: str = "",
        source_session_id: str | None = None,
    ) -> ReasoningChain:
        chain = ReasoningChain(
            chain_id=f"chain_{uuid.uuid4().hex[:10]}",
            premise_prop_ids=premise_prop_ids,
            conclusion_prop_id=conclusion_prop_id,
            justification=justification,
            source_session_id=source_session_id,
        )
        with self._conn() as conn:
            conn.execute(
                """
                INSERT INTO reasoning_chains
                (chain_id, learner_id, premise_prop_ids_json, conclusion_prop_id, justification, source_session_id, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    chain.chain_id,
                    learner_id,
                    json.dumps(chain.premise_prop_ids),
                    chain.conclusion_prop_id,
                    chain.justification,
                    chain.source_session_id,
                    chain.created_at.isoformat(),
                ),
            )
        return chain

    # -------- L4: Transparent User Insights --------
    def add_user_insight(
        self,
        learner_id: str,
        *,
        category: InsightCategory,
        summary: str,
        evidence_quote: str,
        confidence: float = 0.75,
        source_session_id: str | None = None,
        pinned: bool = False,
        user_edited: bool = False,
    ) -> UserInsight:
        self.get_or_create_learner(learner_id)
        insight = UserInsight(
            insight_id=f"ins_{uuid.uuid4().hex[:10]}",
            category=category,
            summary=summary.strip(),
            evidence_quote=evidence_quote.strip() or "(user-provided)",
            confidence=confidence,
            pinned=pinned,
            user_edited=user_edited,
            source_session_id=source_session_id,
        )
        with self._conn() as conn:
            self._insert_user_insight(conn, learner_id, insight)
        return insight

    @staticmethod
    def _insert_user_insight(conn: sqlite3.Connection, learner_id: str, insight: UserInsight) -> None:
        conn.execute(
            """
            INSERT INTO user_insights
            (insight_id, learner_id, category, summary, evidence_quote, confidence, pinned, user_edited,
             deleted, source_session_id, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, 0, ?, ?, ?)
            """,
            (
                insight.insight_id,
                learner_id,
                insight.category,
                insight.summary,
                insight.evidence_quote,
                insight.confidence,
                int(insight.pinned),
                int(insight.user_edited),
                insight.source_session_id,
                insight.created_at.isoformat(),
                insight.updated_at.isoformat(),
            ),
        )

    def apply_consolidated_insight(
        self,
        learner_id: str,
        *,
        op: Literal["add", "merge", "supersede"],
        insight_id: str | None,
        category: InsightCategory,
        summary: str,
        evidence_quote: str,
        confidence: float,
        source_session_id: str,
    ) -> bool:
        """Apply one L4 operation. Return whether it inserted a new insight."""
        summary = summary.strip()
        evidence_quote = evidence_quote.strip()
        if not summary or not evidence_quote:
            return False

        with self._conn() as conn:
            # Serialize target lookup and replacement so a supersede commits as one write.
            conn.execute("BEGIN IMMEDIATE")
            target = None
            if op != "add":
                target = conn.execute(
                    "SELECT * FROM user_insights WHERE learner_id = ? AND insight_id = ? AND deleted = 0",
                    (learner_id, insight_id),
                ).fetchone()
                if target is None:
                    return False
                if target["user_edited"]:
                    # A consolidation must not rewrite or replace a learner's correction.
                    return False

            normalized_summary = " ".join(summary.casefold().split())
            peers = conn.execute(
                "SELECT insight_id, summary FROM user_insights WHERE learner_id = ? AND deleted = 0",
                (learner_id,),
            )
            duplicate = any(
                (target is None or row["insight_id"] != target["insight_id"])
                and " ".join(row["summary"].casefold().split()) == normalized_summary
                for row in peers
            )

            now_iso = _utc_iso()
            if op == "merge":
                assert target is not None
                if not duplicate:
                    same_evidence = (
                        source_session_id == target["source_session_id"]
                        and evidence_quote == target["evidence_quote"]
                    )
                    boosted = target["confidence"] + (0.0 if same_evidence else 0.05)
                    conn.execute(
                        """
                        UPDATE user_insights
                        SET summary = ?, evidence_quote = ?, confidence = ?, source_session_id = ?, updated_at = ?
                        WHERE insight_id = ?
                        """,
                        (
                            summary, evidence_quote, min(1.0, max(confidence, boosted)),
                            source_session_id, now_iso, target["insight_id"],
                        ),
                    )
                return False

            if op == "supersede":
                assert target is not None
                conn.execute(
                    "UPDATE user_insights SET deleted = 1, updated_at = ? WHERE insight_id = ?",
                    (now_iso, target["insight_id"]),
                )
            if duplicate:
                return False

            self._insert_user_insight(
                conn,
                learner_id,
                UserInsight(
                    insight_id=f"ins_{uuid.uuid4().hex[:10]}",
                    category=category,
                    summary=summary,
                    evidence_quote=evidence_quote,
                    confidence=confidence,
                    source_session_id=source_session_id,
                ),
            )
            return True

    def update_user_insight(
        self,
        learner_id: str,
        insight_id: str,
        *,
        summary: str | None = None,
        pinned: bool | None = None,
    ) -> UserInsight | None:
        with self._conn() as conn:
            conn.execute("BEGIN IMMEDIATE")
            row = conn.execute(
                "SELECT * FROM user_insights WHERE learner_id = ? AND insight_id = ? AND deleted = 0",
                (learner_id, insight_id),
            ).fetchone()
            if row is None:
                return None
            new_summary = summary.strip() if summary is not None else row["summary"]
            new_pinned = int(pinned) if pinned is not None else row["pinned"]
            new_edited = 1 if summary is not None else row["user_edited"]
            now_iso = _utc_iso()
            conn.execute(
                """
                UPDATE user_insights
                SET summary = ?, pinned = ?, user_edited = ?, updated_at = ?
                WHERE learner_id = ? AND insight_id = ?
                """,
                (new_summary, new_pinned, new_edited, now_iso, learner_id, insight_id),
            )
            return UserInsight(
                insight_id=row["insight_id"],
                category=row["category"],
                summary=new_summary,
                evidence_quote=row["evidence_quote"],
                confidence=row["confidence"],
                pinned=bool(new_pinned),
                user_edited=bool(new_edited),
                deleted=False,
                source_session_id=row["source_session_id"],
                created_at=_parse_dt(row["created_at"]) or datetime.now(timezone.utc),
                updated_at=_parse_dt(now_iso) or datetime.now(timezone.utc),
            )

    def delete_user_insight(self, learner_id: str, insight_id: str) -> bool:
        with self._conn() as conn:
            cur = conn.execute(
                "UPDATE user_insights SET deleted = 1, updated_at = ? WHERE learner_id = ? AND insight_id = ?",
                (_utc_iso(), learner_id, insight_id),
            )
            return cur.rowcount > 0

    def list_user_insights(self, learner_id: str, *, include_deleted: bool = False) -> list[UserInsight]:
        """Rank by pin and effective confidence; unpinned scores halve at 90 days."""
        query = """
            SELECT *, CASE WHEN pinned = 1 THEN confidence
                ELSE confidence / (1.0 + MAX(0.0, julianday('now') - julianday(updated_at)) / 90.0)
            END AS decayed_score
            FROM user_insights WHERE learner_id = ?
        """
        if not include_deleted:
            query += " AND deleted = 0"
        query += " ORDER BY pinned DESC, decayed_score DESC, updated_at DESC, insight_id"
        with self._conn() as conn:
            return [
                UserInsight(
                    insight_id=row["insight_id"],
                    category=row["category"],
                    summary=row["summary"],
                    evidence_quote=row["evidence_quote"],
                    confidence=row["confidence"],
                    pinned=bool(row["pinned"]),
                    user_edited=bool(row["user_edited"]),
                    deleted=bool(row["deleted"]),
                    source_session_id=row["source_session_id"],
                    created_at=_parse_dt(row["created_at"]) or datetime.now(timezone.utc),
                    updated_at=_parse_dt(row["updated_at"]) or datetime.now(timezone.utc),
                )
                for row in conn.execute(query, (learner_id,))
            ]

    def get_full_learner_state(
        self, learner_id: str, *, include_deleted_insights: bool = False, create_if_missing: bool = True,
    ) -> LearnerState:
        profile = self.get_or_create_learner(learner_id) if create_if_missing else None
        with self._conn() as conn:
            if profile is None:
                row = conn.execute(
                    "SELECT profile_json FROM learners WHERE learner_id = ?", (learner_id,),
                ).fetchone()
                profile = (LearnerProfile.model_validate_json(row["profile_json"])
                           if row is not None else LearnerProfile(learner_id=learner_id))
            ks_rows = conn.execute(
                "SELECT * FROM knowledge_states WHERE learner_id = ?",
                (learner_id,),
            ).fetchall()
            knowledge_states = {row["concept_id"]: _knowledge_state(row) for row in ks_rows}

            misc_rows = conn.execute(
                "SELECT * FROM misconceptions WHERE learner_id = ? ORDER BY first_seen_at DESC",
                (learner_id,),
            ).fetchall()
            misconceptions = [
                MisconceptionRecord(
                    misconception_id=r["misconception_id"],
                    concept_id=r["concept_id"],
                    description=r["description"],
                    repair_strategy=r["repair_strategy"],
                    resolved=bool(r["resolved"]),
                    recurrence_count=r["recurrence_count"],
                    evidence_quote=r["evidence_quote"],
                    first_seen_at=_parse_dt(r["first_seen_at"]) or datetime.now(timezone.utc),
                    resolved_at=_parse_dt(r["resolved_at"]),
                )
                for r in misc_rows
            ]

            ev_rows = conn.execute(
                "SELECT * FROM evidence_records WHERE learner_id = ? ORDER BY verified_at DESC LIMIT 100",
                (learner_id,),
            ).fetchall()
            evidence_records = [
                EvidenceRecord(
                    evidence_id=r["evidence_id"],
                    concept_id=r["concept_id"],
                    evidence_type=r["evidence_type"],
                    evidence_quote=r["evidence_quote"],
                    solo_level=r["solo_level"],
                    session_id=r["session_id"],
                    turn_id=r["turn_id"],
                    verified_at=_parse_dt(r["verified_at"]) or datetime.now(timezone.utc),
                )
                for r in ev_rows
            ]

            prop_rows = conn.execute(
                "SELECT * FROM propositions WHERE learner_id = ? ORDER BY created_at ASC",
                (learner_id,),
            ).fetchall()
            propositions = [
                PropositionNode(
                    prop_id=r["prop_id"],
                    statement=r["statement"],
                    domain_tag=r["domain_tag"],
                    source_session_id=r["source_session_id"],
                    source_anchor=r["source_anchor"],
                    created_at=_parse_dt(r["created_at"]) or datetime.now(timezone.utc),
                )
                for r in prop_rows
            ]

            chain_rows = conn.execute(
                "SELECT * FROM reasoning_chains WHERE learner_id = ? ORDER BY created_at ASC",
                (learner_id,),
            ).fetchall()
            chains = [
                ReasoningChain(
                    chain_id=r["chain_id"],
                    premise_prop_ids=json.loads(r["premise_prop_ids_json"]),
                    conclusion_prop_id=r["conclusion_prop_id"],
                    justification=r["justification"],
                    source_session_id=r["source_session_id"],
                    created_at=_parse_dt(r["created_at"]) or datetime.now(timezone.utc),
                )
                for r in chain_rows
            ]

        return LearnerState(
            profile=profile,
            knowledge_states=knowledge_states,
            misconceptions=misconceptions,
            evidence_records=evidence_records,
            proposition_graph=PropositionGraph(propositions=propositions, chains=chains),
            user_insights=self.list_user_insights(learner_id, include_deleted=include_deleted_insights),
        )

    # -------- Blueprints / Sessions / Reports / Jobs / Usage / Grounding --------
    def save_blueprint(self, blueprint: LessonBlueprint, *, session_id: str | None = None) -> None:
        with self._conn() as conn:
            self._write_blueprint(conn, blueprint, session_id)

    @staticmethod
    def _write_blueprint(conn: sqlite3.Connection, blueprint: LessonBlueprint, session_id: str | None) -> None:
        conn.execute(
            """
            INSERT INTO blueprints (blueprint_id, session_id, data_json, created_at)
            VALUES (?, ?, ?, ?)
            ON CONFLICT(blueprint_id) DO UPDATE SET session_id=excluded.session_id, data_json=excluded.data_json
            """,
            (blueprint.blueprint_id, session_id, blueprint.model_dump_json(), _utc_iso()),
        )

    def get_blueprint(self, blueprint_id: str) -> LessonBlueprint | None:
        with self._conn() as conn:
            row = conn.execute(
                "SELECT data_json FROM blueprints WHERE blueprint_id = ?",
                (blueprint_id,),
            ).fetchone()
            return LessonBlueprint.model_validate_json(row["data_json"]) if row else None

    def save_course_plan(self, plan: CoursePlan) -> None:
        with self._conn() as conn:
            conn.execute(
                """
                INSERT INTO course_plans (plan_id, data_json) VALUES (?, ?)
                ON CONFLICT(plan_id) DO UPDATE SET data_json=excluded.data_json
                """,
                (plan.plan_id, plan.model_dump_json()),
            )

    def get_course_plan(self, plan_id: str) -> CoursePlan | None:
        with self._conn() as conn:
            row = conn.execute("SELECT data_json FROM course_plans WHERE plan_id = ?", (plan_id,)).fetchone()
        return CoursePlan.model_validate_json(row["data_json"]) if row else None

    def set_active_directive(self, course_key: str, session_id: str, directive: RevisionDirective) -> str:
        """Replace only this course's active directive, preserving the earlier record."""
        directive_id = f"directive_{uuid.uuid4().hex}"
        created_at = _utc_iso()
        with self._conn() as conn:
            conn.execute(
                "UPDATE active_directives SET status = 'closed', closed_at = ? WHERE course_key = ? AND status = 'open'",
                (created_at, course_key),
            )
            conn.execute(
                """
                INSERT INTO active_directives
                    (directive_id, course_key, session_id, target_role, action, trigger_condition,
                     acceptance_check, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (directive_id, course_key, session_id, directive.target_role, directive.action,
                 directive.trigger_condition, directive.acceptance_check, created_at),
            )
        return directive_id

    def get_active_directive(self, course_key: str) -> dict[str, str] | None:
        with self._conn() as conn:
            row = conn.execute(
                """
                SELECT directive_id, course_key, session_id, target_role, action, trigger_condition,
                       acceptance_check, status, created_at
                FROM active_directives WHERE course_key = ? AND status = 'open'
                """,
                (course_key,),
            ).fetchone()
        return dict(row) if row else None

    def close_active_directive(self, course_key: str, directive_id: str) -> bool:
        with self._conn() as conn:
            result = conn.execute(
                """
                UPDATE active_directives SET status = 'closed', closed_at = ?
                WHERE course_key = ? AND directive_id = ? AND status = 'open'
                """,
                (_utc_iso(), course_key, directive_id),
            )
        return result.rowcount == 1

    def save_intake(self, draft: CourseIntake) -> None:
        draft.updated_at = datetime.now(timezone.utc)
        with self._conn() as conn:
            conn.execute(
                """
                INSERT INTO course_intakes (course_id, learner_id, title, ready, data_json, updated_at)
                VALUES (?, ?, ?, ?, ?, ?)
                ON CONFLICT(course_id) DO UPDATE SET title=excluded.title, ready=excluded.ready,
                    data_json=excluded.data_json, updated_at=excluded.updated_at
                """,
                (draft.course_id, draft.learner_id, draft.title, draft.ready,
                 draft.model_dump_json(), draft.updated_at.isoformat()),
            )

    def get_intake(self, course_id: str) -> CourseIntake | None:
        with self._conn() as conn:
            row = conn.execute(
                "SELECT data_json FROM course_intakes WHERE course_id = ?", (course_id,)
            ).fetchone()
        return CourseIntake.model_validate_json(row["data_json"]) if row else None

    def list_courses(self, learner_id: str) -> list[dict[str, str]]:
        """Existing classrooms and unfinished interviews share one entry per conversation."""
        with self._conn() as conn:
            rows = conn.execute(
                """
                SELECT session_id AS id, topic AS title, 'lesson' AS phase, updated_at
                FROM sessions WHERE learner_id = ?
                UNION ALL
                SELECT course_id AS id, title, CASE WHEN ready THEN 'ready' ELSE 'intake' END AS phase, updated_at
                FROM course_intakes d WHERE learner_id = ?
                    AND NOT EXISTS (SELECT 1 FROM sessions s WHERE s.session_id = d.course_id)
                ORDER BY updated_at DESC, id
                """,
                (learner_id, learner_id),
            ).fetchall()
        return [dict(row) for row in rows]

    def save_session(self, session: SessionState) -> None:
        with self._conn() as conn:
            self._write_session(conn, session)

    @staticmethod
    def _write_session(conn: sqlite3.Connection, session: SessionState) -> None:
        conn.execute(
            """
            INSERT INTO sessions (session_id, learner_id, blueprint_id, topic, scenario, data_json, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(session_id) DO UPDATE SET
                blueprint_id=excluded.blueprint_id,
                data_json=excluded.data_json,
                updated_at=excluded.updated_at
            """,
            (
                session.session_id, session.learner_id, session.blueprint_id,
                session.topic, session.scenario, session.model_dump_json(), _utc_iso(session.updated_at),
            ),
        )

    def get_session(self, session_id: str) -> SessionState | None:
        with self._conn() as conn:
            row = conn.execute(
                "SELECT data_json FROM sessions WHERE session_id = ?",
                (session_id,),
            ).fetchone()
            return SessionState.model_validate_json(row["data_json"]) if row else None

    def list_sessions(self, *, learner_id: str | None = None) -> list[SessionState]:
        with self._conn() as conn:
            rows = conn.execute(
                "SELECT data_json FROM sessions WHERE (? IS NULL OR learner_id = ?) ORDER BY updated_at DESC",
                (learner_id, learner_id),
            ).fetchall()
            return [SessionState.model_validate_json(r["data_json"]) for r in rows]

    def list_recent_learner_topics(
        self, learner_id: str, *, exclude_session_id: str | None = None, limit: int = 4,
    ) -> list[str]:
        reset_at = self.learner_memory_reset_at(learner_id)
        with self._conn() as conn:
            rows = conn.execute(
                """
                SELECT session_id, topic, json_extract(data_json, '$.created_at') AS created_at
                FROM sessions
                WHERE learner_id = ? AND session_id IS NOT ?
                  AND COALESCE(json_extract(data_json, '$.kind'), 'teaching') != 'practice'
                  AND updated_at > ?
                ORDER BY updated_at DESC, session_id
                """,
                (learner_id, exclude_session_id, _utc_iso(reset_at) if reset_at is not None else ""),
            ).fetchall()
        topics = (row["topic"].strip() for row in rows)
        if reset_at is not None:
            active_topics: list[tuple[datetime, str]] = []
            for row in rows:
                created_at = _parse_dt(row["created_at"])
                # Settings changes update the session row, but only a new lesson or a learner turn repopulates recall.
                learner_turns = self._learner_turn_times(row["session_id"], after=reset_at)
                if created_at is not None and created_at > reset_at:
                    learner_turns.append(created_at)
                if learner_turns:
                    active_topics.append((max(learner_turns), row["topic"].strip()))
            active_topics.sort(key=lambda activity: activity[0], reverse=True)
            topics = (topic for _, topic in active_topics)
        return list(dict.fromkeys(topic for topic in topics if topic))[:max(0, limit)]

    def _learner_turn_times(self, session_id: str, *, after: datetime | None) -> list[datetime]:
        if self._session_log is None:
            return []
        return [message.created_at for message in self._session_log.read_visible_messages(session_id, after=after)
                if message.role == "user"]

    def find_unconsolidated_session(
        self, learner_id: str, *, exclude_session_id: str | None = None, min_learner_turns: int = 0,
    ) -> str | None:
        reset_at = self.learner_memory_reset_at(learner_id)
        with self._conn() as conn:
            rows = conn.execute(
                """
                SELECT s.session_id, (
                    SELECT MAX(json_extract(j.data_json, '$.created_at'))
                    FROM background_jobs j
                    WHERE j.session_id = s.session_id AND j.job_type = 'consolidate_memory' AND j.status = 'completed'
                ) AS last_completed_job_at
                FROM sessions s
                WHERE s.learner_id = ? AND s.session_id IS NOT ?
                  AND COALESCE(json_extract(s.data_json, '$.kind'), 'teaching') != 'practice'
                  AND NOT EXISTS (
                      SELECT 1 FROM background_jobs j
                      WHERE j.session_id = s.session_id AND j.job_type = 'consolidate_memory'
                        AND j.status IN ('queued', 'running')
                  )
                ORDER BY s.updated_at DESC, s.session_id
                """,
                (learner_id, exclude_session_id),
            ).fetchall()
        for row in rows:
            session_id = row["session_id"]
            submitted_at = _parse_dt(row["last_completed_job_at"])
            if reset_at is None and submitted_at is not None:
                continue
            if reset_at is not None or min_learner_turns:
                # Only turns newer than the reset and its completed job coverage count towards another run.
                cutoff = max(reset_at, submitted_at) if reset_at is not None and submitted_at is not None else reset_at
                learner_turns = self._learner_turn_times(session_id, after=cutoff)
                if len(learner_turns) < max(1, min_learner_turns):
                    continue
            return session_id
        return None

    @staticmethod
    def _write_practice_problem(conn: sqlite3.Connection, problem: PracticeProblem) -> None:
        conn.execute(
            """
            INSERT INTO practice_problems (problem_id, session_id, phase, data_json, created_at)
            VALUES (?, ?, ?, ?, ?)
            ON CONFLICT(problem_id) DO UPDATE SET phase=excluded.phase, data_json=excluded.data_json
            WHERE practice_problems.phase != 'closed' AND practice_problems.session_id = excluded.session_id
            """,
            (problem.problem_id, problem.session_id, problem.phase, problem.model_dump_json(), _utc_iso(problem.created_at)),
        )

    @staticmethod
    def _set_practice_session_problem(
        conn: sqlite3.Connection, session: SessionState, problem_id: str | None,
    ) -> None:
        session.active_problem_id = problem_id
        session.updated_at = datetime.now(timezone.utc)
        conn.execute(
            "UPDATE sessions SET data_json = ?, updated_at = ? WHERE session_id = ?",
            (session.model_dump_json(), _utc_iso(session.updated_at), session.session_id),
        )

    def open_practice_problem(self, problem: PracticeProblem) -> bool:
        if problem.phase != "awaiting_attempt":
            return False
        with self._conn() as conn:
            conn.execute("BEGIN IMMEDIATE")
            row = conn.execute(
                "SELECT data_json FROM sessions WHERE session_id = ?", (problem.session_id,),
            ).fetchone()
            if row is None:
                return False
            session = SessionState.model_validate_json(row["data_json"])
            if session.kind != "practice" or session.active_problem_id is not None or session.learner_id != problem.learner_id:
                return False
            if conn.execute("SELECT 1 FROM practice_problems WHERE problem_id = ?", (problem.problem_id,)).fetchone():
                return False
            self._write_practice_problem(conn, problem)
            self._set_practice_session_problem(conn, session, problem.problem_id)
        return True

    def create_practice_session(
        self, session: SessionState, blueprint: LessonBlueprint, problem: PracticeProblem,
    ) -> None:
        """Publish a new session only once its first problem is ready."""
        session_with_problem = session.model_copy(update={"active_problem_id": problem.problem_id})
        with self._conn() as conn:
            self._write_blueprint(conn, blueprint, session.session_id)
            self._write_session(conn, session_with_problem)
            self._write_practice_problem(conn, problem)

    def save_practice_problem(self, problem: PracticeProblem) -> None:
        with self._conn() as conn:
            self._write_practice_problem(conn, problem)

    def get_practice_problem(self, problem_id: str) -> PracticeProblem | None:
        with self._conn() as conn:
            row = conn.execute(
                "SELECT data_json FROM practice_problems WHERE problem_id = ?", (problem_id,),
            ).fetchone()
        return PracticeProblem.model_validate_json(row["data_json"]) if row else None

    def list_practice_problems(self, session_id: str) -> list[PracticeProblem]:
        with self._conn() as conn:
            rows = conn.execute(
                "SELECT data_json FROM practice_problems WHERE session_id = ? ORDER BY created_at, problem_id",
                (session_id,),
            )
            return [PracticeProblem.model_validate_json(row["data_json"]) for row in rows]

    def close_practice_problem(
        self, problem: PracticeProblem, update: ProposedMasteryUpdate | None, *, turn_id: str,
    ) -> tuple[GateDecision, KnowledgeConceptState] | None:
        """Close the active question and record its evidence and review outcome once."""
        if problem.phase != "closed":
            return None
        with self._conn() as conn:
            conn.execute("BEGIN IMMEDIATE")
            row = conn.execute(
                "SELECT data_json FROM sessions WHERE session_id = ?", (problem.session_id,),
            ).fetchone()
            if row is None:
                return None
            session = SessionState.model_validate_json(row["data_json"])
            if session.kind != "practice" or session.active_problem_id != problem.problem_id or session.learner_id != problem.learner_id:
                return None
            closed = conn.execute(
                """
                UPDATE practice_problems SET phase = 'closed', data_json = ?
                WHERE problem_id = ? AND session_id = ? AND phase = 'awaiting_revision'
                """,
                (problem.model_dump_json(), problem.problem_id, problem.session_id),
            )
            if closed.rowcount != 1:
                return None
            self._set_practice_session_problem(conn, session, None)
            now = datetime.now(timezone.utc)
            if update is None:
                if problem.outcome == "failed":
                    self._record_review_outcome(conn, session.learner_id, problem.concept_id, False, now)
                return None
            if update.concept_id != problem.concept_id:
                raise ValueError("Practice evidence must apply to the closed question's concept.")
            return self._apply_gated_mastery_update(
                conn, session.learner_id, update, session_id=session.session_id, turn_id=turn_id,
                topic=session.topic, now=now, review_grade=problem.outcome,
            )

    def save_assessment_report(self, report: AssessmentReport) -> None:
        with self._conn() as conn:
            conn.execute(
                """
                INSERT INTO assessment_reports (report_id, session_id, blueprint_id, data_json, created_at)
                VALUES (?, ?, ?, ?, ?)
                """,
                (
                    report.report_id,
                    report.session_id,
                    report.blueprint_id,
                    report.model_dump_json(),
                    _utc_iso(report.created_at),
                ),
            )

    def list_assessment_reports(self, session_id: str) -> list[AssessmentReport]:
        with self._conn() as conn:
            rows = conn.execute(
                "SELECT data_json FROM assessment_reports WHERE session_id = ? ORDER BY created_at DESC",
                (session_id,),
            ).fetchall()
            return [AssessmentReport.model_validate_json(r["data_json"]) for r in rows]

    def save_job(self, job: JobRecord) -> None:
        with self._conn() as conn:
            conn.execute(
                """
                INSERT INTO background_jobs (job_id, session_id, job_type, status, data_json, updated_at)
                VALUES (?, ?, ?, ?, ?, ?)
                ON CONFLICT(job_id) DO UPDATE SET
                    status=excluded.status,
                    data_json=excluded.data_json,
                    updated_at=excluded.updated_at
                """,
                (
                    job.job_id,
                    job.session_id,
                    job.job_type,
                    job.status,
                    job.model_dump_json(),
                    _utc_iso(job.updated_at),
                ),
            )

    def get_job(self, job_id: str) -> JobRecord | None:
        with self._conn() as conn:
            row = conn.execute(
                "SELECT data_json FROM background_jobs WHERE job_id = ?",
                (job_id,),
            ).fetchone()
            return JobRecord.model_validate_json(row["data_json"]) if row else None

    def list_incomplete_jobs(self) -> list[JobRecord]:
        with self._conn() as conn:
            rows = conn.execute(
                "SELECT data_json FROM background_jobs WHERE status IN ('queued', 'running') ORDER BY updated_at, job_id"
            ).fetchall()
            return [JobRecord.model_validate_json(row["data_json"]) for row in rows]

    def list_jobs(self, session_id: str) -> list[JobRecord]:
        with self._conn() as conn:
            rows = conn.execute(
                "SELECT data_json FROM background_jobs WHERE session_id = ? ORDER BY updated_at DESC",
                (session_id,),
            ).fetchall()
            return [JobRecord.model_validate_json(r["data_json"]) for r in rows]

    def record_usage(self, usage: UsageRecord) -> None:
        with self._conn() as conn:
            conn.execute(
                "INSERT INTO usage_ledger (usage_id, session_id, data_json, created_at) VALUES (?, ?, ?, ?)",
                (usage.usage_id, usage.session_id, usage.model_dump_json(), _utc_iso(usage.created_at)),
            )

    def get_session_usage_summary(self, session_id: str) -> dict[str, Any]:
        with self._conn() as conn:
            rows = conn.execute(
                "SELECT data_json FROM usage_ledger WHERE session_id = ?",
                (session_id,),
            ).fetchall()
        records = [UsageRecord.model_validate_json(r["data_json"]) for r in rows]
        compactions = [r for r in records if r.agent_name == "compaction"]
        return {
            "call_count": len(records),
            "prompt_tokens": sum(r.prompt_tokens for r in records),
            "completion_tokens": sum(r.completion_tokens for r in records),
            "total_tokens": sum(r.total_tokens for r in records),
            "estimated_cost_usd": round(sum(r.estimated_cost_usd for r in records), 6),
            "compaction": {
                "call_count": len(compactions),
                "total_tokens": sum(r.total_tokens for r in compactions),
                "estimated_cost_usd": round(sum(r.estimated_cost_usd for r in compactions), 6),
            },
        }

    def save_source_document(self, doc_id: str, title: str, source_path: str | None, tier: str, chunk_count: int, data_json: str) -> None:
        with self._conn() as conn:
            conn.execute(
                """
                INSERT INTO source_documents (doc_id, title, source_path, tier, chunk_count, data_json, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(doc_id) DO UPDATE SET
                    title=excluded.title,
                    chunk_count=excluded.chunk_count,
                    data_json=excluded.data_json
                """,
                (doc_id, title, source_path, tier, chunk_count, data_json, _utc_iso()),
            )

    def get_source_document(self, doc_id: str) -> dict[str, Any] | None:
        with self._conn() as conn:
            row = conn.execute(
                "SELECT data_json FROM source_documents WHERE doc_id = ?",
                (doc_id,),
            ).fetchone()
            return json.loads(row["data_json"]) if row else None
