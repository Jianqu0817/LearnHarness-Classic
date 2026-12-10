# -*- coding: utf-8 -*-
"""协作打包脚本：将知识库工作产物打包为 zip（UTF-8 文件名，跨平台可解压）。
排除：books/（235M 原版书籍）、edu-papers/pdf/（22M 论文PDF）、preprocessed 书籍全文（中间产物）。
"""
import sys
import time
import zipfile
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8")

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "Hackson_知识库V1.1_协作包_2026-11-30.zip"

# (源路径, zip内路径前缀) — 目录整体打包；文件单列
INCLUDE_DIRS = [
    "knowledge-base",   # 250卡+MANIFEST/GLOSSARY/CONFLICT（1.3M）
    "staging",          # 25份精读+临时卡+双代理进度（1.2M）
    "eval-sets",        # golden_tutor_dialogues.jsonl（36K）
    "tools",            # 全流程可复现脚本（129K）
    "_downloads",       # 开源数据集+PROVENANCE（9.4M，CC BY-SA等开放许可）
    "edu-papers/summaries",  # 原有2篇精读
]
INCLUDE_FILES = [
    "extraction_plan.json",
    "全量知识库蒸馏_Agent执行任务书.md",
    "知识库补齐_缺口ABCD_Agent执行任务书.md",
    "完工报告.md",
    "知识库补齐报告.md",
    "edu-papers/index.md",
    "preprocessed/parse_report.md",
    "preprocessed/book_toc.json",
    "preprocessed/papers_meta.json",
]

EXCLUDE_HINT = ("排除说明：books/（原版书籍235MB）与 edu-papers/pdf/（论文PDF 22MB）为版权原始件"
                "未入包；preprocessed/ 书籍全文文本（21MB中间产物）未入包，仅随包附 parse_report/book_toc/papers_meta。"
                "如需补充请向打包人索取或按 tools/ 管线自行生成。")


def main():
    if OUT.exists():
        OUT.unlink()
    n_files = 0
    n_bytes = 0
    with zipfile.ZipFile(OUT, "w", zipfile.ZIP_DEFLATED, compresslevel=6) as z:
        # 包内说明文件
        manifest_lines = [
            "Hackson 知识库 V1.1 协作包",
            f"打包时间: {time.strftime('%Y-%m-%d %H:%M')}",
            "",
            "## 内容",
            "- knowledge-base/  正式生产知识库：250张原子卡（8桶）+ MANIFEST.yaml v1.1 + GLOSSARY.md + CONFLICT_PRIORITY.md",
            "- staging/         25份契约B精读笔记（12书+13论文）+ 临时ID卡 + 双代理进度文件",
            "- eval-sets/       golden_tutor_dialogues.jsonl（20段带专家评分的真实对话评估基准）",
            "- tools/           全流程可复现脚本（解析/OCR/校验/合入/打包）",
            "- _downloads/      4个开源对话数据集原始件+PROVENANCE.txt（Bridge/MRBench/MathDial/TutorBench）+MRBench论文PDF",
            "- edu-papers/summaries + index.md  原有2篇论文精读与文献索引",
            "- extraction_plan.json + 两份Agent执行任务书 + 完工报告 + 知识库补齐报告",
            "- preprocessed/parse_report.md + book_toc.json + papers_meta.json  解析证据索引",
            "",
            "## " + EXCLUDE_HINT,
            "",
            "## 快速上手",
            "1. 读 knowledge-base/MANIFEST.yaml 路由全部250张卡（card_id/path/index_summary）",
            "2. 规则冲突时按 CONFLICT_PRIORITY.md 的 P1-P17 裁决",
            "3. 术语以 GLOSSARY.md 主词为准（含别名映射）",
            "4. 卡片溯源：frontmatter.source -> 书籍章节（staging/summaries 对应精读）或数据集对话ID（_downloads 原始件）",
            "5. 重跑/扩展：tools/ 下脚本按报告文档说明使用",
        ]
        z.writestr("PACKAGING.md", "\n".join(manifest_lines), compress_type=zipfile.ZIP_DEFLATED)
        for d in INCLUDE_DIRS:
            base = ROOT / d
            if not base.exists():
                print(f"[MISS] {d}")
                continue
            for p in sorted(base.rglob("*")):
                if p.is_file():
                    z.write(p, str(p.relative_to(ROOT)))
                    n_files += 1
                    n_bytes += p.stat().st_size
        for f in INCLUDE_FILES:
            p = ROOT / f
            if p.exists():
                z.write(p, f)
                n_files += 1
                n_bytes += p.stat().st_size
            else:
                print(f"[MISS] {f}")
    size = OUT.stat().st_size
    print(f"打包完成: {OUT.name}")
    print(f"  文件数: {n_files}, 原始: {n_bytes/1048576:.1f}MB, 压缩后: {size/1048576:.1f}MB")
    # 完整性校验
    with zipfile.ZipFile(OUT) as z:
        bad = z.testzip()
        names = z.namelist()
        print(f"  完整性: {'OK' if bad is None else 'BAD=' + bad}, 条目 {len(names)}")
        for key in ("knowledge-base/MANIFEST.yaml", "knowledge-base/GLOSSARY.md",
                    "knowledge-base/CONFLICT_PRIORITY.md", "eval-sets/golden_tutor_dialogues.jsonl",
                    "PACKAGING.md", "知识库补齐报告.md"):
            assert key in names, f"缺关键文件 {key}"
        print("  关键文件抽查: 全部在包")


if __name__ == "__main__":
    main()
