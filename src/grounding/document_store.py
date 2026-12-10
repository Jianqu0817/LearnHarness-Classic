"""Anchored source grounding and sensitive-path guard (P3)."""

from __future__ import annotations

import hashlib
import json
import re
import unicodedata
from io import BytesIO, TextIOWrapper
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import Any, Literal
from uuid import NAMESPACE_URL, uuid5

from pydantic import BaseModel, Field, field_validator
from pypdf import PdfReader

from ..harness.storage.sqlite_store import SQLiteStore


SourceKind = Literal["arxiv", "openalex", "web"]
SourceForm = Literal["excerpt", "summary"]


_HAN_RUN = re.compile(r"[\u3400-\u4dbf\u4e00-\u9fff\U00020000-\U0002fa1f\U00030000-\U000323af]+")
_QUESTION_WORDS = re.compile(r"为什么|什么|怎么|怎样|如何|哪些|是否|可以|应该")


def _search_terms(query: str) -> list[str]:
    terms = [word for word in re.findall(r"\w+", _HAN_RUN.sub(" ", query)) if len(word) >= 2]
    han_runs = _HAN_RUN.findall(query)
    han_terms: set[str] = set()
    for run in han_runs:
        for phrase in _QUESTION_WORDS.split(run):
            if len(phrase) > 2:
                han_terms.add(phrase)  # Prefer a phrase that also occurs intact.
            han_terms.update(phrase[i : i + 2] for i in range(len(phrase) - 1))
    if not terms and not han_terms:
        return [run for run in han_runs if len(run) >= 2]
    return terms + list(han_terms)


class GroundingChunk(BaseModel):
    """Anchored paragraph-level excerpt from a source document."""

    anchor_id: str
    doc_id: str
    page: int = 1
    chunk_index: int = 0
    text: str


class GroundingDocument(BaseModel):
    """Ingested local material or public research source."""

    doc_id: str
    title: str
    source_path: str | None = None
    tier: str = "tier1"
    chunks: list[GroundingChunk] = Field(default_factory=list)
    source_url: str | None = None
    published_at: str | None = None
    retrieved_at: str | None = None
    source_kind: SourceKind | None = None
    source_form: SourceForm | None = None
    author: str | None = None

    @field_validator("source_kind", mode="before")
    @classmethod
    def normalize_legacy_source_kind(cls, value: str | None) -> str | None:
        # Keep old documents readable without rewriting stored metadata or anchors.
        if isinstance(value, str) and value not in ("arxiv", "openalex", "web"):
            return "web"
        return value


class SensitivePathError(PermissionError):
    """Raised when attempting to read a protected credential or secret path."""


class EmptyMaterialError(ValueError):
    """Raised before storing an attachment with no extractable text."""


class SensitivePathGuard:
    """Path-based defense-in-depth blocking .env, SSH keys, auth files, and secrets."""

    _BLOCKED_NAMES = (
        ".env",
        "id_rsa",
        "id_ed25519",
        "auth.json",
        "credentials.json",
        "secrets.json",
    )
    _BLOCKED_SUBSTRINGS = (
        ".ssh",
        "credentials",
        "secret",
        ".git/config",
        ".git\\config",
    )

    @classmethod
    def check_path(cls, raw_path: str | Path) -> Path:
        path = Path(raw_path).expanduser().resolve()
        name = path.name.lower()
        normalized = str(path).lower()

        if name in cls._BLOCKED_NAMES or name.startswith(".env."):
            raise SensitivePathError(f"Blocked sensitive path: {path.name}")
        for sub in cls._BLOCKED_SUBSTRINGS:
            if sub in normalized:
                raise SensitivePathError(f"Blocked sensitive path pattern '{sub}': {path.name}")
        return path


