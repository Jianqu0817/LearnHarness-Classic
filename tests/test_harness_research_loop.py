"""Offline classroom research and approval checks with synthetic materials."""

import json
from functools import partial
from io import BytesIO
from pathlib import Path

import httpx
import jsonschema
import pytest
from fastapi.testclient import TestClient
from pypdf import PageObject, PdfWriter
from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject

from src.api.app import create_app
from src.grounding import research
from src.grounding.document_store import EmptyMaterialError
from src.harness.models.ui_events import UIEvent
from src.harness.providers.base import LLMProvider, StreamDelta
from src.harness.providers.registry import HarnessSettings
from src.harness.runtime import LearningHarnessRuntime
from src.harness.tools_research import (
    CourseDocumentArgs, ingest_paper_pdf, read_course_document, resolve_source_highlight,
)

PUBLIC = "https://93.184.216.34"


def paper_bytes(*, blank=False):
    writer = PdfWriter()
    page = writer.add_blank_page(width=144, height=80)
    writer.add_blank_page(width=144, height=80)
    if not blank:
        page[NameObject("/Resources")] = DictionaryObject({
            NameObject("/Font"): DictionaryObject({NameObject("/F1"): DictionaryObject({
                NameObject("/Type"): NameObject("/Font"), NameObject("/Subtype"): NameObject("/Type1"),
                NameObject("/BaseFont"): NameObject("/Helvetica"),
            })}),
        })
        stream = DecodedStreamObject()
        stream.set_data(b"BT /F1 11 Tf 5 12 Td (Source paragraph) Tj ET")
        page.replace_contents(stream)
    output = BytesIO()
    writer.write(output)
    return output.getvalue()


@pytest.fixture
def runtime(tmp_path):
    return LearningHarnessRuntime(
        settings=HarnessSettings(lh_data_dir=str(tmp_path), _env_file=None), force_fake=True,
    )


class ResearchTeacher(LLMProvider):
    calls = 0
    doc_id = ""

    async def stream(self, *, messages, tools=None, **kwargs):
        self.calls += 1
        step = self.calls
        latest = json.loads(messages[-1].content) if messages[-1].role == "tool" else {}
        names = {tool.name for tool in tools or []}
        if step == 1:
            assert "blackboard_put_figure" not in names
            name, args = "fetch_url", {"url": PUBLIC + "/index"}
        elif step == 2:
            assert latest["quote"] == "Course index"
            name, args = "download_paper_pdf", {"url": PUBLIC + "/paper.pdf", "title": "Example paper"}
        elif step == 3:
            assert "blackboard_put_figure" in names
            assert latest["tier"] == "tier3" and latest["source_url"] == PUBLIC + "/paper.pdf"
            self.doc_id = latest["doc_id"]
            name, args = "read_course_document", {"doc_id": self.doc_id}
        elif step == 4:
            assert latest["total_pages"] == 2 and latest["chunks"][0]["text"] == "Source paragraph"
            name, args = "read_course_document", {"doc_id": self.doc_id}
        elif step == 5:
            assert "重复" in latest["error"]
            name, args = "patch_whiteboard", {"action": "upsert_block", "block": {
                "kind": "markdown_doc", "element_id": "paper-notes", "title": "论文笔记",
                "data": {"markdown": "## 原文与解读\n\n可核查的课堂笔记。"},
            }}
        else:
            assert step == 6 and tools is None and latest["ok"]
            yield StreamDelta(text_delta="我们从第一段的假设讲起。")
            return
        yield StreamDelta(
            tool_call_index=0, tool_call_id=f"call_{step}", tool_name=name,
            tool_args_delta=json.dumps(args, ensure_ascii=False),
        )


async def test_teacher_fetches_reads_and_writes_in_one_bounded_turn(runtime, monkeypatch):
    monkeypatch.setenv("LH_ENABLE_WEB_RESEARCH", "true")
    def respond(request):
        return (httpx.Response(200, text="Course index") if request.url.path == "/index"
                else httpx.Response(200, content=paper_bytes()))
    monkeypatch.setattr(research.httpx, "AsyncClient",
                        partial(httpx.AsyncClient, transport=httpx.MockTransport(respond)))
    session, _ = await runtime.create_session(topic="论文精读")
    provider = ResearchTeacher()
    monkeypatch.setattr(runtime.registry, "get_fast_provider", lambda: (provider, "offline-script"))
    await runtime.submit_turn(session.session_id, "请抓取论文并梳理原文。")
    await runtime.wait_for_turn(session.session_id)
    public = [event async for event in runtime.subscribe_stream(session.session_id)]
    schema = json.loads((Path(__file__).resolve().parents[1] / "schemas/ui_events.schema.json").read_text("utf-8"))
    assert {key: value for key, value in schema.items() if key != "$schema"} == UIEvent.model_json_schema()
    validator = jsonschema.Draft202012Validator(schema)
    for event in public:
        validator.validate(event.model_dump(mode="json"))
    progress = [event.payload for event in public if event.type == "tool_progress"]
    assert [step["status"] for step in progress] == ["running", "done"] * 3 + ["running", "error", "running", "done"]
    assert public[-1].type == "run_finished" and provider.calls == 6
    updated, _ = runtime.get_session(session.session_id)
    assert len(updated.source_doc_ids) == 2 and provider.doc_id in updated.source_doc_ids
    assert any(event.payload.get("block", {}).get("kind") == "markdown_doc"
               for event in public if event.type == "whiteboard_patch")


