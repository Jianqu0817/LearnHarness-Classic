"""Bounded network materials and anchored excerpts for a single lesson."""

from __future__ import annotations

import hashlib
import re
from datetime import datetime, timezone
from pathlib import Path
from tempfile import NamedTemporaryFile

from pydantic import BaseModel, Field
from pypdf.errors import PyPdfError

from ..grounding.document_store import (
    EmptyMaterialError, GroundingChunk, GroundingDocument, GroundingService, SensitivePathGuard,
    _search_terms, source_excerpt,
)
from ..grounding.pdf_vision import pdf_page_count
from ..grounding.research import (
    UnsafeSourceUrl, _http_url, fetch_page_text, paper_download_url,
)


class FetchUrlArgs(BaseModel):
    url: str = Field(min_length=1, max_length=4096)


class PaperDownloadArgs(FetchUrlArgs):
    title: str | None = Field(default=None, max_length=300)


class CourseDocumentArgs(BaseModel):
    doc_id: str
    page_start: int = Field(default=1, ge=1)
    max_pages: int = Field(default=3, ge=1, le=3)
    query: str = Field(default="", max_length=300)
    anchor_id: str | None = None
    offset: int = Field(default=0, ge=0)


def resolve_source_highlight(
    grounding: GroundingService, source_doc_ids: list[str], args: dict,
) -> tuple[GroundingDocument, GroundingChunk, str]:
    query = str(args.get("query") or "").strip()
    doc_id = args.get("doc_id")
    anchor = args.get("anchor_id")
    quote = " ".join(str(args.get("quote") or "").split())
    if doc_id and doc_id not in source_doc_ids:
        raise ValueError("只能高亮当前课堂已绑定的资料。")
    scope = [doc_id] if doc_id else source_doc_ids
    if not (anchor or quote or query):
        raise ValueError("请提供已读原文的锚点、逐字引文或明确的定位词。")
    if anchor or quote:
        for candidate in scope:
            doc = grounding.get_document(candidate)
            if doc is None:
                continue
            for chunk in doc.chunks:
                if anchor and str(anchor) != chunk.anchor_id:
                    continue
                if quote:
                    start = chunk.text.find(quote)
                    if start < 0:
                        continue
                    end = start + len(quote)
                    # Reject a clipped Latin word such as "les co" when the PDF says "les contours".
                    if end < len(chunk.text) and re.search(r"[A-Za-zÀ-ÖØ-öø-ÿ0-9]{2}", chunk.text[end - 1:end + 1]):
                        continue
                return doc, chunk, quote or source_excerpt(chunk.text)
        raise ValueError("未在指定资料和锚点核实这段逐字引文。先读取原文，不要补写或换篇。")
    matches = grounding.search_chunks(scope, query, limit=1, allow_fallback=False)
    if matches and (doc := grounding.get_document(matches[0].doc_id)) is not None:
        chunk = matches[0]
        return doc, chunk, source_excerpt(chunk.text)
    raise ValueError("未找到可高亮的已附材料。请按材料标题或编号查目录，再用 doc_id 读取原文。")


async def fetch_course_page(grounding: GroundingService, url: str) -> GroundingDocument:
    target = _http_url(url)
    if target is None:
        raise UnsafeSourceUrl("仅允许默认端口的公开 HTTP(S) 地址。")
    text = await fetch_page_text(str(target))
    if not text.strip():
        raise ValueError("网页没有可读正文。若资料是 PDF，请使用论文下载。")
    return grounding.ingest_text(
        title=f"{target.host}{target.path.rstrip('/')}", text=text,
        tier="tier3", source_url=str(target.copy_with(fragment=None)), source_kind="web", source_form="excerpt",
        retrieved_at=datetime.now(timezone.utc).date().isoformat(),
    )


class _PublicPaperIngest(GroundingService):
    """Add provenance before the existing PDF importer persists its first record."""

    def __init__(self, grounding: GroundingService, source_url: str, arxiv: bool) -> None:
        super().__init__(grounding.grounding_dir.parent, grounding.sqlite_store)
        self.source_url = source_url
        self.arxiv = arxiv

    def _save_doc(self, doc: GroundingDocument) -> GroundingDocument:
        previous = self.get_document(doc.doc_id)
        if previous is not None:
            return previous  # Same content-addressed file already has an origin and stable anchors.
        doc.source_url = self.source_url
        doc.tier = "tier3"
        doc.source_kind = "arxiv" if self.arxiv else "web"
        doc.source_form = "excerpt"
        doc.retrieved_at = datetime.now(timezone.utc).date().isoformat()
        return super()._save_doc(doc)


