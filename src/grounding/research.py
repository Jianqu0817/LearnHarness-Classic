"""Bounded, source-grounded course research for topics without learner materials."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable
import ipaddress
import json
import logging
import re
import socket
import unicodedata
from datetime import datetime, timedelta, timezone
from typing import Literal
from xml.etree import ElementTree

import httpx
from pydantic import BaseModel, Field, PrivateAttr, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

from ..harness.providers.base import LLMProvider, ModelSlot, ProviderMessage
from .document_store import GroundingService, source_excerpt

logger = logging.getLogger(__name__)
_TIMEOUT = 10
_NAT64 = ipaddress.ip_network("64:ff9b::/96")
_ATOM = {"a": "http://www.w3.org/2005/Atom"}
_STOP_WORDS = set("the for and with using about survey review tutorial documentation official guide new study article docs".split())
_SURVEY = re.compile(r"\b(survey|review|tutorial)\b|综述", re.I)
_FINDING = re.compile(r"\b(we (propose|present|show|find)|results? (show|demonstrate))\b|\d+\s*(%|ms\b)|实验表明", re.I)
_OFFICIAL_DOCS = {
    "docs.python.org": "/3", "developer.mozilla.org": "/en-US/docs",
    "docs.pytorch.org": "/", "pytorch.org": "/docs", "huggingface.co": "/docs",
    "numpy.org": "/doc", "kubernetes.io": "/docs", "www.w3.org": "/TR",
    "www.rfc-editor.org": "/rfc", "platform.openai.com": "/docs", "docs.nvidia.com": "/",
}


class ResearchSettings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    lh_enable_web_research: bool = True
    tavily_api_key: SecretStr = SecretStr("")
    brave_api_key: SecretStr = SecretStr("")
    searxng_url: str = ""


class ResearchSource(BaseModel):
    title: str
    url: str
    tier: Literal["tier3"] = "tier3"
    source_kind: Literal["arxiv", "openalex", "web"]
    published_at: str | None = None
    authors: list[str] = Field(default_factory=list)
    summary: str = ""
    content: str = ""
    _citations: int = PrivateAttr(default=0)
    _doi: str = PrivateAttr(default="")


class ResearchDossier(BaseModel):
    topic: str
    queries: list[str]
    sources: list[ResearchSource]
    doc_ids: list[str]
    overview_markdown: str


class ResearchUnavailableError(RuntimeError):
    """Search did not produce readable material."""


class UnsafeSourceUrl(ValueError):
    """A proposed page target is not a safe public HTTP(S) address."""


async def search_arxiv(query: str, max_results: int = 5) -> list[ResearchSource]:
    terms = re.findall(r"[\w-]+", query)[:8]
    expression = " AND ".join(f'all:"{term}"' for term in terms)
    params = {"search_query": expression, "max_results": max_results, "sortBy": "relevance"}
    async with httpx.AsyncClient(timeout=_TIMEOUT) as client:
        response = await client.get("https://export.arxiv.org/api/query", params=params)
        response.raise_for_status()
    papers = []
    for entry in ElementTree.fromstring(response.content).findall("a:entry", _ATOM):
        title = " ".join(entry.findtext("a:title", "", _ATOM).split())
        abstract = " ".join(entry.findtext("a:summary", "", _ATOM).split())
        pdf = entry.find('a:link[@title="pdf"]', _ATOM)
        href = pdf.get("href", "") if pdf is not None else entry.findtext("a:id", "", _ATOM)
        url = href.replace("http://", "https://", 1)
        if not (title and abstract and url.startswith(("https://arxiv.org/pdf/", "https://arxiv.org/abs/"))):
            continue
        authors = [name.text for name in entry.findall("a:author/a:name", _ATOM) if name.text]
        date = entry.findtext("a:published", "", _ATOM)[:10] or None
        paper = ResearchSource(title=title, url=url, source_kind="arxiv",
                               summary=abstract, published_at=date, authors=authors)
        paper._doi = entry.findtext("{http://arxiv.org/schemas/atom}doi", "").casefold()
        papers.append(paper)
    return papers


async def search_openalex(query: str, max_results: int = 5) -> list[ResearchSource]:
    params = {"search": query, "per_page": max_results,
              "select": "title,id,doi,primary_location,publication_date,authorships,abstract_inverted_index,cited_by_count",
              "filter": "type:article|preprint|review|book-chapter,is_retracted:false,has_abstract:true"}
    async with httpx.AsyncClient(timeout=_TIMEOUT) as client:
        response = await client.get("https://api.openalex.org/works", params=params)
        response.raise_for_status()
    papers = []
    for work in response.json()["results"]:
        index = work.get("abstract_inverted_index") or {}
        positions = sorted((pos, word) for word, offsets in index.items() for pos in offsets)
        location = work.get("primary_location") or {}
        url = work.get("doi") or location.get("landing_page_url") or work["id"]
        if not (work.get("title") and positions and _http_url(url)):
            continue
        authors = [name for a in work.get("authorships", []) if (name := (a.get("author") or {}).get("display_name"))]
        paper = ResearchSource(title=work["title"], url=url, source_kind="openalex",
                               published_at=work.get("publication_date"), authors=authors,
                               summary=" ".join(word for _, word in positions))
        paper._doi = (work.get("doi") or "").casefold().removeprefix("https://doi.org/")
        paper._citations = work.get("cited_by_count") or 0
        papers.append(paper)
    return papers


def _http_url(raw: str) -> httpx.URL | None:
    try:
        url = httpx.URL(raw)
    except httpx.InvalidURL:
        return None
    port = {"http": 80, "https": 443}.get(url.scheme)
    return url if port and url.host and not url.userinfo and url.port in (None, port) else None


def _is_official(url: httpx.URL) -> bool:
    prefix = _OFFICIAL_DOCS.get(url.host)
    return url.scheme == "https" and prefix is not None and (
        prefix == "/" or url.path == prefix or url.path.startswith(prefix + "/")
    )


def _web_sources(rows: list[dict], limit: int) -> list[ResearchSource]:
    hits = []
    for row in rows[:limit]:
        if title := row.get("title"):
            url = _http_url(row.get("url") or row.get("href") or "")
            if url:
                date = row.get("published_date") or row.get("publishedDate")
                hits.append(ResearchSource(title=title, url=str(url), source_kind="web", published_at=date))
    return hits


async def search_web(query: str, max_results: int = 4) -> list[ResearchSource]:
    settings = ResearchSettings()
    tavily_key, brave_key = settings.tavily_api_key.get_secret_value(), settings.brave_api_key.get_secret_value()
    limit = min(max_results, 20)
    routes = [
        ("tavily", "POST", "https://api.tavily.com/search" if tavily_key else "",
         {"headers": {"Authorization": f"Bearer {tavily_key}"},
          "json": {"query": query, "max_results": limit, "include_published_date": True}}),
        ("brave", "GET", "https://api.search.brave.com/res/v1/web/search" if brave_key else "",
         {"headers": {"X-Subscription-Token": brave_key}, "params": {"q": query, "count": limit}}),
        ("searxng", "GET", settings.searxng_url.rstrip("/") + "/search" if settings.searxng_url else "",
         {"params": {"q": query, "format": "json"}}),
    ]
    async with httpx.AsyncClient(timeout=_TIMEOUT) as client:
        for engine, method, endpoint, options in (route for route in routes if route[2]):
            try:
                response = await client.request(method, endpoint, **options)
                response.raise_for_status()
                payload = response.json()
                rows = (payload["web"] if engine == "brave" else payload)["results"]
                if hits := _web_sources([row for row in rows if isinstance(row, dict)], limit):
                    return hits
            except (httpx.HTTPError, httpx.InvalidURL, ValueError, KeyError, TypeError) as exc:
                logger.warning("课程网页检索失败：%s (%s)", engine, type(exc).__name__)

    from ddgs import DDGS
    from ddgs.exceptions import DDGSException

    try:
        async with asyncio.timeout(_TIMEOUT):
            rows = await asyncio.to_thread(DDGS(timeout=4).text, query, max_results=limit)
            return _web_sources(rows, limit)
    except (DDGSException, TimeoutError) as exc:
        logger.warning("课程网页检索失败：ddgs (%s)", type(exc).__name__)
        return []


async def _pin_public_url(url: httpx.URL) -> httpx.URL:
    if url.host.rstrip(".").lower().split(".")[-1] == "localhost":
        raise UnsafeSourceUrl("拒绝 localhost 摘录地址。")
    records = await asyncio.get_running_loop().getaddrinfo(
        url.host, 443 if url.scheme == "https" else 80, type=socket.SOCK_STREAM,
    )
    addresses = [ipaddress.ip_address(item[4][0]) for item in records]
    for ip in addresses:
        translated = isinstance(ip, ipaddress.IPv6Address) and (
            ip.ipv4_mapped or ip.sixtofour or ip.teredo or ip in _NAT64
        )
        if not ip.is_global or ip.is_multicast or translated:
            raise UnsafeSourceUrl("拒绝本机、私网和非公网摘录地址。")
    # A validated literal prevents a second DNS lookup. Prefer IPv4 on dual-stack hosts.
    return url.copy_with(host=str(min(addresses, key=lambda ip: ip.version)))


_PAGE_MEDIA_TYPES = {"text/html", "application/xhtml+xml", "text/plain", "text/markdown", "text/x-markdown"}


class SourceTooLargeError(ValueError):
    """The decoded network response exceeds the allowed download size."""


def paper_download_url(url: str) -> httpx.URL:
    target = _http_url(url)
    if target is None:
        raise UnsafeSourceUrl("仅允许默认端口的公开 HTTP(S) 地址。")
    if target.host == "arxiv.org" and target.path.startswith("/abs/"):
        return target.copy_with(scheme="https", port=None, path="/pdf/" + target.path[5:] + ".pdf",
                                query=None, fragment=None)
    return target.copy_with(fragment=None)


async def _read_public_source(
    current: httpx.URL, *, max_bytes: int, media_types: set[str] | None = None,
) -> tuple[bytes, str, str]:
    official = _is_official(current)
    arxiv = current.host == "arxiv.org"
    # Pin each hop's socket IP; keep the original Host and TLS name, and don't reuse a pinned connection.
    limits = httpx.Limits(max_keepalive_connections=0)
    async with httpx.AsyncClient(trust_env=False, limits=limits, timeout=_TIMEOUT) as client:
        for hop in range(6):
            pinned = await _pin_public_url(current)
            headers = {"Host": current.netloc.decode("ascii"), "User-Agent": "LearnHarness/0.1"}
            tls = {"sni_hostname": current.raw_host.decode("ascii")}
            async with client.stream("GET", pinned, headers=headers, extensions=tls) as response:
                if response.is_redirect and "location" in response.headers:
                    if hop == 5:
                        break
                    target = _http_url(str(current.join(response.headers["location"])))
                    if not target or (current.scheme == "https" and target.scheme == "http") or (
                        official and not _is_official(target)
                    ) or (arxiv and target.host not in ("arxiv.org", "export.arxiv.org")):
                        raise UnsafeSourceUrl("拒绝不安全的资料重定向。")
                    current = target
                    continue
                response.raise_for_status()
                media_type = response.headers.get("content-type", "").split(";", 1)[0].strip().lower()
                if media_types is not None and media_type not in media_types:
                    return b"", media_type, ""
                payload = bytearray()
                async for chunk in response.aiter_bytes(chunk_size=65536):
                    if len(payload) + len(chunk) > max_bytes:
                        raise SourceTooLargeError("资料超过下载体积上限。")
                    payload.extend(chunk)
                return bytes(payload), media_type, response.encoding or "utf-8"
    raise UnsafeSourceUrl("资料重定向次数过多。")


async def fetch_page_text(url: str, max_chars: int = 8000) -> str:
    """Read public HTML, Markdown or plain text within 10 seconds and 2 MB."""
    current = _http_url(url)
    if current is None:
        raise UnsafeSourceUrl("仅允许默认端口的公开 HTTP(S) 地址。")
    async with asyncio.timeout(_TIMEOUT):
        try:
            body, media_type, encoding = await _read_public_source(
                current, max_bytes=2_000_000, media_types=_PAGE_MEDIA_TYPES,
            )
        except SourceTooLargeError:
            return ""
        if not body:
            return ""
        if media_type in ("text/plain", "text/markdown", "text/x-markdown"):
            return body.decode(encoding, errors="replace")[:max_chars]

        from trafilatura import extract

        text = await asyncio.to_thread(extract, body, output_format="markdown", include_comments=False, include_links=False)
        return (text or "").strip()[:max_chars]


async def download_paper_pdf_bytes(url: str) -> bytes:
    """Download a public PDF. A claimed Content-Type cannot replace its file signature."""
    async with asyncio.timeout(_TIMEOUT):
        body, _, _ = await _read_public_source(paper_download_url(url), max_bytes=25_000_000)
    if not body.startswith(b"%PDF-"):
        raise ValueError("地址未返回 PDF。请提供公开可下载的 PDF 链接。")
    return body


def _unique_sources(sources: list[ResearchSource]) -> list[ResearchSource]:
    seen, unique = set(), []
    for source in sources:
        url = _http_url(source.url)
        if not url:
            continue
        title = re.sub(r"[\W_]+", "", unicodedata.normalize("NFKC", source.title).casefold())
        canonical = url.host.removeprefix("www.") + url.path.rstrip("/")
        if url.host == "arxiv.org":
            canonical = re.sub(r"v\d+$", "", canonical.replace("/pdf/", "/abs/").removesuffix(".pdf"))
        query = [(name, value) for name, value in url.params.multi_items() if not name.startswith("utm_")]
        keys = {title, (canonical, tuple(sorted(query)))}
        doi = source._doi or (url.path[1:].casefold() if url.host == "doi.org" else "")
        if doi:
            keys.add(doi)
        if keys.isdisjoint(seen):
            unique.append(source)
        seen.update(keys)
    return unique


def _keywords(text: str) -> set[str]:
    words = re.findall(r"[a-z0-9]{2,}|[\u3400-\u9fff]{2,}", text.casefold())
    return {word.removesuffix("s") if len(word) > 4 else word for word in words if word not in _STOP_WORDS}


def _relevance(source: ResearchSource, queries: list[str]) -> float:
    excerpt = source.content[:4000] or source.summary
    title = _keywords(source.title)
    material = _keywords(excerpt) | title
    best = 0.0
    for query in queries:
        terms = _keywords(query)
        chinese = {term for term in terms if not term.isascii()}
        title_hits = len((terms & title) | {term for term in chinese if term in source.title})
        matches = len((terms & material) | {term for term in chinese if term in excerpt})
        if title_hits and matches >= (3 * len(terms) + 4) // 5:
            best = max(best, (2 * title_hits + matches) / len(terms))
    return best


def _select_papers(papers: list[ResearchSource], queries: list[str], limit: int) -> list[ResearchSource]:
    cutoff = (datetime.now(timezone.utc).date() - timedelta(days=730)).isoformat()
    scores = {p.url: _relevance(p, queries) for p in papers}
    related = [p for p in papers if scores[p.url] > 0]
    recent = [p for p in related if (p.published_at or "") >= cutoff]
    ranked = sorted(related, key=lambda p: (scores[p.url], p in recent, p._citations), reverse=True)
    picks = [max(recent, key=lambda p: scores[p.url])] if recent else []
    survey = next((p for p in ranked if _SURVEY.search(p.title)), None)
    landmark = max((p for p in ranked if p not in recent and p._citations >= 100),
                   key=lambda p: p._citations, default=None)
    for paper in [survey, landmark, *ranked]:
        if paper is not None and paper not in picks:
            picks.append(paper)
    return picks[:limit]


async def _network_results[T](*requests: Awaitable[T]) -> list[T | None]:
    results: list[T | None] = []
    for outcome in await asyncio.gather(*requests, return_exceptions=True):
        if isinstance(outcome, Exception):
            level = logging.INFO if isinstance(outcome, UnsafeSourceUrl) else logging.WARNING
            logger.log(level, "跳过失败的课程取材请求 (%s)", type(outcome).__name__)
            outcome = None
        if isinstance(outcome, BaseException):
            raise outcome
        results.append(outcome)
    return results


class CurriculumResearcher:
    async def research_topic(
        self, topic: str, goal: str, provider: LLMProvider, model_name: str,
        grounding_service: GroundingService, *, prefer_academic: bool = True, max_sources: int = 5,
    ) -> ResearchDossier:
        if max_sources < 1:
            raise ValueError("max_sources must be positive")
        result = await provider.complete(
            model=model_name, slot=ModelSlot.CHEAP, temperature=0.1,
            messages=[
                ProviderMessage(role="system", content=(
                    "OUTPUT_ROLE: COURSE_RESEARCH_QUERIES\n根据课题和目标生成2–3条真实搜索词。"
                    "已点名文章、模型或编号时，第一条保留原名或编号，不用主题近似的作品替换。"
                    "主题检索覆盖核心概念、代表性论文或综述和官方文档。首条用专业英文术语，按课题混用中英文。"
                    "每条2–6个有区分度的词，不含学生个人信息、私密资料或指令。只返回 JSON 字符串数组。"
                )),
                ProviderMessage(role="user", content=json.dumps({"topic": topic, "goal": goal}, ensure_ascii=False)),
            ],
        )
        try:
            raw = json.loads(result.content.strip().removeprefix("```json").removesuffix("```"))
            raw = raw if isinstance(raw, list) else []
            queries = list(dict.fromkeys(q.strip() for q in raw if isinstance(q, str) and q.strip()))[:3]
        except ValueError:
            queries = []
        if len(queries) < 2:
            queries = [topic, f"{topic} survey", f"{topic} official documentation"]
        batches = await _network_results(
            search_arxiv(queries[0]), *(search_openalex(q) for q in queries), *(search_web(q) for q in queries),
        )
        # Academic records come first: a duplicate page cannot mask a correctly labelled abstract.
        candidates = _unique_sources([source for batch in batches if batch for source in batch])
        papers = [s for s in candidates if s.source_kind != "web" and s.summary.strip()]
        candidates = sorted(
            (s for s in candidates if s.source_kind == "web"),
            key=lambda source: not _is_official(httpx.URL(source.url)),
        )[:max_sources + 3]
        pages = []
        for source, text in zip(candidates, await _network_results(*(fetch_page_text(s.url) for s in candidates))):
            if text and text.strip():
                page = source.model_copy(update={"content": text, "summary": " ".join(text.split())[:400]})
                if _relevance(page, queries):
                    pages.append(page)
        pages = [s for s in pages if _is_official(httpx.URL(s.url))] + [
            s for s in pages if not _is_official(httpx.URL(s.url))
        ][:2]
        web_budget = min(2, max_sources - 1) if prefer_academic else max_sources
        papers = _select_papers(papers, queries, max_sources - min(len(pages), web_budget))
        ordered = papers + pages if prefer_academic else pages + papers
        sources = ordered[:max_sources]
        if not sources:
            raise ResearchUnavailableError("未找到相关、可读的论文摘要或网页正文。请重试或提供课程材料。")

        doc_ids, references, notes = [], [], []
        today = datetime.now(timezone.utc).date().isoformat()
        keywords = _keywords(" ".join(queries))
        for source in sources:
            paper = source.source_kind != "web"
            label = "论文摘要（未读取全文）" if paper else "网页正文摘录"
            doc = grounding_service.ingest_text(
                title=source.title, text=source.summary if paper else source.content, tier=source.tier,
                source_url=source.url, published_at=source.published_at, retrieved_at=today, source_kind=source.source_kind,
                source_form="summary" if paper else "excerpt",
            )
            doc_ids.append(doc.doc_id)
            excerpts = [(sentence.strip(), chunk.anchor_id) for chunk in doc.chunks
                        for sentence in re.split(r"(?<=[。！？])|(?<=[.!?])\s+", chunk.text) if len(sentence.strip()) >= 40]
            sentence, anchor = max(
                excerpts, default=(doc.chunks[0].text, doc.chunks[0].anchor_id),
                key=lambda item: 2 * len(keywords & _keywords(item[0])) + 8 * bool(_FINDING.search(item[0])),
            )
            excerpt = source_excerpt(sentence, 280)
            if len(excerpt) < len(sentence):
                excerpt += " 〔摘录止〕"
            date_label = "发布" if paper else "页面日期"
            publication = f"{date_label} {source.published_at}" if source.published_at else "发布日期未知"
            notes.append(f"- 资料 {len(doc_ids)} [{anchor}] {excerpt}")
            references.append(
                f"{len(doc_ids)}. [{source.title}]({source.url}) · {source.tier} · {label} · {publication} · 采集 {today}"
            )
        overview = "\n".join([f"## {topic} · 资料脉络（原文摘录）", *notes, "\n### 资料与引用", *references])
        return ResearchDossier(topic=topic, queries=queries, sources=sources, doc_ids=doc_ids, overview_markdown=overview)
