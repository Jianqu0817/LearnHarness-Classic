"""Exercise the PDF router and teacher's figure event using a generated PDF."""

from __future__ import annotations

import json
import os
import re
import sqlite3
import struct
import zlib
from concurrent.futures import ThreadPoolExecutor
from io import BytesIO
from pathlib import Path
from threading import Event

import pytest
from fastapi.testclient import TestClient
from pypdf import PdfWriter
from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject

from src.api.app import create_app
from src.grounding import pdf_vision
from src.grounding.document_store import GroundingDocument
from src.grounding.pdf_vision import PdfVisionService
from src.harness.providers.base import LLMResult, StreamDelta
from src.harness.providers.registry import HarnessSettings
from src.harness.runtime import LearningHarnessRuntime
from src.harness.tools_pdf import blackboard_put_figure


def make_pdf(*, width: int = 144, height: int = 72, text: bool = True) -> bytes:
    writer = PdfWriter()
    page = writer.add_blank_page(width=width, height=height)
    contents = DecodedStreamObject()
    paint = b"1 0 0 rg 0 36 72 36 re f"  # A red top-left quadrant on the 144 x 72 fixture.
    if text:
        page[NameObject("/Resources")] = DictionaryObject({
            NameObject("/Font"): DictionaryObject({NameObject("/F1"): DictionaryObject({
                NameObject("/Type"): NameObject("/Font"),
                NameObject("/Subtype"): NameObject("/Type1"),
                NameObject("/BaseFont"): NameObject("/Helvetica"),
            })}),
        })
        paint += b" 0 0 0 rg BT /F1 11 Tf 5 12 Td (Source paragraph) Tj ET"
    contents.set_data(paint)
    page.replace_contents(contents)
    result = BytesIO()
    writer.write(result)
    return result.getvalue()


@pytest.fixture()
def runtime(tmp_path: Path) -> LearningHarnessRuntime:
    return LearningHarnessRuntime(
        settings=HarnessSettings(lh_data_dir=str(tmp_path), _env_file=None), force_fake=True,
    )


@pytest.fixture()
def pdf(runtime: LearningHarnessRuntime) -> tuple[PdfVisionService, TestClient, str]:
    service = PdfVisionService(runtime.grounding, runtime.data_dir)
    with TestClient(create_app(runtime=runtime)) as client:
        material = client.post("/api/grounding/upload", files={
            "file": ("Test paper.pdf", make_pdf(), "application/pdf"),
        }).raise_for_status().json()
        document = client.get(f"/api/grounding/{material['doc_id']}").raise_for_status().json()
        assert document["chunks"][0]["text"] == "Source paragraph"
        yield service, client, material["doc_id"]


def test_render_and_crop_reuse_the_png_cache(pdf) -> None:
    service, client, doc_id = pdf
    base_url = f"/api/grounding/{doc_id}/pdf"
    assert client.get(f"{base_url}/meta").json() == {
        "doc_id": doc_id, "title": "Test paper.pdf", "page_count": 1,
        "pages": [{"page": 1, "width": 144, "height": 72}],
    }
    full_page = client.get(f"{base_url}/pages/1")
    assert full_page.status_code == 200
    assert full_page.headers["content-type"] == "image/png"
    assert full_page.content[:8] == b"\x89PNG\r\n\x1a\n"
    assert struct.unpack_from(">II", full_page.content, 16) == (300, 150)
    selection = {"page": 1, "bbox": [0.125, 0.125, 0.376, 0.375]}
    crop = client.post(f"{base_url}/crop", json=selection).json()
    assert crop["bbox"] == selection["bbox"]
    assert (crop["width"], crop["height"]) == (101, 50)
    assert re.fullmatch(r"[a-f0-9]{64}", crop["snapshot_id"])
    snapshot = service.snapshots_dir / f"{crop['snapshot_id']}.png"
    image = client.get(crop["image_url"])
    assert image.status_code == 200
    assert image.headers["content-type"] == "image/png"
    assert struct.unpack_from(">II", image.content, 16) == (101, 50)
    idat_size = struct.unpack_from(">I", image.content, 33)[0]
    scanlines = zlib.decompress(image.content[41 : 41 + idat_size])
    assert len(scanlines) == 50 * (1 + 3 * 101)
    assert scanlines[1:4] == scanlines[305:308] == b"\xff\x00\x00"
    os.utime(snapshot, (1, 1))
    assert client.post(f"{base_url}/crop", json=selection).json() == crop
    assert snapshot.stat().st_mtime == 1
    assert len(list(service.snapshots_dir.glob("*.png"))) == 2


