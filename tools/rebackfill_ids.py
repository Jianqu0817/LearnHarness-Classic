# -*- coding: utf-8 -*-
"""重编号后把 summaries/CONFLICT_PRIORITY 中的旧正式ID映射为新正式ID。
依据: knowledge-base/_id_mapping_v1.json (temp->旧final) + _id_mapping.json (temp->新final)
"""
import json
import re
import sys
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8")
ROOT = Path(__file__).resolve().parents[1]

v1 = json.loads((ROOT / "knowledge-base" / "_id_mapping_v1.json").read_text(encoding="utf-8"))
v2 = json.loads((ROOT / "knowledge-base" / "_id_mapping.json").read_text(encoding="utf-8"))
old_of = {m["temp"]: m["final"] for m in v1}
new_of = {m["temp"]: m["final"] for m in v2}
# 旧final -> 新final（含被去重的temp指向其并入目标的新final）
dedup = json.loads((ROOT / "knowledge-base" / "_dedup_log.json").read_text(encoding="utf-8"))
for r in dedup:
    rid, tgt = r["removed"], r.get("into")
    if tgt and tgt in new_of:
        old_of[rid] = old_of.get(tgt, rid)
remap = {}
for temp, of_ in old_of.items():
    nf = new_of.get(temp)
    if nf and nf != of_:
        remap[of_] = nf
print(f"重映射条目: {len(remap)}")
targets = sorted((ROOT / "staging" / "summaries").glob("*.md"))
targets.append(ROOT / "knowledge-base" / "CONFLICT_PRIORITY.md")
pat = re.compile(r"\b(GD|DG|PP|MS|FS|RU|MC|DP)_\d{3}\b")
total = 0
for p in targets:
    t = p.read_text(encoding="utf-8")
    n = 0
    def sub(m):
        global total
        nid = remap.get(m.group(0))
        if nid:
            return nid
        return m.group(0)
    t2 = pat.sub(sub, t)
    # 统计替换数
    n = sum(1 for m in pat.finditer(t) if m.group(0) in remap)
    total += n
    if n:
        p.write_text(t2, encoding="utf-8", newline="\n")
        print(f"{p.name}: {n} 处")
print(f"共 {total} 处旧ID已更新" + ("（dry-run未写盘）" if "--dry" in sys.argv else "（已写盘）"))