async def test_public_pdf_checks_redirects_magic_and_ingest_before_commit(runtime, monkeypatch):
    url = research.paper_download_url("https://arxiv.org/abs/2401.00001v3")
    assert str(url) == "https://arxiv.org/pdf/2401.00001v3.pdf"
    with pytest.raises(research.UnsafeSourceUrl):
        await research.download_paper_pdf_bytes("http://127.0.0.1/private.pdf")

    def respond(request):
        if request.url.path == "/redirect":
            return httpx.Response(302, headers={"Location": "https://127.0.0.1/private.pdf"})
        assert request.url.path == "/html"
        return httpx.Response(200, text="<html>not a PDF</html>", headers={"Content-Type": "application/pdf"})
    monkeypatch.setattr(research.httpx, "AsyncClient",
                        partial(httpx.AsyncClient, transport=httpx.MockTransport(respond)))
    with pytest.raises(research.UnsafeSourceUrl):
        await research.download_paper_pdf_bytes(PUBLIC + "/redirect")
    with pytest.raises(ValueError, match="未返回 PDF"):
        await research.download_paper_pdf_bytes(PUBLIC + "/html")
    uploads = runtime.data_dir / "uploads"
    with pytest.raises(EmptyMaterialError):
        ingest_paper_pdf(runtime.grounding, uploads, url=str(url), title=None, data=paper_bytes(blank=True))
    assert not list(uploads.iterdir()) and not list(runtime.grounding.grounding_dir.glob("*.json"))


def test_course_document_cannot_read_unbound_sources_or_return_full_text(runtime):
    doc = runtime.grounding.ingest_text(title="长文", text="anchor " * 1300)
    args = CourseDocumentArgs(doc_id=doc.doc_id, query="anchor")
    with pytest.raises(ValueError, match="已绑定"):
        read_course_document(runtime.grounding, [], args)
    result = read_course_document(runtime.grounding, [doc.doc_id], args)
    assert result["returned_pages"] == [1]
    assert result["chunks"][0]["anchor_id"] == doc.chunks[0].anchor_id
    excerpt = result["chunks"][0]
    assert len(excerpt["text"]) <= 3000 and excerpt["text"].endswith("anchor")
    assert excerpt["truncated"] and result["continuation"]["offset"] == len(excerpt["text"])
    more = read_course_document(
        runtime.grounding, [doc.doc_id], CourseDocumentArgs(doc_id=doc.doc_id, **result["continuation"]),
    )
    combined = excerpt["text"] + more["chunks"][0]["text"]
    assert doc.chunks[0].text.startswith(combined)


def test_highlight_rejects_guessed_or_clipped_quote_in_named_source(runtime):
    grounding = runtime.grounding
    original = "L’objectif est d’en soutenir les contours théoriques."
    source = grounding.ingest_text(title="P213 · Cliniques de la transmission", text=original)
    other = grounding.ingest_text(title="Related work", text="L’objectif est d’en soutenir les conséquences.")
    ids = [other.doc_id, source.doc_id]
    anchor = source.chunks[0].anchor_id
    for invalid in ("les conséquences", "les co"):
        with pytest.raises(ValueError, match="核实"):
            resolve_source_highlight(grounding, ids, {"doc_id": source.doc_id, "anchor_id": anchor, "quote": invalid})
    doc, chunk, quote = resolve_source_highlight(grounding, ids, {"anchor_id": anchor, "quote": "les contours théoriques"})
    assert (doc, chunk, quote) == (source, source.chunks[0], "les contours théoriques")


def test_pdf_ingest_recovers_a_lone_surrogate_without_losing_pdf_pages(runtime, tmp_path, monkeypatch):
    paper = tmp_path / "broken-font.pdf"
    paper.write_bytes(paper_bytes())
    monkeypatch.setattr(PageObject, "extract_text", lambda self: "\udce0")
    doc = runtime.grounding.ingest_file(paper, require_text=True)
    assert doc.source_path and Path(doc.source_path).suffix == ".pdf"
    result = read_course_document(
        runtime.grounding, [doc.doc_id], CourseDocumentArgs(doc_id=doc.doc_id, page_start=1, max_pages=1),
    )
    assert result["total_pages"] == 2 and result["chunks"][0]["text"] == "Source paragraph"


def test_workspace_approval_limits_find_and_reads_only_allowed_file(runtime, tmp_path):
    workspace = tmp_path / "sample"
    workspace.mkdir()
    (workspace / ".env").write_text("FAKE_SECRET=synthetic")
    (workspace / "example.py").write_text("line 1\nline 2\nline 3", encoding="utf-8")
    with TestClient(create_app(runtime=runtime), base_url="http://127.0.0.1",
                    client=("127.0.0.1", 50000)) as client:
        session = client.post("/api/sessions", json={"topic": "工作区", "scenario": "skill"}).raise_for_status().json()
        base = f"/api/sessions/{session['session']['session_id']}/sandbox"
        client.put(base + "/workspace", json={"workspace_dir": str(workspace)}).raise_for_status()
        assert client.post(base + "/request-command", json={"command": "read", "rel_path": ".env"}).status_code == 403
        outputs = []
        for args in ({"command": "find", "pattern": "*"}, {"command": "read", "rel_path": "example.py", "start_line": 2, "limit": 1}):
            request = client.post(base + "/request-command", json=args).raise_for_status().json()
            approval = {"approval_token": request["approval_token"]}
            outputs.append(client.post(base + "/approve-command", json=approval).raise_for_status().json()["stdout"])
            assert client.post(base + "/approve-command", json=approval).status_code == 403
        assert outputs[0].splitlines() == ["example.py"]
        assert "line 2" in outputs[1] and "line 1" not in outputs[1] and "line 3" not in outputs[1]
