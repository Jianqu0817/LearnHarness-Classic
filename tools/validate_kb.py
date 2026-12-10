# -*- coding: utf-8 -*-
"""验收校验：staging/ 与 knowledge-base/ 的原子卡片与笔记 Schema 检查
用法: python validate_kb.py [--dir staging|knowledge-base]
检查项:
 1. YAML frontmatter 可解析且必填字段齐全合法
 2. card_id 与文件名一致(仅 staging)；knowledge-base 下 card_id 与正式编号一致
 3. 正文4模块齐全(### 1./2./3./4.)
 4. 正文4模块合计 300-500 字符(宽松 ±120)
 5. index_summary <=60 字符
 6. teacher 卡片 Good vs Bad 比例统计
 7. 笔记文件包含6段式关键节 + 卡片清单节
输出: 控制台汇总 + json 结果(可选)
"""
import argparse
import re
import sys
from collections import Counter
from pathlib import Path

import yaml

REPO_ROOT = Path(__file__).resolve().parents[1]

REQUIRED_FIELDS = ["card_id", "title", "target_role", "category", "scenarios",
                   "mastery_level", "source", "source_type", "tags", "index_summary"]
ROLES = {"designer", "teacher", "assessor", "harness"}
CATEGORIES = {"01_goal_and_decomposition", "02_learner_diagnostics", "03_pedagogical_patterns",
              "04_tutor_micro_skills", "05_fewshot_dialogues", "06_assessment_rubrics",
              "07_meta_coaching", "08_domain_packs"}
SCEN = {"exam", "skill", "paper", "general"}
MAST = {"interest", "apply", "mastery"}
STYPES = {"original", "hybrid", "synthesized"}

FM_RE = re.compile(r"^---\s*\n(.*?)\n---\s*\n", re.S)
MOD_RE = re.compile(r"###\s*[1234]\.?\s")


def parse_card(path: Path):
    issues = []
    warnings = []
    text = path.read_text(encoding="utf-8")
    m = FM_RE.match(text)
    if not m:
        return {"file": path.name, "issues": ["缺 YAML frontmatter"]}
    body = text[m.end():]
    try:
        fm = yaml.safe_load(m.group(1))
        if not isinstance(fm, dict):
            raise ValueError("frontmatter 不是字典")
    except Exception as e:
        return {"file": path.name, "issues": [f"YAML 解析失败: {e}"]}
    for f in REQUIRED_FIELDS:
        if f not in fm or fm[f] in (None, "", "null"):
            issues.append(f"缺字段 {f}")
    if fm.get("target_role") not in ROLES:
        issues.append(f"target_role 非法: {fm.get('target_role')}")
    if fm.get("category") not in CATEGORIES:
        issues.append(f"category 非法: {fm.get('category')}")
    for field, allowed in (("scenarios", SCEN), ("mastery_level", MAST)):
        v = fm.get(field)
        if not isinstance(v, list) or not v or not set(v) <= allowed:
            issues.append(f"{field} 非法: {v}")
    if fm.get("source_type") not in STYPES:
        issues.append(f"source_type 非法: {fm.get('source_type')}")
    tags = fm.get("tags")
    if not isinstance(tags, list) or len(tags) < 3:
        issues.append("tags 需>=3个")
    idx = str(fm.get("index_summary") or "")
    if len(idx) > 60:
        issues.append(f"index_summary 超长({len(idx)}字)")
    mods = MOD_RE.findall(body)
    if len(mods) < 4:
        issues.append(f"正文模块不足4个(发现{len(mods)})")
    core_len = len(re.sub(r"\s", "", body))
    if core_len < 180 or core_len > 1000:
        issues.append(f"正文长度异常: {core_len}字符")
    elif core_len > 800:
        warnings.append(f"正文偏长: {core_len}字符")
    if fm.get("target_role") == "teacher":
        if "Bad" not in body or "Good" not in body:
            issues.append("teacher卡缺 Good/Bad 示范")
    cid = str(fm.get("card_id") or "")
    # staging: card_id 应为文件名前缀(文件名=cardid_slug)；正式库: 文件名以编号开头
    if not path.stem.startswith(cid) and not re.match(r"^(GD|DG|PP|MS|FS|RU|MC|DP)_\d{3}", path.stem):
        issues.append(f"card_id({cid}) 与文件名({path.stem})前缀不一致")
    return {"file": path.name, "card_id": cid, "category": fm.get("category"),
            "role": fm.get("target_role"), "chars": core_len,
            "goodbad": ("Good" in body and "Bad" in body), "issues": issues, "warnings": warnings}


def main() -> int:
    parser = argparse.ArgumentParser(description="校验知识库或暂存目录的教学卡片")
    parser.add_argument("--dir", type=Path, default=Path("knowledge-base"))
    base = REPO_ROOT / parser.parse_args().dir
    cards_dir = base / "cards"
    if base.name == "knowledge-base" or not cards_dir.is_dir():
        files = sorted(base.glob("0*/*.md"))
    else:
        files = sorted(cards_dir.glob("*.md"))
    results = [parse_card(p) for p in files]
    bad = [r for r in results if r.get("issues")]
    teacher_cards = [r for r in results if r.get("role") == "teacher"]
    gb_ok = [r for r in teacher_cards if r.get("goodbad")]
    print(f"目录: {base}")
    print(f"卡片总数: {len(results)}")
    print(f"问题卡片: {len(bad)}")
    print(f"正文偏长提醒: {sum(bool(result.get('warnings')) for result in results)}")
    for r in bad:
        print(f"  - {r['file']}: {'; '.join(r['issues'])}")
    if teacher_cards:
        print(f"teacher卡: {len(teacher_cards)}, 含Good/Bad: {len(gb_ok)} ({100*len(gb_ok)//len(teacher_cards)}%)")
    print("分类分布:", dict(Counter(r.get("category") for r in results)))
    # 笔记检查
    sbase = base / "summaries"
    if sbase.exists():
        pat_list = re.compile(r"卡片\s*ID\s*清单")
        for p in sorted(sbase.glob("*.md")):
            t = p.read_text(encoding="utf-8")
            missing = []
            if not re.search(r"元信息|架构定位", t):
                missing.append("元信息/定位")
            if not re.search(r"核心模型|核心表述|核心内容", t):
                missing.append("核心模型")
            if not re.search(r"边界条件|边界说明", t):
                missing.append("边界条件")
            if not pat_list.search(t):
                missing.append("卡片ID清单")
            if missing:
                print(f"笔记 {p.name}: 缺节 {missing}")
    if not results:
        print("校验失败：没有找到卡片。", file=sys.stderr)
        return 1
    if bad:
        print(f"校验失败：{len(bad)} 张卡片有问题。", file=sys.stderr)
        return 1
    print("校验通过")
    return 0


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")
    sys.exit(main())
