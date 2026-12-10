"""Bounded network materials and anchored excerpts for a single lesson."""

from __future__ import annotations

import hashlib
import re
from datetime import datetime, timezone
from pathlib import Path
from tempfile import NamedTemporaryFile

from pydantic import BaseModel, Field
from pypdf import PdfReader
from pypdf.errors import PyPdfError

from ..grounding.document_store import EmptyMaterialError, GroundingDocument, GroundingService, SensitivePathGuard
from ..grounding.research import (
    UnsafeSourceUrl, _http_url, _is_official, fetch_page_text, paper_download_url,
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


async def fetch_course_page(grounding: GroundingService, url: str) -> GroundingDocument:
    target = _http_url(url)
    if target is None:
        raise UnsafeSourceUrl("仅允许默认端口的公开 HTTP(S) 地址。")
    text = await fetch_page_text(str(target))
    if not text.strip():
        raise ValueError("网页没有可读正文。若资料是 PDF，请使用论文下载。")
    return grounding.ingest_text(
        title=f"{target.host}{target.path.rstrip('/')}", text=text,
        tier="tier2" if _is_official(target) else "tier3",
        source_url=str(target.copy_with(fragment=None)), source_kind="web",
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
        doc.tier = "tier2" if self.arxiv else "tier3"
        doc.source_kind = "arxiv" if self.arxiv else "web"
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
        try:
            with path.open("rb") as source:
                total_pages = len(PdfReader(source).pages)
        except PyPdfError as exc:
            raise ValueError("无法读取此 PDF 的页码。") from exc
    if args.page_start > total_pages:
        raise ValueError(f"资料共 {total_pages} 页，起始页超出范围。")

    candidates = [chunk for chunk in doc.chunks if chunk.page >= args.page_start]
    query = args.query.strip().casefold()
    if query:
        terms = set(re.findall(r"\w+", query)) or {query}
        matching = [(chunk, sum(term in chunk.text.casefold() for term in terms)) for chunk in candidates]
        pages: dict[int, int] = {}
        candidates = []
        for chunk, score in matching:
            if score:
                candidates.append(chunk)
                pages[chunk.page] = max(score, pages.get(chunk.page, 0))
        selected = set(sorted(pages, key=lambda page: (-pages[page], page))[:args.max_pages])
    else:
        selected = range(args.page_start, min(args.page_start + args.max_pages, total_pages + 1))

    chunks = []
    remaining = 3000
    for chunk in candidates:
        if chunk.page in selected:
            excerpt = chunk.text[:remaining]
            chunks.append({"anchor_id": chunk.anchor_id, "page": chunk.page, "text": excerpt})
            remaining -= len(excerpt)
            if not remaining:
                break
    return {
        "doc_id": doc.doc_id, "title": doc.title, "tier": doc.tier, "source_url": doc.source_url,
        "material": "PDF 原文摘录" if is_pdf else "文档文字摘录",
        "total_pages": total_pages, "returned_pages": sorted({chunk["page"] for chunk in chunks}),
        "chunks": chunks,
    }