def test_reset_waits_for_pdf_snapshot_before_removing_document_and_image(runtime, monkeypatch):
    raster_ready = Event()
    publish = Event()
    encode_png = pdf_vision._encode_png

    def pause_before_publishing(bitmap):
        png = encode_png(bitmap)
        raster_ready.set()
        assert publish.wait(10), "test did not release the PDF render"
        return png

    monkeypatch.setattr(pdf_vision, "_encode_png", pause_before_publishing)
    reset = "/api/learners/default_learner/reset-data"
    payload = {"scope": "all", "confirm": True}
    with TestClient(create_app(runtime=runtime), base_url="http://127.0.0.1", client=("127.0.0.1", 50000)) as client:
        files = {"file": ("Test paper.pdf", make_pdf(), "application/pdf")}
        original = client.post("/api/grounding/upload", files=files).raise_for_status().json()
        doc = f"/api/grounding/{original['doc_id']}"
        with ThreadPoolExecutor(max_workers=1) as pool:
            crop = pool.submit(client.post, f"{doc}/pdf/crop", json={"page": 1, "bbox": [0.125, 0.125, 0.376, 0.375]})
            try:
                assert raster_ready.wait(10)
                assert client.post(reset, json=payload).status_code == 409
                assert client.get(doc).status_code == 200
            finally:
                publish.set()
            image_url = crop.result(timeout=10).raise_for_status().json()["image_url"]
        assert client.get(image_url).status_code == 200
        assert client.post(reset, json=payload).status_code == 200
        assert client.get(doc).status_code == 404
        assert client.get(image_url).status_code == 404
        replacement = client.post("/api/grounding/upload", files=files).raise_for_status().json()
        assert client.get(f"/api/grounding/{replacement['doc_id']}/pdf/pages/1").status_code == 200


def test_rejects_invalid_bounds_and_unsafe_paths(pdf) -> None:
    service, client, doc_id = pdf
    for bbox in ([0, 0, 0, 1], [-0.1, 0, 1, 1], [0, 0.7, 1, 0.3], [0, 0, 1, 2]):
        response = client.post(f"/api/grounding/{doc_id}/pdf/crop", json={"page": 1, "bbox": bbox})
        assert response.status_code == 422
        assert "bbox" in response.json()["detail"]
    assert client.get("/api/grounding/snapshots/..%5Ctest.png").status_code == 422
    assert client.get(f"/api/grounding/snapshots/{'f' * 64}.png").status_code == 404
    grounding_dir = service.grounding.grounding_dir
    protected = GroundingDocument(doc_id="protected", title="Protected", source_path=str(grounding_dir / ".env"))
    (grounding_dir / "protected.json").write_text(protected.model_dump_json(), encoding="utf-8")
    assert client.get("/api/grounding/protected/pdf/meta").status_code == 403
    assert not service.snapshots_dir.exists()


def test_blackboard_tool_emits_an_addressable_pdf_figure(pdf) -> None:
    service, client, doc_id = pdf
    bbox = (0.125, 0.125, 0.375, 0.375)
    patch = blackboard_put_figure(service, doc_id=doc_id, page=1, bbox=bbox, caption="Fig. 1", board_id="figure-1")
    assert patch.action == "upsert_block"
    assert patch.block is not None
    assert (patch.block["kind"], patch.block["element_id"]) == ("pdf_figure", "figure-1")
    data = patch.block["data"]
    assert (data["doc_id"], data["page"], data["bbox"], data["caption"]) == (doc_id, 1, list(bbox), "Fig. 1")
    assert client.get(data["image_url"]).status_code == 200


