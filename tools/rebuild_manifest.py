# -*- coding: utf-8 -*-
"""扫描 knowledge-base/ 全量卡片，重建 MANIFEST.yaml（增量维护用，替代 merge_kb.py 的全量重建）。"""
import re
import sys
from pathlib import Path

import yaml

if __package__:
    from .validate_kb import parse_card
else:
    from validate_kb import parse_card

sys.stdout.reconfigure(encoding="utf-8")

REPO_ROOT = Path(__file__).resolve().parents[1]
KB = REPO_ROOT / "knowledge-base"
CATS = ["01_goal_and_decomposition", "02_learner_diagnostics", "03_pedagogical_patterns",
        "04_tutor_micro_skills", "05_fewshot_dialogues", "06_assessment_rubrics",
        "07_meta_coaching", "08_domain_packs"]
FM_RE = re.compile(r"^---\s*\n(.*?)\n---\s*\n", re.S)

cards = []
bad = 0
for cat in CATS:
    for p in sorted((KB / cat).glob("*.md")):
        m = FM_RE.match(p.read_text(encoding="utf-8"))
        if not m:
            print(f"[NO-FM] {p}")
            bad += 1
            continue
        try:
            fm = yaml.safe_load(m.group(1))
            if not isinstance(fm, dict):
                raise ValueError("frontmatter 不是字典")
        except Exception as e:
            print(f"[YAML-ERR] {p}: {e}")
            bad += 1
            continue
        # 一致性检查
        issues = []
        if str(fm.get("card_id")) not in p.name:
            issues.append(f"card_id {fm.get('card_id')} 与文件名不符")
        if fm.get("category") != cat:
            issues.append(f"category {fm.get('category')} 与目录 {cat} 不符")
        issues.extend(parse_card(p)["issues"])
        if issues:
            print(f"[MISMATCH] {p.name}: {'; '.join(issues)}")
            bad += 1
            continue
        cards.append({
            "card_id": str(fm.get("card_id")), "path": f"{cat}/{p.name}",
            "title": fm.get("title"), "target_role": fm.get("target_role"),
            "category": cat, "scenarios": fm.get("scenarios"),
            "mastery_level": fm.get("mastery_level"), "tags": fm.get("tags"),
            "index_summary": fm.get("index_summary"),
        })

if bad or not cards:
    print(f"索引未重建：有效卡片 {len(cards)}，问题卡片 {bad}。保留原 MANIFEST.yaml。", file=sys.stderr)
    sys.exit(1)

manifest = {"version": "1.1", "total_cards": len(cards), "cards": cards}
(KB / "MANIFEST.yaml").write_text(yaml.safe_dump(manifest, allow_unicode=True, sort_keys=False),
                                  encoding="utf-8", newline="\n")
from collections import Counter
print(f"MANIFEST 重建完成: {len(cards)} 张（version 1.1），异常 {bad}")
print("分布:", dict(Counter(c["category"] for c in cards)))
roles = Counter(c["target_role"] for c in cards)
print("角色:", dict(roles))
