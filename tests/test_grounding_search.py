"""Regression tests for natural-language material search and source references."""

import json
from pathlib import Path

import pytest

from src.grounding.document_store import GroundingService, source_excerpt
from src.harness.storage.sqlite_store import SQLiteStore


@pytest.fixture
def grounding(tmp_path: Path) -> GroundingService:
    return GroundingService(tmp_path, SQLiteStore(tmp_path / "grounding.sqlite"))


def test_questions_retrieve_the_answer_paragraph_from_course_materials(grounding: GroundingService) -> None:
    materials = Path(__file__).resolve().parents[1] / "knowledge-base"
    cases = [
        (
            "03_pedagogical_patterns/PP_012_interleaving_variability.md",
            "刚学一种新题型，正确率很低的时候，还适合做混排练习吗？",
            "先回到块状补基础",
        ),
        (
            "04_tutor_micro_skills/MS_005_diagnosis_first_fading.md",
            "学生连续几次不靠提示也能完成任务，老师才可以逐步撤除支架？",
            "连续2次无需该支架成功",
        ),
        (
            "01_goal_and_decomposition/GD_028_reverse_design.md",
            "做逆向设计时，应该先定评估证据还是先安排学习活动？",
            "阶段2 先想评估证据",
        ),
    ]
    docs = [grounding.ingest_file(materials / filename) for filename, _, _ in cases]
    doc_ids = [doc.doc_id for doc in docs]
    for doc, (_, question, answer) in zip(docs, cases, strict=True):
        expected = next(chunk for chunk in doc.chunks if answer in chunk.text)
        assert grounding.search_chunks(doc_ids, question, limit=1) == [expected]
        excerpt = grounding.format_excerpts_for_prompt(doc_ids, question, limit=1)
        assert f"[{expected.anchor_id}] {source_excerpt(expected.text)}" in excerpt
        assert answer in excerpt


def test_reimporting_an_edited_file_keeps_old_document_and_anchors(grounding: GroundingService, tmp_path: Path) -> None:
    source = tmp_path / "notes.txt"
    source.write_text("First version of the notes.", encoding="utf-8")
    first = grounding.ingest_file(source)
    assert grounding.ingest_file(source) == first

    source.write_text("Revised version of the notes.", encoding="utf-8")
    second = grounding.ingest_file(source)
    assert second.doc_id != first.doc_id
    assert second.chunks[0].anchor_id != first.chunks[0].anchor_id
    assert grounding.get_document(first.doc_id) == first
    assert grounding.search_chunks([first.doc_id], "First version") == first.chunks
    assert grounding.search_chunks([second.doc_id], "Revised version") == second.chunks


def test_chinese_matches_keep_tier_priority_and_cite_original_source(grounding: GroundingService) -> None:
    unrelated = grounding.ingest_text(title="使用说明", text="应该如何操作？")
    primary = grounding.ingest_text(title="观测记录", text="扉页\n\n⾼⼭样本共五组。")
    legacy_url = "https://www.zhihu.com/question/123/answer/456"
    legacy = {
        "doc_id": "doc_legacy", "title": "讨论摘录", "tier": "tier2", "source_kind": "zhihu",
        "source_form": "excerpt", "author": "小林", "source_url": legacy_url,
        "chunks": [{"doc_id": "doc_legacy", "anchor_id": "doc_legacy#p1:c1", "page": 1,
                    "chunk_index": 1, "text": "高山气温观测记录。"}],
    }
    payload = json.dumps(legacy, ensure_ascii=False)
    (grounding.grounding_dir / "doc_legacy.json").write_text(payload, encoding="utf-8")
    old_document = grounding.get_document("doc_legacy")
    assert old_document is not None and old_document.source_kind == "web" and old_document.tier == "tier3"
    grounding.sqlite_store.save_source_document(
        doc_id="doc_legacy", title=legacy["title"], source_path=None, tier="tier2", chunk_count=1, data_json=payload,
    )
    assert grounding.get_document("doc_legacy") == old_document
    web = grounding.ingest_text(title="参考资料", text="高山气温观测记录包括海拔。", tier="tier3")
    ids = [web.doc_id, old_document.doc_id, unrelated.doc_id, primary.doc_id]
    question = "高山气温应该如何观测？"
    expected = [primary.chunks[1], web.chunks[0], old_document.chunks[0]]
    assert grounding.search_chunks(ids, question) == expected
    assert grounding.search_chunks(ids, question, limit=1) == expected[:1]
    assert grounding.search_chunks(ids, "如何？", limit=1) == [unrelated.chunks[0]]
    excerpt = grounding.format_excerpts_for_prompt(ids, question).splitlines()
    assert f"[{expected[0].anchor_id}] ⾼⼭样本共五组。" in excerpt[0]
    assert excerpt[2] == (
        f"（tier3 · 网页正文摘录 · 小林 · 发布日期未知 · {legacy_url}） "
        f"[{expected[2].anchor_id}] {expected[2].text}"
    )


