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

from pydantic import BaseModel, Field, field_validator, model_validator
from pypdf import PdfReader
from pypdf.errors import PyPdfError

from ..harness.storage.sqlite_store import SQLiteStore


SourceKind = Literal["arxiv", "openalex", "web"]
SourceForm = Literal["excerpt", "summary"]


_HAN_RUN = re.compile(r"[\u3400-\u4dbf\u4e00-\u9fff\U00020000-\U0002fa1f\U00030000-\U000323af]+")
_QUESTION_WORDS = re.compile(r"为什么|什么|怎么|怎样|如何|哪些|是否|可以|应该")
_SURROGATE = re.compile(r"[\ud800-\udfff]")
_PDF_UNMAPPED_GLYPH = re.compile(r"[\x00-\x08\x0e-\x1f]")
_MATERIAL_NUMBER = re.compile(r"^(P\d+)\s*[·:：]\s*", re.I)
_PUBLICATION_HEADER = re.compile(r"^Published as a (?:conference|workshop) paper at \S+ \d{4}\s+", re.I)
_PAPER_FILE_SUFFIX = re.compile(r"[_ -](?:arxiv[_ -]?\d{4}\.\d{4,5}(?:v\d+)?|[a-z]+\d{4})$", re.I)


def source_excerpt(text: str, limit: int = 450, *, offset: int = 0) -> str:
    """Return a verbatim slice without cutting through a Latin word when possible."""
    end = offset + limit
    if end < len(text) and text[end - 1].isalnum() and text[end].isalnum():
        boundary = text.rfind(" ", max(offset, end - 40), end)
        if boundary != -1:
            end = boundary
    return text[offset:end]


def _passage_context(text: str, query: str) -> str:
    """Separate a learner-supplied phrase from the words that follow it in the source."""
    if not re.search(r"逐字|续读|接下来|后面|之后|next words?|following words?", query, re.I):
        return ""
    searchable = text.replace("’", "'")
    for phrase in re.findall(r"[A-Za-zÀ-ÿ’'-]+(?: +[A-Za-zÀ-ÿ’'-]+){2,}", query):
        start = searchable.find(phrase.replace("’", "'"))
        if start < 0 or (start > 0 and text[start - 1].isalnum()):
            continue
        end = start + len(phrase)
        if end < len(text) and text[end].isspace():
            continuation = source_excerpt(text, 160, offset=end).lstrip()
            words = re.findall(r"\w+(?:[’'-]\w+)*", continuation)
            numbered = "、".join(f"{i}={word}" for i, word in enumerate(words[:6], 1))
            return (f"已给短语（不计入续词）：{text[start:end]}\n续文原文：{continuation}"
                    f"\n原文续词序号（以此核对，优先于旧回答）：{numbered}")
    return ""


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


def _title_key(text: str) -> str:
    normalized = unicodedata.normalize("NFKC", text).casefold().replace("_", " ")
    separated = _HAN_RUN.sub(r" \g<0> ", normalized)
    return " ".join(re.findall(r"\w+", separated))


def _title_matches(documents: list[GroundingDocument], query: str) -> list[GroundingDocument]:
    """Match explicit material IDs or the title/name before the subtitle, not body mentions."""
    query_key = f" {_title_key(query)} "
    matches: dict[str, GroundingDocument] = {}
    exact = []
    for document in documents:
        material_number = _MATERIAL_NUMBER.match(document.title)
        if f" {_title_key(document.doc_id)} " in query_key or (
            material_number and f" {material_number[1].casefold()} " in query_key
        ):
            exact.append(document)
            continue
        title = _PUBLICATION_HEADER.sub("", _MATERIAL_NUMBER.sub("", document.title)).removesuffix(" [text]")
        name = re.split("[:：]", title, maxsplit=1)[0]
        if name.lower().endswith(".pdf"):
            name = _PAPER_FILE_SUFFIX.sub("", name[:-4])
        key = _title_key(name)
        if len(key) < 4 or f" {key} " not in query_key:
            continue
        previous = matches.get(key)
        # Prefer an uploaded PDF with extractable text over a duplicate text copy or abstract.
        if previous is None or (document.tier, not document.chunks, not (document.source_path or "").endswith(".pdf")) < (
            previous.tier, not previous.chunks, not (previous.source_path or "").endswith(".pdf")
        ):
            matches[key] = document
    return list({doc.doc_id: doc for doc in [*exact, *matches.values()]}.values())


