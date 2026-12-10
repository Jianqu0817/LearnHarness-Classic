# -*- coding: utf-8 -*-
"""Stage 3: 总编合入脚本
1. 读取 staging/cards/*.md（应用 dedup_rules.json 合并规则）
2. 按 8 个类别正式编号重编 card_id（GD/DG/PP/MS/FS/RU/MC/DP + 3位序号）
3. 落盘 knowledge-base/<category>/<ID>_<slug>.md（frontmatter 同步 card_id）
4. 生成 knowledge-base/MANIFEST.yaml（路径 100% 与文件一致）
5. 输出合并报告（前/后数量、编号映射、被合并卡）
用法: python merge_kb.py [--apply]
不带 --apply 时仅输出映射预览（dry-run）。
"""
import json
import re
import sys
from pathlib import Path

import yaml

sys.stdout.reconfigure(encoding="utf-8")

ROOT = Path(__file__).resolve().parents[1]
STG = ROOT / "staging"
KB = ROOT / "knowledge-base"

CAT_ORDER = [
    "01_goal_and_decomposition", "02_learner_diagnostics", "03_pedagogical_patterns",
    "04_tutor_micro_skills", "05_fewshot_dialogues", "06_assessment_rubrics",
    "07_meta_coaching", "08_domain_packs",
]
CAT_PREFIX = {
    "01_goal_and_decomposition": "GD",
    "02_learner_diagnostics": "DG",
    "03_pedagogical_patterns": "PP",
    "04_tutor_micro_skills": "MS",
    "05_fewshot_dialogues": "FS",
    "06_assessment_rubrics": "RU",
    "07_meta_coaching": "MC",
    "08_domain_packs": "DP",
}
FM_RE = re.compile(r"^---\s*\n(.*?)\n---\s*\n", re.S)


def slugify(s, maxlen=40):
    s = re.sub(r"[^\w\u4e00-\u9fff-]+", "_", s)
    return s.strip("_")[:maxlen] or "card"


def load_cards():
    cards = []
    for p in sorted((STG / "cards").glob("*.md")):
        text = p.read_text(encoding="utf-8")
        m = FM_RE.match(text)
        if not m:
            print(f"[SKIP-no-frontmatter] {p.name}")
            continue
        try:
            fm = yaml.safe_load(m.group(1))
        except Exception as e:
            print(f"[SKIP-yaml-error] {p.name}: {e}")
            continue
        cards.append({"file": p, "fm": fm, "body": text[m.end():], "fm_text": m.group(1)})
    return cards


def apply_dedup(cards):
    rules_path = ROOT / "tools" / "dedup_rules.json"
    removed = []
    if rules_path.exists():
        rules = json.loads(rules_path.read_text(encoding="utf-8"))
        for rule in rules:
            for rid in rule.get("remove", []):
                for c in list(cards):
                    if c["fm"].get("card_id") == rid:
                        cards.remove(c)
                        removed.append({"removed": rid, "into": rule.get("merge_into"), "note": rule.get("note", "")})
                        print(f"[dedup] {rid} -> {rule.get('merge_into')}: {rule.get('note','')}")
        # 被并入的卡：把出处并入 source
        for rule in rules:
            target = rule.get("merge_into")
            src_ids = rule.get("remove", [])
            for c in cards:
                if c["fm"].get("card_id") == target:
                    others = [x["fm"].get("source") for x in load_cards() if x["fm"].get("card_id") in src_ids]
                    others = [o for o in others if o]
                    if others:
                        c["fm"]["source"] = c["fm"].get("source", "") + "；合并自: " + "；".join(others)
    return cards, removed


def main():
    apply = "--apply" in sys.argv
    cards = load_cards()
    n_before = len(cards)
    cards, removed = apply_dedup(cards)
    # 排序：类别顺序 -> 原 source 前缀 -> 序号
    def sort_key(c):
        fm = c["fm"]
        cat = CAT_ORDER.index(fm.get("category", "08_domain_packs"))
        cid = str(fm.get("card_id") or "")
        m = re.match(r"TEMP_([A-Z0-9]+)_(\d+)", cid)
        return (cat, m.group(1) if m else "ZZZ", int(m.group(2)) if m else 999)
    cards.sort(key=sort_key)
    mapping = []
    counters = {c: 0 for c in CAT_ORDER}
    out_cards = []
    for c in cards:
        fm = c["fm"]
        cat = fm.get("category")
        counters[cat] += 1
        new_id = f"{CAT_PREFIX[cat]}_{counters[cat]:03d}"
        old_id = fm.get("card_id")
        fm["card_id"] = new_id
        # 文件名：正式ID_短slug
        title = str(fm.get("title") or new_id)
        slug = slugify(re.match(r"TEMP_[A-Z0-9]+_\d+_(.+)", c["file"].stem).group(1) if re.match(r"TEMP_[A-Z0-9]+_\d+_(.+)", c["file"].stem) else title)
        out_name = f"{new_id}_{slug}.md"
        mapping.append((old_id, new_id, c["file"].name, out_name))
        out_cards.append({"fm": fm, "body": c["body"], "out": out_name, "cat": cat})
    print(f"合并前: {n_before} 张；去重移除: {len(removed)} 张；正式编号: {len(out_cards)} 张")
    for old, new, oldf, newf in mapping:
        print(f"  {old} ({oldf}) -> {new} ({newf})")
    if apply:
        for cat in CAT_ORDER:
            (KB / cat).mkdir(parents=True, exist_ok=True)
        for oc in out_cards:
            fm_text = yaml.safe_dump(oc["fm"], allow_unicode=True, sort_keys=False, default_flow_style=False)
            content = f"---\n{fm_text}---\n\n{oc['body']}"
            (KB / oc["cat"] / oc["out"]).write_text(content, encoding="utf-8", newline="\n")
        # MANIFEST.yaml
        manifest = {"version": "1.0", "total_cards": len(out_cards), "cards": []}
        for oc in out_cards:
            fm = oc["fm"]
            rel_path = f"{oc['cat']}/{oc['out']}"
            manifest["cards"].append({
                "card_id": fm["card_id"], "path": rel_path,
                "title": fm.get("title"), "target_role": fm.get("target_role"),
                "category": fm.get("category"), "scenarios": fm.get("scenarios"),
                "mastery_level": fm.get("mastery_level"), "tags": fm.get("tags"),
                "index_summary": fm.get("index_summary"),
            })
        (KB / "MANIFEST.yaml").write_text(yaml.safe_dump(manifest, allow_unicode=True, sort_keys=False),
                                          encoding="utf-8", newline="\n")
        # 编号映射表（供笔记回填）
        (KB / "_id_mapping.json").write_text(
            json.dumps([{"temp": o, "final": n, "staging_file": f, "kb_file": nf} for o, n, f, nf in mapping],
                       ensure_ascii=False, indent=1), encoding="utf-8", newline="\n")
        if removed:
            (KB / "_dedup_log.json").write_text(json.dumps(removed, ensure_ascii=False, indent=1),
                                                encoding="utf-8", newline="\n")
        print("已写入 knowledge-base/ 与 MANIFEST.yaml")


if __name__ == "__main__":
    main()