class GroundingService:
    """Ingests materials as anchored chunks without changing their source tier."""

    def __init__(self, data_dir: Path, sqlite_store: SQLiteStore) -> None:
        self.grounding_dir = Path(data_dir) / "grounding"
        self.grounding_dir.mkdir(parents=True, exist_ok=True)
        self.sqlite_store = sqlite_store

    @staticmethod
    def _split_paragraphs(text: str) -> list[str]:
        raw_blocks = re.split(r"\n\s*\n+", text.strip())
        chunks: list[str] = []
        for blk in raw_blocks:
            cleaned = re.sub(r"\s+", " ", blk).strip()
            if cleaned:
                chunks.append(cleaned)
        return chunks

    def _save_doc(self, doc: GroundingDocument) -> GroundingDocument:
        payload = doc.model_dump_json(indent=2)
        (self.grounding_dir / f"{doc.doc_id}.json").write_text(payload, encoding="utf-8")
        self.sqlite_store.save_source_document(
            doc_id=doc.doc_id,
            title=doc.title,
            source_path=doc.source_path,
            tier=doc.tier,
            chunk_count=len(doc.chunks),
            data_json=payload,
        )
        return doc

    def ingest_text(
        self, *, title: str, text: str, doc_id: str | None = None,
        tier: Literal["tier1", "tier2", "tier3"] = "tier1",
        source_url: str | None = None, published_at: str | None = None,
        retrieved_at: str | None = None,
        source_kind: SourceKind | None = None, source_form: SourceForm | None = None,
        author: str | None = None,
    ) -> GroundingDocument:
        paragraphs = self._split_paragraphs(text)
        if doc_id:
            resolved_id = doc_id
        elif source_url:
            # Separate public revisions from both other URLs and Tier 1 uploads.
            revision = uuid5(NAMESPACE_URL, "\n".join((source_url, text)))
            resolved_id = f"doc_{revision.hex}"
        else:
            # Reuse old anchors for the same saved text, never for an edited revision.
            legacy_key = f"{title}:{text[:200]}".encode("utf-8")
            legacy_id = f"doc_{hashlib.sha256(legacy_key).hexdigest()[:10]}"
            legacy = self.get_document(legacy_id)
            if (
                legacy is not None
                and legacy.title == title
                and legacy.tier == tier
                and not legacy.source_url
                and not legacy.source_path
                and [chunk.text for chunk in legacy.chunks] == paragraphs
            ):
                resolved_id = legacy_id
            else:
                revision = uuid5(NAMESPACE_URL, json.dumps([title, text], ensure_ascii=False))
                resolved_id = f"doc_{revision.hex}"
        chunks = [
            GroundingChunk(
                anchor_id=f"{resolved_id}#p1:c{idx + 1}",
                doc_id=resolved_id,
                page=1,
                chunk_index=idx + 1,
                text=p,
            )
            for idx, p in enumerate(paragraphs)
        ]
        doc = GroundingDocument(
            doc_id=resolved_id, title=title, chunks=chunks, tier=tier, source_url=source_url,
            published_at=published_at, retrieved_at=retrieved_at, source_kind=source_kind,
            source_form=source_form, author=author,
        )
        return self._save_doc(doc)

    def ingest_file(
        self, file_path: str | Path, *, title: str | None = None, require_text: bool = False,
        managed: bool = False,
    ) -> GroundingDocument:
        """Snapshot a local file unless the caller already owns an immutable stored copy."""
        safe_path = SensitivePathGuard.check_path(file_path)
        if not safe_path.exists():
            raise FileNotFoundError(f"Grounding file not found: {safe_path}")

        doc_title = title or safe_path.name
        path_key = str(safe_path).encode("utf-8")
        if managed:
            doc_id = f"doc_{hashlib.sha256(path_key).hexdigest()[:10]}"
            data = None
        else:
            data = safe_path.read_bytes()
            revision = hashlib.sha256(path_key + b"\0")
            revision.update(data)
            doc_id = f"doc_{revision.hexdigest()}"
        is_pdf = safe_path.suffix.lower() == ".pdf"
        chunks: list[GroundingChunk] = []

        if is_pdf:
            reader = PdfReader(str(safe_path) if data is None else BytesIO(data))
            for page_idx, page in enumerate(reader.pages, start=1):
                page_text = page.extract_text() or ""
                for c_idx, para in enumerate(self._split_paragraphs(page_text), start=1):
                    chunks.append(
                        GroundingChunk(
                            anchor_id=f"{doc_id}#p{page_idx}:c{c_idx}",
                            doc_id=doc_id,
                            page=page_idx,
                            chunk_index=c_idx,
                            text=para,
                        )
                    )
        else:
            if data is None:
                raw_text = safe_path.read_text(encoding="utf-8", errors="replace")
            else:
                with TextIOWrapper(BytesIO(data), encoding="utf-8", errors="replace") as source:
                    raw_text = source.read()
            for c_idx, para in enumerate(self._split_paragraphs(raw_text), start=1):
                chunks.append(
                    GroundingChunk(
                        anchor_id=f"{doc_id}#p1:c{c_idx}",
                        doc_id=doc_id,
                        page=1,
                        chunk_index=c_idx,
                        text=para,
                    )
                )

        if require_text and not chunks:
            if is_pdf:
                raise EmptyMaterialError("没有读到文字。扫描版 PDF 可先转为可复制的文字再添加。")
            raise EmptyMaterialError("没有读到文字，请添加非空的文本材料。")

        stored_path = safe_path
        if data is not None:
            snapshots = self.grounding_dir.resolve() / "files"
            snapshots.mkdir(exist_ok=True)
            stored_path = snapshots / f"{doc_id}{safe_path.suffix.lower()}"
            if not stored_path.is_file():
                with NamedTemporaryFile(dir=snapshots, delete=False) as temp:
                    staged = Path(temp.name)
                    try:
                        temp.write(data)
                        temp.close()
                        staged.replace(stored_path)
                    finally:
                        staged.unlink(missing_ok=True)
            # Another import of the same revision must not change the old title or anchors.
            if existing := self.get_document(doc_id):
                return existing

        doc = GroundingDocument(
            doc_id=doc_id,
            title=doc_title,
            source_path=str(stored_path),
            chunks=chunks,
        )
        return self._save_doc(doc)

    def get_document(self, doc_id: str) -> GroundingDocument | None:
        raw: dict[str, Any] | None = self.sqlite_store.get_source_document(doc_id)
        if raw is None:
            file_path = self.grounding_dir / f"{doc_id}.json"
            if not file_path.exists():
                return None
            raw = json.loads(file_path.read_text(encoding="utf-8"))
        return GroundingDocument.model_validate(raw)

    def search_chunks(self, doc_ids: list[str], query: str, *, limit: int = 3) -> list[GroundingChunk]:
        normalized = unicodedata.normalize("NFKC", query)
        has_han = _HAN_RUN.search(normalized) is not None
        terms = _search_terms((normalized if has_han else query).lower())
        scored: list[tuple[str, int, GroundingChunk]] = []
        first_document: GroundingDocument | None = None
        for doc_id in doc_ids:
            doc = self.get_document(doc_id)
            if doc is None:
                continue
            if doc.chunks and (first_document is None or doc.tier < first_document.tier):
                first_document = doc
            for chunk in doc.chunks:
                # PDF text may use compatibility forms such as Kangxi radicals.
                text = unicodedata.normalize("NFKC", chunk.text) if has_han else chunk.text
                low = text.lower()
                score = sum(1 for t in terms if t in low) if terms else 1
                if score > 0 or not terms:
                    scored.append((doc.tier, score, chunk))
        scored.sort(key=lambda candidate: (candidate[0], -candidate[1]))
        if not scored and first_document:
            return first_document.chunks[:limit]
        return [chunk for _, _, chunk in scored[:limit]]

    def format_excerpts_for_prompt(self, doc_ids: list[str], query: str, *, limit: int = 3) -> str:
        chunks = self.search_chunks(doc_ids, query, limit=limit)
        documents = {doc_id: self.get_document(doc_id) for doc_id in {chunk.doc_id for chunk in chunks}}
        lines = []
        for chunk in chunks:
            doc = documents[chunk.doc_id]
            kind = "用户材料"
            if doc.source_url:
                if doc.source_kind in {"arxiv", "openalex"}:
                    kind = "论文摘要"
                else:
                    kind = "网页摘要" if doc.source_form == "summary" else "网页正文摘录"
                    if doc.author:
                        kind += f" · {doc.author}"
            date_label = "页面日期" if doc.source_kind == "web" else "发布"
            date = f"{date_label} {doc.published_at}" if doc.published_at else "发布日期未知"
            if doc.retrieved_at:
                date += f" · 采集 {doc.retrieved_at}"
            source = f" · {doc.source_url}" if doc.source_url else ""
            label = f"（{doc.tier} · {kind} · {date}{source}） "
            lines.append(f"{label}[{chunk.anchor_id}] {chunk.text[:450]}")
        return "\n".join(lines)
