"""Tests for FastAPI AG-UI endpoints, Tier 1 grounding, sensitive path guard, and mock stream."""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from src.api.app import create_app
from src.harness.providers.registry import HarnessSettings


def test_api_end_to_end_grounding_memory_and_mock_stream(tmp_path: Path) -> None:
    settings = HarnessSettings(lh_data_dir=str(tmp_path), fake_provider=True)
    app = create_app(settings=settings, force_fake=True)
    # Keep a single event loop alive between the accepted turn and its SSE subscriber.
    with TestClient(app, base_url="http://127.0.0.1", client=("127.0.0.1", 50000)) as client:
        _exercise_classroom(client, tmp_path)


def _exercise_classroom(client: TestClient, tmp_path: Path) -> None:

    # 1. Health check
    resp = client.get("/api/health")
    assert resp.status_code == 200
    assert resp.json()["kb_cards_indexed"] == 250

    # 2. SensitivePathGuard blocks .env
    env_file = tmp_path / ".env"
    env_file.write_text("LLM_API_KEY=secret", encoding="utf-8")
    blocked = client.post("/api/grounding/ingest", json={"title": "bad", "file_path": str(env_file)})
    assert blocked.status_code == 403

    # 3. Ingest Tier 1 paper text
    ingest = client.post(
        "/api/grounding/ingest",
        json={
            "title": "Attention Is All You Need",
            "text": "Scaled Dot-Product Attention computes dot products of queries with keys.\n\nWe scale by 1/sqrt(d_k) to prevent large dot products pushing softmax into small-gradient regions.",
        },
    )
    assert ingest.status_code == 200
    doc_id = ingest.json()["doc_id"]

    # 4. Create session & run turn + SSE stream
    created = client.post(
        "/api/sessions",
        json={
            "topic": "Attention Is All You Need",
            "learner_id": "api_user",
            "scenario": "paper",
            "source_doc_ids": [doc_id],
        },
    )
    assert created.status_code == 200
    sid = created.json()["session"]["session_id"]

    turn_resp = client.post(f"/api/sessions/{sid}/turns", json={"message": "为什么原论文要除以 sqrt(d_k)？"})
    assert turn_resp.status_code == 202

    with client.stream("GET", f"/api/sessions/{sid}/stream?after_seq=0") as sse:
        body = "".join(sse.iter_text())
    assert "event: run_started" in body
    assert "event: source_highlight" in body
    assert "event: run_finished" in body
    assert '"aborted":true' not in body

    # 5. Side chat & assessment wait=true
    sc = client.post(f"/api/sessions/{sid}/side-chats", json={"question": "d_k 是什么？"})
    assert sc.status_code == 200

    assess = client.post(f"/api/sessions/{sid}/assess?wait=true")
    assert assess.status_code == 200
    assert assess.json()["assessment_job"]["status"] == "completed"
    assert assess.json()["memory_job"]["status"] == "completed"
    reports = client.get(f"/api/sessions/{sid}/reports").json()
    assert reports["assessment_current"] and reports["memory_current"]
    repeated = client.post(f"/api/sessions/{sid}/assess").json()
    for name in ("assessment_job", "memory_job"):
        assert repeated[name]["job_id"] == reports[name]["job_id"] == assess.json()[name]["job_id"]

    # 6. Transparent memory CRUD API
    mem = client.get("/api/learners/api_user/memory").json()
    assert len(mem["user_insights"]) >= 1
    ins_id = mem["user_insights"][0]["insight_id"]

    patched = client.patch(
        f"/api/learners/api_user/memory/insights/{ins_id}",
        json={"summary": "User-refined insight", "pinned": True},
    )
    assert patched.status_code == 200
    assert patched.json()["insight"]["user_edited"] is True

    deleted = client.delete(f"/api/learners/api_user/memory/insights/{ins_id}")
    assert deleted.status_code == 200

    # 7. Mock stream yields all 5 EducationSys event types
    with client.stream("GET", "/api/mock/stream?delay_ms=0") as mock_sse:
        assert mock_sse.headers["cache-control"] == "no-cache"
        assert mock_sse.headers["x-accel-buffering"] == "no"
        mock_body = "".join(mock_sse.iter_text())
    for ev_name in ("stage_change", "source_highlight", "whiteboard_patch", "interaction_card", "evidence_logged"):
        assert f"event: {ev_name}" in mock_body


def test_text_material_revisions_keep_their_original_anchors(tmp_path: Path) -> None:
    settings = HarnessSettings(lh_data_dir=str(tmp_path), _env_file=None)
    shared_intro = (
        "Newton's laws describe how objects remain at rest, continue in uniform motion, "
        "or change their velocity under a net force. These notes use examples involving "
        "carts moving on a flat track, where changes in motion can be measured directly."
    )
    first_text = shared_intro + "\n\nExample: two newtons on one kilogram."
    revised_text = shared_intro + "\n\nExample: four newtons on two kilograms."

    app = create_app(settings=settings, force_fake=True)
    original = {"title": "Physics notes", "text": first_text}
    revised = {"title": original["title"], "text": revised_text}
    legacy_id = "doc_e79a5e8b82"  # The old title + first 200 characters ID for this material.
    app.state.runtime.grounding.ingest_text(doc_id=legacy_id, **original)

    with TestClient(app, base_url="http://127.0.0.1", client=("127.0.0.1", 50000)) as client:
        original_url = "/api/grounding/" + legacy_id
        original_chunks = client.get(original_url).raise_for_status().json()["chunks"]
        reimport = client.post("/api/grounding/ingest", json=original).raise_for_status().json()
        assert reimport["doc_id"] == legacy_id

        second = client.post("/api/grounding/ingest", json=revised).raise_for_status().json()
        assert client.get(original_url).raise_for_status().json()["chunks"] == original_chunks
        assert second["doc_id"] != legacy_id
        revised_chunks = client.get("/api/grounding/" + second["doc_id"]).raise_for_status().json()["chunks"]
        assert revised_chunks[-1]["text"] == "Example: four newtons on two kilograms."
        repeated_revision = client.post("/api/grounding/ingest", json=revised).raise_for_status().json()
        assert repeated_revision["doc_id"] == second["doc_id"]
