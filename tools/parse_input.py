# -*- coding: utf-8 -*-
"""Stage 0: 统一格式预处理与完整性校验
books/ 13本 (PDF/EPUB/MOBI) + edu-papers/pdf/ 14篇 -> preprocessed/
产出: preprocessed/books/<book_id>/chapters/*.txt + meta.json
      preprocessed/book_toc.json
      preprocessed/papers/<paper_id>.txt + papers_meta.json
      preprocessed/parse_report.md
"""
import hashlib
import json
import re
import sys
import unicodedata
from pathlib import Path

import pymupdf

sys.stdout.reconfigure(encoding="utf-8")

ROOT = Path(__file__).resolve().parents[1]
BOOKS_DIR = ROOT / "books"
PAPERS_DIR = ROOT / "edu-papers" / "pdf"
OUT = ROOT / "preprocessed"
(OUT / "books").mkdir(parents=True, exist_ok=True)
(OUT / "papers").mkdir(exist_ok=True)

# (book_id, 标题, 文件名前缀)
BOOKS = [
    ("book-HLH", "How Learning Happens (Kirschner & Hendrick)", "How Learning Happens Seminal Works"),
    ("book-HTH", "How Teaching Happens (Kirschner, Hendrick & Heal)", "How Teaching Happens Seminal Works"),
    ("book-ten-steps", "Ten Steps to Complex Learning (van Merrienboer & Kirschner)", "Ten steps to complex learning"),
    ("book-dick-carey-cn", "系统化教学设计 第6版 (Dick & Carey 中文版)", "系统化教学设计 第6版"),
    ("book-dick-carey-en", "The Systematic Design of Instruction (Dick & Carey EN, 仅核对差异)", "The systematic design of instruction"),
    ("book-ubd", "追求理解的教学设计 第二版 (Wiggins & McTighe)", "追求理解的教学设计"),
    ("book-hlw-cn", "聪明教学7原理：基于学习科学的教学策略 (Ambrose)", "聪明教学7原理"),
    ("book-pi-liansheng", "教学设计 (皮连生主编)", "教学设计 (皮连生主编"),
    ("book-hekekang", "教学系统设计 (何克抗等)", "教学系统设计 (何克抗"),
    ("book-solo", "学习质量评价：SOLO分类理论 (Biggs & Collis)", "学习质量评价：SOLO分类理论"),
    ("book-tlac", "像冠军一样教学：62个教学诀窍 (Doug Lemov)", "像冠军一样教学"),
    ("book-greenhalgh", "How to Read a Paper (Greenhalgh & Dijkstra)", "How to Read a Paper"),
    ("book-how-we-learn", "如何学习 (Benedict Carey)", "如何学习 (本尼迪克特"),
]

# (paper_id, 标题, 文件名)
PAPERS = [
    ("paper-merrill-2002", "Merrill 2002 First Principles of Instruction", "Merrill_2002_First-Principles-of-Instruction.pdf"),
    ("paper-collins-1987", "Collins 1987 Cognitive Apprenticeship", "Collins_1987_Cognitive-Apprenticeship.pdf"),
    ("paper-rosenshine-2012", "Rosenshine 2012 Principles of Instruction", "Rosenshine_2012_Principles-of-Instruction.pdf"),
    ("paper-sweller-2019", "Sweller 2019 Cognitive Architecture ID 20 Years", "Sweller_2019_Cognitive-Architecture-ID-20Years.pdf"),
    ("paper-icap-2014", "Chi & Wylie 2014 ICAP Framework", "Chi-Wylie_2014_ICAP-Framework.pdf"),
    ("paper-autotutor-2014", "Nye Graesser Hu 2014 AutoTutor and Family", "Nye-Graesser-Hu_2014_AutoTutor-and-Family_IJAIED-OA.pdf"),
    ("paper-tutor-copilot-2024", "Wang 2024 Tutor CoPilot (arXiv)", "Wang_2024_Tutor-CoPilot_arXiv.pdf"),
    ("paper-vanlehn-2011", "VanLehn 2011 Relative Effectiveness of Tutoring", "VanLehn_2011_Relative-Effectiveness-Tutoring.pdf"),
    ("paper-vanlehn-dup", "EffectivenessOfTutoring (疑似 VanLehn 2011 重复)", "EffectivenessOfTutoring_Vanlehn.pdf"),
    ("paper-4cid-2012", "van Merrienboer 2012 Ten Steps 4CID (中文)", "vanMerrienboer_2012_TenSteps-4CID_综合学习的十个步骤_中文.pdf"),
    ("paper-tla-cn", "教学评一致性 研究述评 (中文)", "教学评一致性_研究述评_中文.pdf"),
    ("paper-bloom-1984", "Bloom 1984 The 2 Sigma Problem", "Bloom_1984_2-Sigma-Problem.pdf"),
    ("paper-nickow-2020", "Nickow 2020 Tutoring Meta-Analysis (NBER w27476)", "Nickow_2020_Tutoring-MetaAnalysis_NBER-w27476.pdf"),
    ("paper-moe-2022", "MOE 2022 义务教育课程方案", "MOE_2022_义务教育课程方案.pdf"),
]


