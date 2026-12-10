# -*- coding: utf-8 -*-
"""Stage 0 收尾：重建 parse_report.md（含 OCR 结果与去重结论）"""
import json
import sys
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8")

PRE = Path(__file__).resolve().parents[1] / "preprocessed"


def book_rows():
    rows = []
    toc = json.loads((PRE / "book_toc.json").read_text(encoding="utf-8"))
    for bid, m in toc.items():
        ocr = PRE / "books" / bid / "ocr_meta.json"
        if bid.startswith("paper-"):
            continue
        if ocr.exists():
            om = json.loads(ocr.read_text(encoding="utf-8"))
            rows.append((bid, m.get("source_file", ""), "-", "-", "-", "-",
                         om.get("total_chars", "-"), "OCR-OK(RapidOCR 200dpi)"))
        else:
            pages = len(list((PRE / "books" / bid / "pages").glob("p*.txt"))) if (PRE / "books" / bid / "pages").exists() else 0
            if m.get("status") == "OK":
                rows.append((bid, m.get("source_file", ""), m.get("pages", "-"),
                             m.get("mean_chars_per_page_mid", "-"), m.get("toc_entries", "-"),
                             len(m.get("chapters", [])), m.get("total_chars", "-"), "OK(文本层)"))
            elif pages:
                rows.append((bid, m.get("source_file", ""), m.get("pages", "-"), "-", "-", "-",
                             "-", f"OCR进行中({pages}页)"))
            else:
                rows.append((bid, m.get("source_file", ""), m.get("pages", "-"), "-", "-", "-",
                             "-", m.get("status", "?")))
    return rows


def paper_rows():
    rows = []
    pm = json.loads((PRE / "papers_meta.json").read_text(encoding="utf-8"))
    for pid, m in pm.items():
        if pid.startswith("paper-vanlehn-dup"):
            rows.append((pid, m.get("source_file", ""), m.get("pages", "-"), "-", "-", "-",
                         m.get("chars", "-"), "DUPLICATE-REMOVED"))
            continue
        ocr = PRE / "papers" / pid / "ocr_meta.json"
        if ocr.exists():
            om = json.loads(ocr.read_text(encoding="utf-8"))
            rows.append((pid, m.get("source_file", ""), m.get("pages", "-"), "-", "-", "-",
                         om.get("total_chars", "-"), "OCR-OK(RapidOCR)"))
        else:
            rows.append((pid, m.get("source_file", ""), m.get("pages", "-"),
                         m.get("pages", "-"), "-", "-", m.get("chars", "-"),
                         "OK(文本层)" if m.get("text_layer") else m.get("status", "?")))
    return rows


def main():
    lines = ["# Stage 0 解析报告（parse_report.md · 最终版）", "",
             "生成方式：tools/parse_input.py（文本层解析+切分）+ tools/ocr_scanned.py（扫描版 RapidOCR 200dpi）+ 本脚本汇总。", "",
             "## 一、13 本书解析状态", "",
             "| ID | 文件 | 页数 | 均字符/页 | TOC | 切分单元 | 总字符 | 状态 |",
             "|---|---|---|---|---|---|---|---|"]
    for r in book_rows():
        lines.append("| " + " | ".join(str(x) for x in r) + " |")
    lines += ["", "## 二、14 篇论文解析状态", "",
              "| ID | 文件 | 页数 | 单元 | 总字符 | 状态 |",
              "|---|---|---|---|---|---|"]
    for pid, f, pages, a, b, c, chars, status in paper_rows():
        lines.append(f"| {pid} | {f} | {pages} | 1 | {chars} | {status} |")
    lines += ["", "## 三、去重结论", "",
              "- `EffectivenessOfTutoring_Vanlehn.pdf` 与 `VanLehn_2011_Relative-Effectiveness-Tutoring.pdf`：**MD5 完全一致（602280 字节）**，判定同一文件。已去重：仅蒸馏 paper-vanlehn-2011，paper-vanlehn-dup 占位标记不蒸馏。", "",
              "## 四、扫描版处理说明", "",
              "- 5 本中文书为纯扫描版（无文本层）：book-hlw-cn / book-pi-liansheng / book-hekekang / book-solo / book-dick-carey-cn → 全部经 **RapidOCR(onnxruntime) 200dpi** 全书 OCR，逐页文本存 `pages/pNNNN.txt`，全文（带 ===PAGE n=== 标记）存 `ocr_fulltext.txt`。未使用模型脑补，全部内容可溯源到页面图像。",
              "- `paper-moe-2022` 与 `paper-bloom-1984` 为扫描版 → 同样 OCR 全文。",
              "- book-dick-carey-cn 扫描版仅作中文术语对照；主源为 book-dick-carey-en（文本层完整），符合任务书'以一版为主'。",
              "- 切分规则：PDF 有 TOC 用 L1/L2 条目切章；无 TOC 按30页分段；EPUB 按 spine 文档切章；MOBI 解包后按 h1/h2 标题切章（失败则整书存 fulltext.txt）。",
              "- 大文件二次切分：>110k 字符的章节文件按 ~55k 拆为 __partNofM.txt（tools/rechunk_large_units.py），同步修正 book_toc.json。"]
    (PRE / "parse_report.md").write_text("\n".join(lines), encoding="utf-8", newline="\n")
    print("parse_report.md rebuilt")


if __name__ == "__main__":
    main()
