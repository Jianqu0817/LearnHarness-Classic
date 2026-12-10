# -*- coding: utf-8 -*-
"""Stage 3 收尾：把 staging/summaries/*.md 中的 TEMP 卡片ID 回填为正式全局ID。
依据 knowledge-base/_id_mapping.json；同时确保每个笔记文末有『拆出的原子卡片ID清单』节。
用法: python finalize_summaries.py [--apply]   （不带 --apply 仅预览替换数量）
"""
import json
import re
import sys
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8")

ROOT = Path(__file__).resolve().parents[1]
STG_SUM = ROOT / "staging" / "summaries"
MAP = ROOT / "knowledge-base" / "_id_mapping.json"


def main():
    apply = "--apply" in sys.argv
    mapping = json.loads(MAP.read_text(encoding="utf-8"))
    tid2final = {m["temp"]: m["final"] for m in mapping}
    # 被去重移除的 TEMP 卡映射到并入目标
    dedup_log_path = ROOT / "knowledge-base" / "_dedup_log.json"
    if dedup_log_path.exists():
        removed = json.loads(dedup_log_path.read_text(encoding="utf-8"))
        final_of = {m["temp"]: m["final"] for m in mapping}
        for r in removed:
            tgt = r.get("into")
            if tgt and tgt in final_of:
                tid2final[r["removed"]] = final_of[tgt]
    pat = re.compile(r"TEMP_[A-Z0-9]+_\d{2}")
    total = 0
    targets = sorted(STG_SUM.glob("*.md"))
    conflict = ROOT / "knowledge-base" / "CONFLICT_PRIORITY.md"
    if conflict.exists():
        targets.append(conflict)
    for p in targets:
        t = p.read_text(encoding="utf-8")
        found = set(pat.findall(t))
        n = 0
        def sub(m):
            nonlocal n
            fid = tid2final.get(m.group(0))
            if fid:
                n += 1
                return fid
            return m.group(0)
        t2 = pat.sub(sub, t)
        is_conflict = p.name == "CONFLICT_PRIORITY.md"
        if not is_conflict and "卡片ID清单" not in t2 and "卡片 ID 清单" not in t2:
            t2 = t2.rstrip() + "\n\n## ⑥ 拆出的原子卡片ID清单\n（见正文各节标注的卡片编号；正式编号见 knowledge-base/MANIFEST.yaml）\n"
        unresolved = [x for x in found if x not in tid2final]
        if unresolved:
            print(f"[warn] {p.name}: 未映射TEMP ID {unresolved}")
        if n or t2 != t:
            print(f"{p.name}: 替换 {n} 处")
            total += n
            if apply:
                p.write_text(t2, encoding="utf-8", newline="\n")
    print(f"共替换 {total} 处 TEMP 引用" + ("（已写盘）" if apply else "（dry-run）"))


if __name__ == "__main__":
    main()