def test_upload_rejects_unreadable_or_empty_material_before_persisting(runtime) -> None:
    with TestClient(create_app(runtime=runtime)) as client:
        course_id = client.post("/api/courses/intake").raise_for_status().json()["course_id"]
        for fields in ({}, {"course_id": course_id}):
            for name, body in (
                ("blank.md", b"   \n"),
                ("empty-text-layer.pdf", make_pdf(text=False)),
                ("not-a-pdf.pdf", b"This is an ordinary text file."),
            ):
                response = client.post("/api/grounding/upload", data=fields, files={"file": (name, body)})
                assert response.status_code == 422
        draft = client.get(f"/api/courses/intake/{course_id}").raise_for_status().json()
        assert draft["source_doc_ids"] == []

    assert list((runtime.data_dir / "uploads").iterdir()) == []
    assert list(runtime.grounding.grounding_dir.iterdir()) == []
    with sqlite3.connect(runtime.data_dir / "learnharness.db") as conn:
        assert conn.execute("SELECT count(*) FROM source_documents").fetchone() == (0,)


@pytest.mark.parametrize(("reason", "content"), [("length", '{"ready": true,'), ("max_tokens", "")])
def test_truncated_interview_with_pdf_can_confirm_and_prepare_the_original_draft(
    runtime, monkeypatch, reason, content,
) -> None:
    provider = runtime.registry._fake
    complete = provider.complete
    calls = []
    original = "我想要了解这个文章的内容，因为我的论文里面需要用到相关的理论和方法"
    goal = "读懂这篇论文的理论和方法，并判断怎么用到自己的论文"

    async def model(**kwargs):
        system = kwargs["messages"][0].content
        if "OUTPUT_ROLE: COURSE_INTAKE" in system:
            calls.append("intake")
            return LLMResult(content=content, stop_reason=reason, prompt_tokens=120, completion_tokens=32)
        calls.append("designer")
        brief = json.loads(kwargs["messages"][-1].content)
        assert goal in brief["intake_brief"]
        assert "从必要背景" in brief["intake_brief"] and "2610.41359v1.pdf" in brief["intake_brief"]
        return await complete(**kwargs)

    async def unexpected_research(*args, **kwargs):
        pytest.fail("Recovering a draft must not opt the learner into web research")

    monkeypatch.setattr(provider, "complete", model)
    monkeypatch.setattr(runtime, "research_for_course", unexpected_research)
    with TestClient(create_app(runtime=runtime)) as client:
        course_id = client.post("/api/courses/intake").raise_for_status().json()["course_id"]
        route = f"/api/courses/intake/{course_id}"
        attachment = client.post(
            "/api/grounding/upload", data={"course_id": course_id},
            files={"file": ("2610.41359v1.pdf", make_pdf(), "application/pdf")},
        ).raise_for_status().json()
        result = client.post(route + "/messages", json={"message": original}).raise_for_status().json()["view"]
        assert result["recovery"]["reason"] == "length"
        assert result["recovery"]["goal"] == original and result["recovery"]["scenario"] == "paper"
        assert result["source_doc_ids"] == [attachment["doc_id"]]
        assert client.get(route).raise_for_status().json() == result
        assert client.post(route + "/prepare").status_code == 409
        assert calls == ["intake"]
        assert runtime.sqlite_store.get_session_usage_summary(course_id)["total_tokens"] == 152

        proposal = {
            "updated_at": result["updated_at"], "topic": "论文中的理论与方法", "goal": goal,
            "starting_point": "background", "scenario": "paper", "target_depth": "apply",
        }
        confirmed = client.post(route + "/confirm", json=proposal).raise_for_status().json()
        assert confirmed["phase"] == "ready" and not confirmed["decision"]["needs_web_research"]
        assert confirmed["recovery"] is None and calls == ["intake"]
        assert client.post(route + "/confirm", json=proposal).status_code == 409
        assert [message["content"] for message in confirmed["messages"]].count(original) == 1
        lesson = client.post(route + "/prepare").raise_for_status().json()
        assert lesson["session_id"] == course_id
        assert lesson["session"]["source_doc_ids"] == [attachment["doc_id"]]
        assert calls == ["intake", "designer"]