def ingest_paper_pdf(
    grounding: GroundingService, upload_dir: Path, *, url: str, title: str | None, data: bytes,
) -> GroundingDocument:
    target = paper_download_url(url)
    name = f"net_{hashlib.sha256(data).hexdigest()[:16]}.pdf"
    upload_dir.mkdir(parents=True, exist_ok=True)
    path = upload_dir / name
    if not path.exists():
        with NamedTemporaryFile(dir=upload_dir, prefix=".net_", delete=False) as tmp:
            staging = Path(tmp.name)
            try:
                tmp.write(data)
                tmp.close()
                staging.replace(path)
            finally:
                staging.unlink(missing_ok=True)
    importer = _PublicPaperIngest(grounding, str(target), target.host == "arxiv.org")
    try:
        return importer.ingest_file(
            path, title=title or target.path.rsplit("/", 1)[-1] or target.host, require_text=True, managed=True,
        )
    except EmptyMaterialError:
        path.unlink(missing_ok=True)
        raise
    except (PyPdfError, ValueError) as exc:
        path.unlink(missing_ok=True)
        raise ValueError("无法读取下载的 PDF。请确认论文未加密且文件完整。") from exc


def read_course_document(
    grounding: GroundingService, source_doc_ids: list[str], args: CourseDocumentArgs,
) -> dict:
    if args.doc_id not in source_doc_ids:
        raise ValueError("只可读取当前课堂已绑定的资料。")
    doc = grounding.get_document(args.doc_id)
    if doc is None:
        raise ValueError("找不到此课堂资料。")
    total_pages = max((chunk.page for chunk in doc.chunks), default=1)
    is_pdf = bool(doc.source_path and Path(doc.source_path).suffix.lower() == ".pdf")
    if is_pdf:
        path = SensitivePathGuard.check_path(doc.source_path)
        total_pages = pdf_page_count(path)
    if args.page_start > total_pages:
        raise ValueError(f"资料共 {total_pages} 页，起始页超出范围。")

    page_end = min(args.page_start + args.max_pages, total_pages + 1)
    available_pages = {chunk.page for chunk in doc.chunks}
    missing_text = [page for page in range(args.page_start, page_end) if page not in available_pages]
    terms = set(_search_terms(args.query.casefold()))
    if args.anchor_id:
        candidates = [chunk for chunk in doc.chunks if chunk.anchor_id == args.anchor_id]
        if not candidates:
            raise ValueError("此锚点不属于该资料。")
    else:
        explicit_page = "page_start" in args.model_fields_set
        candidates = [
            chunk for chunk in doc.chunks
            if chunk.page >= args.page_start and (not explicit_page or chunk.page < page_end)
        ]
    if terms and not args.anchor_id:
        matching = [(chunk, sum(term in chunk.text.casefold() for term in terms)) for chunk in candidates]
        pages: dict[int, int] = {}
        candidates = []
        for chunk, score in matching:
            if score:
                candidates.append(chunk)
                pages[chunk.page] = max(score, pages.get(chunk.page, 0))
        selected = set(sorted(pages, key=lambda page: (-pages[page], page))[:args.max_pages])
        candidates = [chunk for chunk in candidates if chunk.page in selected]
    elif not args.anchor_id:
        candidates = [chunk for chunk in candidates if chunk.page < page_end]

    chunks = []
    continuation = None
    # A deliberately selected single page usually fits in one read; multi-page search remains bounded.
    remaining = 6000 if args.max_pages == 1 and "page_start" in args.model_fields_set else 3000
    for index, chunk in enumerate(candidates):
        offset = args.offset if index == 0 else 0
        if offset >= len(chunk.text):
            raise ValueError("续读位置超出该段。")
        if not remaining:
            continuation = {"anchor_id": chunk.anchor_id, "offset": offset}
            break
        excerpt = source_excerpt(chunk.text, remaining, offset=offset)
        truncated = offset + len(excerpt) < len(chunk.text)
        chunks.append({
            "anchor_id": chunk.anchor_id, "page": chunk.page, "text": excerpt,
            "offset": offset, "truncated": truncated,
        })
        remaining -= len(excerpt)
        if truncated:
            continuation = {"anchor_id": chunk.anchor_id, "offset": offset + len(excerpt)}
            break
    return {
        "doc_id": doc.doc_id, "title": doc.title, "tier": doc.tier, "source_url": doc.source_url,
        "source_kind": doc.source_kind, "source_form": doc.source_form,
        "material": "PDF 原文摘录" if is_pdf else "论文摘要（不是全文）" if doc.source_kind in {
            "arxiv", "openalex",
        } else "文档文字摘录",
        "total_pages": total_pages, "returned_pages": sorted({chunk["page"] for chunk in chunks}),
        "chunks": chunks, "continuation": continuation,
        "pages_without_text": missing_text if not args.anchor_id and ("page_start" in args.model_fields_set or not terms) else [],
    }