def test_mixed_identifiers_ties_and_fallback(grounding: GroundingService) -> None:
    first = grounding.ingest_text(title="旧版手册", text="序言\n\n导入 CSV 后按组统计。\n\n导入 JSON 后按组统计。")
    second = grounding.ingest_text(title="新版手册", text="导入 JSON 后按组统计。")
    lower = grounding.ingest_text(title="补充", text="入门", tier="tier2")
    ids = [lower.doc_id, first.doc_id, second.doc_id]
    for question in ["导入JSON后怎样按组统计？", "json"]:
        assert grounding.search_chunks(ids, question, limit=2) == [first.chunks[2], second.chunks[0]]
    assert grounding.search_chunks(ids, "板块构造学说有什么依据？", limit=2) == first.chunks[:2]
    assert grounding.search_chunks(ids, "", limit=2) == first.chunks[:2]


def test_compare_named_papers_without_substituting_another_papers_citation(grounding: GroundingService):
    related = grounding.ingest_text(title="P110 · Keep the Reasoning, Read the Image",
                                    text="Read Before You Use uses a visual cache. FlashBack uses a visual cache.")
    first = grounding.ingest_text(title="P118 · Read Before You Use: Improving visual memory",
                                  text="We retrieve visual evidence on demand.")
    second = grounding.ingest_text(title="P159 · FlashBack", text="The router decides whether to access history.")
    ids = [related.doc_id, first.doc_id, second.doc_id]
    result = grounding.format_excerpts_for_prompt(
        ids, "这两篇各用一个什么机制？", reference_query="Read Before You Use 与 FlashBack 对读",
        include_catalog=True, limit=2,
    )
    assert f"P118 · Read Before You Use: Improving visual memory | doc_id={first.doc_id}" in result
    assert f"[{first.chunks[0].anchor_id}]" in result and f"[{second.chunks[0].anchor_id}]" in result
    assert f"[{related.chunks[0].anchor_id}]" not in result  # Catalog only, not a substitute excerpt.
    assert grounding.search_chunks(ids, "P118 visual cache", limit=1) == first.chunks


@pytest.mark.parametrize("filename, name", [
    ("LLaVA-Mini_ICLR2025.pdf", "LLaVA-Mini"),
    ("FlashBack_arxiv2610.01192.pdf", "FlashBack"),
    ("InfiniPot-V_NeurIPS2025.pdf", "InfiniPot-V"),
])
def test_paper_name_matches_uploaded_filename(grounding, filename, name):
    related = grounding.ingest_text(title="Related paper", text=f"{name} uses a visual cache.")
    source = grounding.ingest_text(title=filename, text="The experiments fixed the memory budget.")
    assert grounding.search_chunks([related.doc_id, source.doc_id], f"请以{name}原文为准", limit=1) == source.chunks


def test_excerpt_marks_which_words_follow_the_supplied_phrase(grounding):
    phrase = "L’objectif de cet article est d’en soutenir les"
    paper = grounding.ingest_text(title="Lecture", text="x" * (447 - len(phrase)) + " " + phrase + " contours théoriques.")
    excerpt = grounding.format_excerpts_for_prompt([paper.doc_id], f"请逐字核对 {phrase} 后面两个词")
    assert "1=contours、2=théoriques" in excerpt
    assert "les co 〔" not in excerpt