def test_local_pdf_citations_render_their_original_revision(runtime, tmp_path) -> None:
    path = tmp_path / "paper.pdf"
    path.write_bytes(make_pdf(width=144))
    original = runtime.grounding.ingest_file(path)
    path.write_bytes(make_pdf(width=216))
    revised = runtime.grounding.ingest_file(path)
    assert revised.doc_id != original.doc_id
    path.unlink()

    with TestClient(create_app(runtime=runtime)) as client:
        for document, width in ((original, 144), (revised, 216)):
            base_url = f"/api/grounding/{document.doc_id}/pdf"
            meta = client.get(f"{base_url}/meta").raise_for_status().json()
            assert meta["pages"][0]["width"] == width
            assert client.get(f"{base_url}/pages/1").raise_for_status().headers["content-type"] == "image/png"


def test_large_pdf_raster_stays_within_pixel_budget(runtime) -> None:
    with TestClient(create_app(runtime=runtime)) as client:
        material = client.post("/api/grounding/upload", files={
            "file": ("Large sheet.pdf", make_pdf(width=4000, height=4000), "application/pdf"),
        }).raise_for_status().json()
        base_url = f"/api/grounding/{material['doc_id']}/pdf"
        page = client.get(f"{base_url}/pages/1").raise_for_status()
        width, height = struct.unpack_from(">II", page.content, 16)
        assert 0 < width == height <= 4096
        assert width * height <= 8_000_000
        crop = client.post(f"{base_url}/crop", json={"page": 1, "bbox": [0.25, 0.25, 0.75, 0.75]})
        data = crop.raise_for_status().json()
        assert 0 < data["width"] == data["height"] < width
        assert client.get(data["image_url"]).headers["content-type"] == "image/png"

    with pytest.raises(ValueError, match="DPI"):
        PdfVisionService(runtime.grounding, runtime.data_dir).render_page(material["doc_id"], 1, dpi=1000)


async def test_teacher_crops_through_own_tool_only(runtime, monkeypatch) -> None:
    source = runtime.data_dir / "paper.pdf"
    source.write_bytes(make_pdf())
    document = runtime.grounding.ingest_file(source)
    session, _ = await runtime.create_session(topic="Read the source", source_doc_ids=[document.doc_id])
    provider, _ = runtime.registry.get_provider()
    feedback = []

    async def stream(*, messages, tools, **_):
        if messages[-1].role == "tool":
            feedback.extend(json.loads(message.content) for message in messages if message.role == "tool")
            yield StreamDelta(text_delta="Here is the source figure.")
            return
        general_tool = next(tool for tool in tools if tool.name == "patch_whiteboard")
        assert "pdf_figure" not in general_tool.parameters["$defs"]["BoardBlock"]["properties"]["kind"]["enum"]
        calls = [
            ("patch_whiteboard", {"action": "upsert_block", "block": {
                "element_id": "unverified", "kind": "pdf_figure", "data": {},
            }}),
            ("blackboard_put_figure", {
                "doc_id": document.doc_id, "page": 1, "bbox": [0, 0, 0.5, 0.5], "caption": "Source figure",
            }),
        ]
        for index, (name, args) in enumerate(calls):
            yield StreamDelta(tool_call_index=index, tool_name=name, tool_args_delta=json.dumps(args))

    monkeypatch.setattr(provider, "provider_name", "fixture")
    monkeypatch.setattr(provider, "stream", stream)
    await runtime.submit_turn(session.session_id, "Show the figure from the source.")
    await runtime.wait_for_turn(session.session_id)

    assert "blackboard_put_figure" in feedback[0]["error"]
    blocks = [event.payload.get("block") for event in runtime.jsonl_store.read_events(session.session_id)
              if event.type == "whiteboard_patch"]
    figure, = [block for block in blocks if block and block["kind"] == "pdf_figure"]
    assert figure["element_id"] == feedback[1]["element_id"]
    with TestClient(create_app(runtime=runtime)) as client:
        assert client.get(figure["data"]["image_url"]).raise_for_status().headers["content-type"] == "image/png"