def clean_text(s: str) -> str:
    s = s.replace("\r\n", "\n").replace("\r", "\n")
    s = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f]", "\n", s)
    s = re.sub(r"[ \t]+\n", "\n", s)
    s = re.sub(r"\n{3,}", "\n\n", s)
    s = re.sub(r"[ \t]{2,}", " ", s)
    return s.strip()


def slugify(s: str, maxlen: int = 48) -> str:
    s = unicodedata.normalize("NFKC", s or "")
    s = re.sub(r'[\\/:*?"<>|\n\r\t]+', " ", s)
    s = re.sub(r"\s+", " ", s).strip(" ._-")
    return s[:maxlen].strip(" ._-") or "untitled"


def find_file(directory: Path, prefix: str) -> Path | None:
    for f in sorted(directory.iterdir()):
        if f.name.startswith(prefix):
            return f
    return None


def md5(path: Path) -> str:
    return hashlib.md5(path.read_bytes()).hexdigest()


def pick_units(toc, page_count: int):
    """从 pymupdf TOC 选择合适的切分层级, 返回 [{level,title,start,end}] (start/end 1-based inclusive)"""
    if not toc:
        return None
    l1 = [e for e in toc if e[0] == 1]
    l2 = [e for e in toc if e[0] == 2]
    units_raw = l2 if (4 <= len(l2) <= 130) else l1
    units_raw = [e for e in units_raw if isinstance(e[2], int) and 0 < e[2] <= page_count]
    if not units_raw:
        return None
    units = []
    for i, (lvl, title, page) in enumerate(units_raw):
        end = units_raw[i + 1][2] - 1 if i + 1 < len(units_raw) else page_count
        if page > end:
            end = page
        units.append({"level": lvl, "title": (title or "").strip(), "start": page, "end": end})
    return units


