# -*- coding: utf-8 -*-
"""Stage 0b: 扫描版 PDF 的 OCR 预处理 (RapidOCR)
用法: python ocr_scanned.py <book_id|paper_id> <文件名前缀> [first_page] [last_page]
输出: preprocessed/books/<bid>/pages/pNNNN.txt  (书籍, 每页一个文件)
      preprocessed/books/<bid>/ocr_fulltext.txt (带 ===PAGE n=== 标记的全文, 便于 rg 定位)
      preprocessed/papers/<pid>/pages/*.txt + 覆盖 preprocessed/papers/<pid>.txt (论文)
支持断点续跑: 已存在的页文件跳过。
"""
import json
import os
import sys
import time
from pathlib import Path

os.environ.setdefault("OMP_NUM_THREADS", "3")

import cv2
import numpy as np
import pymupdf
from rapidocr_onnxruntime import RapidOCR

cv2.setNumThreads(2)

sys.stdout.reconfigure(encoding="utf-8")

ROOT = Path(__file__).resolve().parents[1]
DPI = 200


def find_file(directory: Path, prefix: str) -> Path | None:
    for f in sorted(directory.iterdir()):
        if f.name.startswith(prefix):
            return f
    return None


def main():
    bid = sys.argv[1]
    prefix = sys.argv[2]
    first = int(sys.argv[3]) if len(sys.argv) > 3 else 1
    last_arg = int(sys.argv[4]) if len(sys.argv) > 4 else None

    is_paper = bid.startswith("paper-")
    if is_paper:
        path = ROOT / "edu-papers" / "pdf" / prefix
        if not path.exists():
            path = find_file(ROOT / "edu-papers" / "pdf", prefix)
        out_dir = ROOT / "preprocessed" / "papers" / bid
    else:
        path = find_file(ROOT / "books", prefix)
        out_dir = ROOT / "preprocessed" / "books" / bid
    if path is None or not path.exists():
        print(f"[{bid}] FILE NOT FOUND for prefix {prefix}")
        sys.exit(1)

    doc = pymupdf.open(str(path))
    n = doc.page_count
    last = last_arg or n
    pages_dir = out_dir / "pages"
    pages_dir.mkdir(parents=True, exist_ok=True)

    ocr = RapidOCR()
    t0 = time.time()
    done = 0
    for i in range(first - 1, min(last, n)):
        pno = i + 1
        pf = pages_dir / f"p{pno:04d}.txt"
        if pf.exists():
            done += 1
            continue
        pix = doc.load_page(i).get_pixmap(dpi=DPI)
        arr = cv2.imdecode(np.frombuffer(pix.tobytes("png"), np.uint8), cv2.IMREAD_COLOR)
        res, _ = ocr(arr)
        text = "\n".join(str(r[1]) for r in res) if res else ""
        pf.write_text(text.strip(), encoding="utf-8", newline="\n")
        done += 1
        if done % 10 == 0 or pno == last:
            rate = (time.time() - t0) / done
            print(f"[{bid}] page {pno}/{last} done={done} rate={rate:.2f}s/p elapsed={int(time.time()-t0)}s", flush=True)
    doc.close()

    # 汇总全文（带页码标记）
    all_pages = sorted(pages_dir.glob("p*.txt"))
    parts = []
    total = 0
    for pf in all_pages:
        t = pf.read_text(encoding="utf-8").strip()
        pno = int(pf.stem[1:])
        parts.append(f"===PAGE {pno}===\n{t}")
        total += len(t)
    fulltext = "\n\n".join(parts)
    if is_paper:
        (ROOT / "preprocessed" / "papers" / f"{bid}.txt").write_text(fulltext, encoding="utf-8", newline="\n")
        (out_dir / "ocr_fulltext.txt").write_text(fulltext, encoding="utf-8", newline="\n")
    else:
        (out_dir / "ocr_fulltext.txt").write_text(fulltext, encoding="utf-8", newline="\n")
    meta = {"id": bid, "source_file": path.name, "pages": n, "ocr_range": [first, min(last, n)],
            "dpi": DPI, "engine": "rapidocr_onnxruntime", "total_chars": total,
            "status": "OCR-OK"}
    (out_dir / "ocr_meta.json").write_text(json.dumps(meta, ensure_ascii=False, indent=1),
                                           encoding="utf-8", newline="\n")
    print(f"[{bid}] OCR COMPLETE pages={len(all_pages)} chars={total} elapsed={int(time.time()-t0)}s", flush=True)


if __name__ == "__main__":
    main()
