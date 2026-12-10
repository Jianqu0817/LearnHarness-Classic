# -*- coding: utf-8 -*-
"""Stage 0c: 将过大的章节文本文件(>MAX)切分为 ~MAX/2 的 partN 文件, 便于下游 Agent 按块阅读。
对 preprocessed/books/*/chapters/*.txt 中超长文件原地拆分, 并同步修正 meta.json / book_toc.json。
"""
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PRE = ROOT / "preprocessed"
MAX = 110_000


def split_file(path: Path):
    text = path.read_text(encoding="utf-8")
    if len(text) <= MAX:
        return None
    paras = text.split("\n")
    chunks, cur, size = [], [], 0
    for p in paras:
        cur.append(p)
        size += len(p) + 1
        if size >= MAX // 2 and len(cur) > 20:
            chunks.append("\n".join(cur))
            cur, size = [], 0
    if cur:
        chunks.append("\n".join(cur))
    if len(chunks) < 2:
        return None
    base = path.stem
    names = []
    for i, c in enumerate(chunks, 1):
        np_ = path.parent / f"{base}__part{i}of{len(chunks)}.txt"
        np_.write_text(c, encoding="utf-8", newline="\n")
        names.append((np_.name, len(c)))
    path.unlink()
    return names


def main():
    toc_path = PRE / "book_toc.json"
    toc = json.loads(toc_path.read_text(encoding="utf-8"))
    for bid, meta in toc.items():
        chs = meta.get("chapters") or []
        if not chs:
            continue
        for ch in chs:
            f = PRE / "books" / bid / ch["file"]
            if not f.exists():
                continue
            names = split_file(f)
            if names:
                print(f"[{bid}] split {ch['file']} -> {len(names)} parts")
                base_file = ch["file"]
                ch["file"] = f"chapters/{names[0][0]}"
                ch["parts"] = [n for n, _ in names]
                ch["chars"] = sum(c for _, c in names)
        toc_path.write_text(json.dumps(toc, ensure_ascii=False, indent=1), encoding="utf-8", newline="\n")
    print("rechunk done")


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    main()