def parse_pdf_document(path: Path):
    """返回 (doc, page_count, mean_chars_per_page, toc) 或抛异常"""
    doc = pymupdf.open(str(path))
    if doc.needs_pass:
        if not doc.authenticate(""):
            raise RuntimeError("encrypted, cannot authenticate")
    n = doc.page_count
    mid = max(0, min(n // 3, max(0, n - 10)))
    sample_pages = list(range(mid, min(mid + 10, n)))
    sample = [doc.load_page(i).get_text("text").strip() for i in sample_pages]
    mean_chars = sum(len(t) for t in sample) / max(1, len(sample))
    toc = doc.get_toc(simple=True)
    return doc, n, mean_chars, toc


def parse_pdf_book(bid, title, path, report_rows):
    doc, n, mean_chars, toc = parse_pdf_document(path)
    scanned = mean_chars < 30
    status = "OK" if not scanned else "SCANNED?"
    units = pick_units(toc, n)
    if scanned:
        units = None  # 扫描版不做文本切分
    chapter_meta = []
    total_chars = 0
    out_dir = OUT / "books" / bid
    (out_dir / "chapters").mkdir(parents=True, exist_ok=True)
    if units:
        seq = 0
        for u in units:
            seq += 1
            pages = list(range(u["start"] - 1, u["end"]))
            text = "\n".join(doc.load_page(i).get_text("text") for i in pages)
            text = clean_text(text)
            if len(text) < 60:
                continue  # 空章节（封面/版权页）跳过
            fname = f"ch{seq:02d}_{slugify(u['title'])}.txt"
            (out_dir / "chapters" / fname).write_text(text, encoding="utf-8", newline="\n")
            total_chars += len(text)
            chapter_meta.append({"seq": seq, "level": u["level"], "title": u["title"],
                                 "start_page": u["start"], "end_page": u["end"],
                                 "file": f"chapters/{fname}", "chars": len(text)})
    else:
        # 无目录或扫描版 -> 整页分段落盘（每30页一块），扫描版仅存文本层(可能为空)
        seq = 0
        for start in range(1, n + 1, 30):
            seq += 1
            end = min(start + 29, n)
            text = clean_text("\n".join(doc.load_page(i).get_text("text") for i in range(start - 1, end)))
            fname = f"part{seq:02d}_pages{start:04d}-{end:04d}.txt"
            (out_dir / "chapters" / fname).write_text(text, encoding="utf-8", newline="\n")
            total_chars += len(text)
            chapter_meta.append({"seq": seq, "title": f"pages {start}-{end}",
                                 "start_page": start, "end_page": end,
                                 "file": f"chapters/{fname}", "chars": len(text)})
    doc.close()
    meta = {"book_id": bid, "title": title, "source_file": path.name, "format": "pdf",
            "pages": n, "mean_chars_per_page_mid": round(mean_chars, 1),
            "text_layer": not scanned, "toc_entries": len(toc), "chapters": chapter_meta,
            "total_chars": total_chars, "status": status}
    (out_dir / "meta.json").write_text(json.dumps(meta, ensure_ascii=False, indent=1), encoding="utf-8", newline="\n")
    report_rows.append({"id": bid, "file": path.name, "pages": n,
                        "mean_chars": round(mean_chars, 1), "toc": len(toc),
                        "units": len(chapter_meta), "chars": total_chars, "status": status})
    print(f"[book] {bid}: pages={n} toc={len(toc)} units={len(chapter_meta)} chars={total_chars} status={status}")
    return meta


def parse_epub_book(bid, title, path, report_rows):
    import ebooklib
    from ebooklib import epub
    from bs4 import BeautifulSoup
    book = epub.read_epub(str(path))
    out_dir = OUT / "books" / bid
    (out_dir / "chapters").mkdir(parents=True, exist_ok=True)
    chapter_meta = []
    total_chars = 0
    seq = 0
    for idref, _linear in book.spine:
        item = book.get_item_with_id(idref)
        if item is None:
            continue
        soup = BeautifulSoup(item.get_content(), "html.parser")
        for t in soup(["script", "style"]):
            t.decompose()
        text = clean_text(soup.get_text("\n"))
        if len(text) < 300:
            continue
        seq += 1
        h = soup.find(["h1", "h2", "h3"])
        ctitle = h.get_text(" ", strip=True)[:60] if h else (item.title or f"doc-{seq:02d}")
        fname = f"ch{seq:02d}_{slugify(ctitle)}.txt"
        (out_dir / "chapters" / fname).write_text(text, encoding="utf-8", newline="\n")
        total_chars += len(text)
        chapter_meta.append({"seq": seq, "title": ctitle, "file": f"chapters/{fname}", "chars": len(text)})
    meta = {"book_id": bid, "title": title, "source_file": path.name, "format": "epub",
            "text_layer": True, "chapters": chapter_meta, "total_chars": total_chars, "status": "OK"}
    (out_dir / "meta.json").write_text(json.dumps(meta, ensure_ascii=False, indent=1), encoding="utf-8", newline="\n")
    report_rows.append({"id": bid, "file": path.name, "pages": "-", "mean_chars": "-",
                        "toc": "-", "units": len(chapter_meta), "chars": total_chars, "status": "OK"})
    print(f"[book] {bid}: units={len(chapter_meta)} chars={total_chars} status=OK")
    return meta


def parse_mobi_book(bid, title, path, report_rows):
    import mobi
    from bs4 import BeautifulSoup
    tempdir, filepath = mobi.extract(str(path))
    root = Path(tempdir)
    htmls = [p for p in root.rglob("*") if p.suffix.lower() in (".html", ".htm", ".xhtml")]
    if not htmls:
        raise RuntimeError("no html extracted from mobi")
    main = max(htmls, key=lambda p: p.stat().st_size)
    raw = main.read_text(encoding="utf-8", errors="ignore")
    out_dir = OUT / "books" / bid
    (out_dir / "chapters").mkdir(parents=True, exist_ok=True)
    chapter_meta = []
    total_chars = 0
    # 尝试按 h1/h2 标题位置切章
    marks = [(m.start(), m.group(2)) for m in
             re.finditer(r"<h[12][^>]*>(.*?)</h[12]>", raw, flags=re.I | re.S)]
    segs = []
    if marks:
        pos_titles = [(pos, clean_text(re.sub(r"<[^>]+>", " ", t))) for pos, t in marks]
        # 过滤超短/重复标题
        pos_titles = [(p, t) for p, t in pos_titles if t]
        if len(pos_titles) >= 4:
            for i, (p, t) in enumerate(pos_titles):
                q = pos_titles[i + 1][0] if i + 1 < len(pos_titles) else len(raw)
                segs.append((t, raw[p:q]))
    if not segs:
        segs = [(title, raw)]
    seq = 0
    for ctitle, seg in segs:
        soup = BeautifulSoup(seg, "html.parser")
        for t in soup(["script", "style"]):
            t.decompose()
        text = clean_text(soup.get_text("\n"))
        if len(text) < 300:
            continue
        seq += 1
        fname = f"ch{seq:02d}_{slugify(ctitle)}.txt"
        (out_dir / "chapters" / fname).write_text(text, encoding="utf-8", newline="\n")
        total_chars += len(text)
        chapter_meta.append({"seq": seq, "title": ctitle, "file": f"chapters/{fname}", "chars": len(text)})
    # 全文也留一份便于检索长尾诀窍
    full = clean_text(BeautifulSoup(raw, "html.parser").get_text("\n"))
    (out_dir / "fulltext.txt").write_text(full, encoding="utf-8", newline="\n")
    meta = {"book_id": bid, "title": title, "source_file": path.name, "format": "mobi",
            "text_layer": True, "chapters": chapter_meta, "total_chars": total_chars + len(full),
            "status": "OK", "note": "fulltext.txt 备用全文"}
    (out_dir / "meta.json").write_text(json.dumps(meta, ensure_ascii=False, indent=1), encoding="utf-8", newline="\n")
    report_rows.append({"id": bid, "file": path.name, "pages": "-", "mean_chars": "-",
                        "toc": "-", "units": len(chapter_meta), "chars": total_chars, "status": "OK"})
    print(f"[book] {bid}: units={len(chapter_meta)} chars={total_chars} status=OK")
    return meta


def parse_paper(pid, title, path, report_rows):
    doc, n, mean_chars, toc = parse_pdf_document(path)
    text = clean_text("\n".join(doc.load_page(i).get_text("text") for i in range(n)))
    doc.close()
    out = OUT / "papers" / f"{pid}.txt"
    out.write_text(text, encoding="utf-8", newline="\n")
    status = "OK" if mean_chars >= 30 else "SCANNED?"
    report_rows.append({"id": pid, "file": path.name, "pages": n, "mean_chars": round(mean_chars, 1),
                        "toc": len(toc), "units": 1, "chars": len(text), "status": status})
    print(f"[paper] {pid}: pages={n} chars={len(text)} status={status}")
    return {"paper_id": pid, "title": title, "source_file": path.name, "pages": n,
            "text_layer": mean_chars >= 30, "chars": len(text), "status": status}


def main():
    report_rows = []
    book_toc = {}
    papers_meta = {}

    for bid, title, prefix in BOOKS:
        path = find_file(BOOKS_DIR, prefix)
        if path is None:
            report_rows.append({"id": bid, "file": prefix, "pages": "-", "mean_chars": "-",
                                "toc": "-", "units": "-", "chars": "-", "status": "FILE NOT FOUND"})
            print(f"[book] {bid}: FILE NOT FOUND ({prefix})")
            continue
        try:
            if path.suffix.lower() == ".pdf":
                meta = parse_pdf_book(bid, title, path, report_rows)
            elif path.suffix.lower() == ".epub":
                meta = parse_epub_book(bid, title, path, report_rows)
            elif path.suffix.lower() == ".mobi":
                meta = parse_mobi_book(bid, title, path, report_rows)
            else:
                raise RuntimeError(f"unsupported format {path.suffix}")
            book_toc[bid] = meta
        except Exception as e:
            report_rows.append({"id": bid, "file": path.name, "pages": "-", "mean_chars": "-",
                                "toc": "-", "units": "-", "chars": "-", "status": f"ERROR: {e}"})
            print(f"[book] {bid}: ERROR {e}")
            book_toc[bid] = {"book_id": bid, "title": title, "source_file": path.name,
                             "status": f"ERROR: {e}"}

    for pid, title, fname in PAPERS:
        path = PAPERS_DIR / fname
        if not path.exists():
            report_rows.append({"id": pid, "file": fname, "pages": "-", "mean_chars": "-",
                                "toc": "-", "units": "-", "chars": "-", "status": "FILE NOT FOUND"})
            print(f"[paper] {pid}: FILE NOT FOUND")
            continue
        try:
            papers_meta[pid] = parse_paper(pid, title, path, report_rows)
        except Exception as e:
            report_rows.append({"id": pid, "file": fname, "pages": "-", "mean_chars": "-",
                                "toc": "-", "units": "-", "chars": "-", "status": f"ERROR: {e}"})
            papers_meta[pid] = {"paper_id": pid, "title": title, "source_file": fname,
                                "status": f"ERROR: {e}"}

    # VanLehn 重复校验
    vl1 = PAPERS_DIR / "VanLehn_2011_Relative-Effectiveness-Tutoring.pdf"
    vl2 = PAPERS_DIR / "EffectivenessOfTutoring_Vanlehn.pdf"
    dup_note = {"checked": False, "identical_bytes": False}
    if vl1.exists() and vl2.exists():
        m1, m2 = md5(vl1), md5(vl2)
        t1 = (OUT / "papers" / "paper-vanlehn-2011.txt").read_text(encoding="utf-8")[:1500]
        t2 = (OUT / "papers" / "paper-vanlehn-dup.txt").read_text(encoding="utf-8")[:1500]
        dup_note = {"checked": True,
                    "md5_vanlehn_2011": m1, "md5_effectivenessoftutoring": m2,
                    "identical_bytes": m1 == m2,
                    "text_head_identical": t1 == t2}
        if m1 == m2 or t1 == t2:
            (OUT / "papers" / "paper-vanlehn-dup.txt").write_text(
                "DUPLICATE of paper-vanlehn-2011 (EffectivenessOfTutoring_Vanlehn.pdf 与 "
                "VanLehn_2011_Relative-Effectiveness-Tutoring.pdf 内容一致), 已去重, 不参与蒸馏。\n",
                encoding="utf-8", newline="\n")
            papers_meta["paper-vanlehn-dup"]["status"] = "DUPLICATE-REMOVED"
            print(f"[dedup] VanLehn duplicated: md5 equal={m1==m2}")

    (OUT / "book_toc.json").write_text(json.dumps(book_toc, ensure_ascii=False, indent=1),
                                       encoding="utf-8", newline="\n")
    (OUT / "papers_meta.json").write_text(json.dumps(papers_meta, ensure_ascii=False, indent=1),
                                          encoding="utf-8", newline="\n")

    lines = ["# Stage 0 解析报告 (parse_report.md)", "",
             f"- 生成时间: 2026-11-29", f"- 输入: 13 本书 + 14 篇论文", "",
             "| ID | 文件 | 页数 | 中页均字符 | TOC条目 | 切分单元 | 总字符 | 状态 |",
             "|---|---|---|---|---|---|---|---|"]
    for r in report_rows:
        lines.append(f"| {r['id']} | {r['file']} | {r['pages']} | {r['mean_chars']} | "
                     f"{r['toc']} | {r['units']} | {r['chars']} | {r['status']} |")
    lines += ["", "## VanLehn 重复校验", "", f"- identical bytes: {dup_note.get('identical_bytes')}",
              f"- md5: {dup_note.get('md5_vanlehn_2011')} / {dup_note.get('md5_effectivenessoftutoring')}",
              f"- 结论: {'EffectivenessOfTutoring_Vanlehn.pdf 与 VanLehn_2011 为同一文件, 已去重, 只蒸馏 paper-vanlehn-2011' if dup_note.get('identical_bytes') or dup_note.get('text_head_identical') else '内容不同, 需人工复核'}",
              "", "## 扫描版/异常处理说明", ""]
    scanned = [r for r in report_rows if r["status"].startswith("SCANNED") or r["status"].startswith("ERROR")]
    if scanned:
        for r in scanned:
            lines.append(f"- **{r['id']}** ({r['file']}): {r['status']} — 待 OCR 或人工复核, 未用模型脑补。")
    else:
        lines.append("- 无扫描版或解析失败项。")
    (OUT / "parse_report.md").write_text("\n".join(lines), encoding="utf-8", newline="\n")
    print("\n=== parse_report.md written ===")


if __name__ == "__main__":
    main()
