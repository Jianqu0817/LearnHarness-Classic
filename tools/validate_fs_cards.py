"""Validate new FS cards: frontmatter 10 fields, enums, index_summary<=40, body length, banned words."""
import re, sys, pathlib
sys.stdout.reconfigure(encoding="utf-8", errors="replace")
REPO_ROOT = pathlib.Path(__file__).resolve().parents[1]
KB = REPO_ROOT / "knowledge-base" / "05_fewshot_dialogues"
BANNED = ["全班", "举手", "这学期", "同学", "班级", "课堂纪律", "同桌", "小学生", "初中生", "高中生"]
REQ = ["card_id","title","target_role","category","scenarios","mastery_level","source","source_type","tags","index_summary"]
SC_OK = {"exam","skill","paper","general"}
ML_OK = {"interest","apply","mastery"}
ok = True
files = sorted(KB.glob("FS_0*.md"))
if not files:
    sys.exit("校验失败：没有找到 few-shot 卡片。")
for f in files:
    txt = f.read_text(encoding="utf-8")
    m = re.match(r"^---\n(.*?)\n---\n(.*)$", txt, re.S)
    if not m:
        print(f"[FAIL] {f.name}: no frontmatter"); ok = False; continue
    fm, body = m.group(1), m.group(2)
    d = {}
    cur = None
    for line in fm.split("\n"):
        if line.startswith("- ") and cur:
            d.setdefault(cur, []).append(line[2:].strip())
        elif ":" in line:
            k, v = line.split(":", 1)
            cur = k.strip()
            v = v.strip()
            if v: d[cur] = v
    miss = [k for k in REQ if k not in d or d[k] in ("", [])]
    if miss:
        print(f"[FAIL] {f.name}: missing {miss}"); ok = False
    cid = str(d.get("card_id",""))
    exp = f.stem.split("_")[0] + "_" + f.stem.split("_")[1]
    if cid != exp:
        print(f"[FAIL] {f.name}: card_id {cid} != filename {exp}"); ok = False
    if d.get("target_role") != "teacher" or d.get("category") != "05_fewshot_dialogues":
        print(f"[FAIL] {f.name}: role/category wrong"); ok = False
    sc = d.get("scenarios", [])
    sc = sc if isinstance(sc, list) else [sc]
    if not set(sc) <= SC_OK:
        print(f"[FAIL] {f.name}: bad scenarios {sc}"); ok = False
    ml = d.get("mastery_level", [])
    ml = ml if isinstance(ml, list) else [ml]
    if not set(ml) <= ML_OK:
        print(f"[FAIL] {f.name}: bad mastery {ml}"); ok = False
    st = str(d.get("source_type",""))
    if st not in ("original","hybrid"):
        print(f"[FAIL] {f.name}: source_type={st}"); ok = False
    idx = str(d.get("index_summary",""))
    if len(idx) > 40:
        print(f"[FAIL] {f.name}: index_summary {len(idx)} chars"); ok = False
    tg = d.get("tags", [])
    tg = tg if isinstance(tg, list) else [tg]
    if not (3 <= len(tg) <= 6):
        print(f"[FAIL] {f.name}: tags n={len(tg)}"); ok = False
    body_nc = len(re.sub(r"\s", "", body))
    if not (250 <= body_nc <= 620):
        print(f"[WARN] {f.name}: body {body_nc} chars (target 300-500)")
    hits = [w for w in BANNED if w in txt]
    if hits:
        print(f"[FAIL] {f.name}: banned words {hits}"); ok = False
    if "决策链" not in txt or "错因识别" not in txt:
        print(f"[FAIL] {f.name}: no decision chain"); ok = False
    print(f"[OK] {f.name}: id={cid} sc={sc} ml={ml} st={st} idx={len(idx)}ch tags={len(tg)} body={body_nc}ch")
print("ALL OK" if ok else "HAS FAILURES")
sys.exit(0 if ok else 1)
