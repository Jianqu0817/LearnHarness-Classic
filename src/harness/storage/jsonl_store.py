"""Human-inspectable JSONL store for durable messages, UI events, side chats, and compactions."""

from __future__ import annotations

import json
import logging
import os
import tempfile
from datetime import datetime
from pathlib import Path
from typing import TypeVar

from pydantic import BaseModel, ValidationError

from ..models.session import CanonicalMessage, CompactionMarker, SessionState, SideChatExchange
from ..models.ui_events import UIEvent

logger = logging.getLogger(__name__)
T = TypeVar("T", bound=BaseModel)


class JsonlSessionStore:
    """Manages per-session durable JSONL files and atomic meta.json under <data_dir>/sessions/<id>/."""

    def __init__(self, data_dir: Path) -> None:
        self.data_dir = Path(data_dir)
        self.sessions_root = self.data_dir / "sessions"
        self.sessions_root.mkdir(parents=True, exist_ok=True)

    def session_dir(self, session_id: str) -> Path:
        path = self.sessions_root / session_id
        path.mkdir(parents=True, exist_ok=True)
        return path

    @staticmethod
    def _atomic_write_text(target: Path, content: str) -> None:
        target.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp_name = tempfile.mkstemp(dir=str(target.parent), prefix=f".{target.name}.", suffix=".tmp")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                fh.write(content)
            os.replace(tmp_name, target)
        except Exception:
            if os.path.exists(tmp_name):
                os.unlink(tmp_name)
            raise

    @staticmethod
    def _append_model(path: Path, model: BaseModel) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8") as fh:
            fh.write(model.model_dump_json() + "\n")

    @staticmethod
    def _read_models(path: Path, model_cls: type[T], *, seal_tail: bool = False) -> list[T]:
        if not path.exists():
            return []
        # Preserve undecodable bytes as surrogates so validation rejects only the damaged row.
        content = path.read_text(encoding="utf-8", errors="surrogateescape")
        if seal_tail and content and not content.endswith("\n"):
            with path.open("ab") as fh:
                fh.write(b"\n")
        items: list[T] = []
        for idx, line in enumerate(content.splitlines(), start=1):
            stripped = line.strip()
            if not stripped:
                continue
            try:
                items.append(model_cls.model_validate_json(stripped))
            except Exception as exc:
                logger.warning("Skipping corrupt JSONL line %s:%d (%s)", path, idx, exc)
        return items

    def save_meta(self, session: SessionState) -> None:
        path = self.session_dir(session.session_id) / "meta.json"
        self._atomic_write_text(path, session.model_dump_json(indent=2) + "\n")

    def load_meta(self, session_id: str) -> SessionState | None:
        path = self.sessions_root / session_id / "meta.json"
        if not path.exists():
            return None
        return SessionState.model_validate_json(path.read_text(encoding="utf-8"))

    def list_sessions(self) -> list[SessionState]:
        sessions: list[SessionState] = []
        for child in self.sessions_root.iterdir():
            if child.is_dir():
                meta = self.load_meta(child.name)
                if meta is not None:
                    sessions.append(meta)
        sessions.sort(key=lambda s: s.updated_at, reverse=True)
        return sessions

    def append_message(self, message: CanonicalMessage) -> None:
        self._append_model(self.session_dir(message.session_id) / "messages.jsonl", message)

    def read_messages(self, session_id: str) -> list[CanonicalMessage]:
        return self._read_models(self.sessions_root / session_id / "messages.jsonl", CanonicalMessage)

    def read_visible_messages(self, session_id: str, *, after: datetime | None) -> list[CanonicalMessage]:
        return [message for message in self.read_messages(session_id)
                if message.visibility == "user" and (after is None or message.created_at > after)]

    def next_event_seq(self, session_id: str) -> int:
        path = self.session_dir(session_id) / "events.jsonl"
        try:
            with path.open("rb") as fh:
                end = fh.seek(0, os.SEEK_END)
                window = 8 * 1024
                while True:
                    start = max(0, end - window)
                    fh.seek(start)
                    tail = fh.read(end - start)
                    if start:
                        # The first fragment may begin mid-record or mid-UTF-8 character.
                        tail = tail.partition(b"\n")[2]
                    text = tail.decode("utf-8").rstrip()
                    if text:
                        last_line = text.splitlines()[-1].strip()
                        return UIEvent.model_validate_json(last_line).seq + 1
                    if start == 0:
                        return 1
                    window *= 2
        except FileNotFoundError:
            return 1
        except (UnicodeDecodeError, ValidationError):
            # Keep replay's bad-row handling and diagnostics for a damaged tail.
            events = self.read_events(session_id)
            return events[-1].seq + 1 if events else 1

    def append_event(self, event: UIEvent) -> UIEvent:
        path = self.session_dir(event.session_id) / "events.jsonl"
        self._append_model(path, event)
        return event

    def recover_event_log(self, session_id: str) -> list[UIEvent]:
        """Read startup history and separate its final record from subsequent appends."""
        return self._read_models(self.session_dir(session_id) / "events.jsonl", UIEvent, seal_tail=True)

    def read_events(self, session_id: str, *, after_seq: int = 0) -> list[UIEvent]:
        events = self._read_models(self.session_dir(session_id) / "events.jsonl", UIEvent)
        if after_seq > 0:
            return [ev for ev in events if ev.seq > after_seq]
        return events

    def append_compaction(self, marker: CompactionMarker) -> None:
        self._append_model(self.session_dir(marker.session_id) / "compactions.jsonl", marker)

    def read_compactions(self, session_id: str) -> list[CompactionMarker]:
        return self._read_models(self.session_dir(session_id) / "compactions.jsonl", CompactionMarker)

    def append_side_chat(self, exchange: SideChatExchange) -> None:
        self._append_model(self.session_dir(exchange.session_id) / "side_chats.jsonl", exchange)

    def read_side_chats(self, session_id: str, *, undelivered_only: bool = False) -> list[SideChatExchange]:
        items = self._read_models(self.sessions_root / session_id / "side_chats.jsonl", SideChatExchange)
        if undelivered_only:
            return [ex for ex in items if not ex.delivered_to_main]
        return items

    def mark_side_chats_delivered(
        self,
        session_id: str,
        exchange_ids: list[str],
        turn_id: str,
    ) -> None:
        if not exchange_ids:
            return
        id_set = set(exchange_ids)
        path = self.session_dir(session_id) / "side_chats.jsonl"
        items = self.read_side_chats(session_id)
        lines: list[str] = []
        for ex in items:
            if ex.exchange_id in id_set:
                ex = ex.model_copy(update={"delivered_to_main": True, "delivered_turn_id": turn_id})
            lines.append(ex.model_dump_json())
        content = ("\n".join(lines) + "\n") if lines else ""
        self._atomic_write_text(path, content)