def _pdf_page_texts(path: Path, data: bytes | None) -> list[str]:
    from .pdf_vision import extract_pdf_text

    source = path if data is None else data
    try:
        reader = PdfReader(str(path) if data is None else BytesIO(data))
        raw_pages = [page.extract_text() or "" for page in reader.pages]
    except PyPdfError as exc:
        try:
            return extract_pdf_text(source)
        except ValueError:
            raise exc  # Neither reader can open this PDF.

    for index, page_text in enumerate(raw_pages):
        if not _SURROGATE.search(page_text):
            continue
        # pypdf can return UTF-16 surrogate pairs instead of Unicode scalar values.
        page_text = page_text.encode("utf-16-le", errors="surrogatepass").decode("utf-16-le", errors="replace")
        if "\ufffd" in page_text:
            try:
                page_text = extract_pdf_text(source, page=index + 1)[0] or page_text
            except ValueError:
                pass  # Preserve the readable text and replacement glyphs on this page.
        raw_pages[index] = page_text
    return raw_pages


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

    @model_validator(mode="after")
    def normalize_public_tier(self) -> GroundingDocument:
        # External pages and papers are not entries in the internal teaching knowledge base.
        if self.tier == "tier2" and self.source_url:
            self.tier = "tier3"
        # Older research records distinguished the downloaded paper from the abstract by the PDF path.
        if self.source_form is None and self.source_kind in {"arxiv", "openalex"}:
            self.source_form = "excerpt" if (self.source_path or "").endswith(".pdf") else "summary"
        return self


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
            for page_idx, page_text in enumerate(_pdf_page_texts(safe_path, data), start=1):
                page_text = _PDF_UNMAPPED_GLYPH.sub("\ufffd", page_text)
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

    @staticmethod
    def _rank_chunks(
        documents: list[GroundingDocument], query: str, *,
        limit: int, allow_fallback: bool,
    ) -> list[GroundingChunk]:
        normalized = unicodedata.normalize("NFKC", query)
        has_han = _HAN_RUN.search(normalized) is not None
        terms = _search_terms((normalized if has_han else query).lower())
        scored: list[tuple[str, int, GroundingChunk]] = []
        first_document: GroundingDocument | None = None
        for doc in documents:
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
        if not scored and first_document and allow_fallback:
            return first_document.chunks[:limit]
        return [chunk for _, _, chunk in scored[:limit]]

    def search_chunks(self, doc_ids: list[str], query: str, *, limit: int = 3,
                      allow_fallback: bool = True) -> list[GroundingChunk]:
        documents = [doc for doc_id in doc_ids if (doc := self.get_document(doc_id)) is not None]
        named = _title_matches(documents, query)
        return self._rank_chunks(named or documents, query, limit=limit, allow_fallback=allow_fallback or bool(named))

    def format_excerpts_for_prompt(
        self, doc_ids: list[str], query: str, *, limit: int = 3,
        reference_query: str = "", include_catalog: bool = False,
        exact_matches: list[str] | None = None,
    ) -> str:
        documents = {doc_id: doc for doc_id in doc_ids if (doc := self.get_document(doc_id)) is not None}
        named = {doc.doc_id: doc for doc in _title_matches(list(documents.values()), query)}
        for doc in _title_matches(list(documents.values()), reference_query):
            named.setdefault(doc.doc_id, doc)
        # Reserve one excerpt per named source before ranking more passages, so a second paper isn't drowned out.
        chunks = [
            chunk for doc in list(named.values())[:limit]
            for chunk in self._rank_chunks([doc], query, limit=1, allow_fallback=True)
        ]
        remaining = limit - len(chunks)
        if remaining:
            ranked = self._rank_chunks(
                list((named or documents).values()), query, limit=limit, allow_fallback=True,
            )
            chunks.extend([chunk for chunk in ranked if chunk not in chunks][:remaining])

        lines: list[str] = []
        if include_catalog and documents:
            def catalog_row(doc: GroundingDocument) -> str:
                kind = "PDF" if (doc.source_path or "").endswith(".pdf") else "文字"
                return f"- {doc.title} | doc_id={doc.doc_id} | {doc.tier} {kind}"

            lines.extend(["课堂已挂载资料（标题 ↔ doc_id）：", *(catalog_row(doc) for doc in documents.values())])
            if named:
                lines.append("问题或课题点名的资料（按篇核对，不能拿别篇转引替代）：")
                lines.extend(catalog_row(doc) for doc in named.values())
            lines.append("定位用摘录（非全文）：")
        for chunk in chunks:
            doc = documents[chunk.doc_id]
            kind = "用户材料"
            if doc.source_url and (doc.source_path or "").endswith(".pdf"):
                kind = "公网论文 PDF"
            elif doc.source_url:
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
            excerpt = source_excerpt(chunk.text)
            suffix = " 〔摘录止，勿补写；请按原锚点续读〕" if len(excerpt) < len(chunk.text) else ""
            lines.append(f"{label}[{chunk.anchor_id}] {excerpt}{suffix}")
            if context := _passage_context(chunk.text, query):
                target = lines if exact_matches is None else exact_matches
                target.append(f"[{chunk.anchor_id}] {context}")
        return "\n".join(lines)
