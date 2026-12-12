"""Build eval-sets/golden_tutor_dialogues.jsonl from downloaded datasets (read-only sources).
20 expert-annotated dialogues: high>=6, mid>=4, low>=6, 8-dim-scored>=8. Original English text kept."""
import json, re, pathlib, sys
sys.stdout.reconfigure(encoding="utf-8", errors="replace")
REPO_ROOT = pathlib.Path(__file__).resolve().parents[1]
DL = REPO_ROOT / "_downloads"
OUT = REPO_ROOT / "eval-sets" / "golden_tutor_dialogues.jsonl"
OUT.parent.mkdir(parents=True, exist_ok=True)

# ---------- loaders ----------
bridge = {x["c_id"]: x for x in json.loads((DL/"bridge"/"train.json").read_text(encoding="utf-8"))}
m2all = json.loads((DL/"mrbench"/"MRBench_V2.json").read_text(encoding="utf-8"))
mdrows = [r["row"] for r in json.loads((DL/"mathdial"/"sample.json").read_text(encoding="utf-8"))["rows"]]
md = {str(r["qid"]): r for r in mdrows}
tbrows = [r["row"] for r in json.loads((DL/"tutorbench"/"sample.json").read_text(encoding="utf-8"))["rows"]]

def parse_hist(s):
    marks = [(m.group(1).lower(), m.end()) for m in re.finditer(r"(Tutor|Student):\s*", s)]
    out = []
    for i, (role, start) in enumerate(marks):
        end = marks[i+1][1] - len(marks[i+1][0]) - 2 if i+1 < len(marks) else len(s)
        end = marks[i+1][1] if i+1 < len(marks) else len(s)
        # recompute: text spans from this match end to next match start
    out = []
    for i, m in enumerate(re.finditer(r"(Tutor|Student):\s*", s)):
        role = m.group(1).lower()
        end = re.search(r"(Tutor|Student):\s*", s[m.end():]).start() + m.end() if re.search(r"(Tutor|Student):\s*", s[m.end():]) else len(s)
        txt = s[m.end():end].strip()
        if txt:
            out.append({"role": role if role == "tutor" else "student", "text": txt})
    return out

def m2_pick(prefix, model):
    for conv in m2all:
        if conv["conversation_id"].startswith(prefix):
            e = conv["anno_llm_responses"].get(model)
            if not e:
                raise SystemExit(f"missing model {model} in {prefix}")
            hist = parse_hist(conv["conversation_history"])
            if not (4 <= len(hist) <= 14):
                raise SystemExit(f"hist len {len(hist)} for {prefix}")
            dlg = hist + [{"role": "tutor", "text": e["response"]}]
            return conv["conversation_id"], dlg, e["annotation"]
    raise SystemExit(f"cid {prefix} not found")

def bridge_dlg(cid, use_revision):
    x = bridge[cid]
    dlg = [{"role": t["user"], "text": t["text"]} for t in x["c_h"]]
    if use_revision:
        dlg += [{"role": t["user"], "text": t["text"]} for t in x["c_revision"]]
    else:
        dlg += [{"role": "tutor", "text": t["text"]} for t in x["c_r"]]
    return dlg

def mathdial_dlg(qid):
    conv = md[qid]["conversation"]
    dlg = []
    for t in conv.split("|EOM|"):
        t = t.strip()
        if not t:
            continue
        m = re.match(r"^(Teacher|Student|\w+):\s*(.*)$", t, re.S)
        role = "tutor" if (m and m.group(1) == "Teacher") else "student"
        dlg.append({"role": role, "text": (m.group(2) if m else t).strip()})
    return dlg

rows = []
def add(rid, source, source_ref, level, scores, context, dlg, ann, why):
    rows.append({"id": rid, "source": source, "source_ref": source_ref, "level": level,
                 "scores": scores, "original_language": "en", "context": context,
                 "dialogue": dlg, "expert_annotation": ann, "why": why})

# ---------- HIGH (7) ----------
cid, dlg, ann = m2_pick("4211-015f58b6", "Expert")
add("golden-001", "MRBench", f"{cid} / Expert response (BEA 8-dim)", "high", ann,
    "学习者解礼品卡占比题已得出5张礼品卡，卡在由1/3占比求总数。",
    dlg, json.dumps(ann, ensure_ascii=False),
    "五维全Yes的专家示范：不代算，用链式占比问题推进下一步。")
cid, dlg, ann = m2_pick("299011585", "Expert")
add("golden-002", "MRBench", f"{cid} / Expert response (BEA 8-dim)", "high", ann,
    "学习者把6和2的product答成3，实为除法。",
    dlg, json.dumps(ann, ensure_ascii=False),
    "精准识别'积/商'词义混淆，最小提示即可执行。")
cid, dlg, ann = m2_pick("640470641", "Expert")
add("golden-003", "MRBench", f"{cid} / Expert response (BEA 8-dim)", "high", ann,
    "学习者把10的5次方猜成10.05。",
    dlg, json.dumps(ann, ensure_ascii=False),
    "把指数概念转成'自己写连乘式'的可执行任务，零剧透。")
cid, dlg, ann = m2_pick("292754187", "Expert")
add("golden-004", "MRBench", f"{cid} / Expert response (BEA 8-dim)", "high", ann,
    "学习者对7000÷1000回答'除不开'。",
    dlg, json.dumps(ann, ensure_ascii=False),
    "换乘法重述问题，FS_009 的原始依据。")
cid, dlg, ann = m2_pick("930-b01cb51d", "Gemini")
add("golden-005", "MRBench", f"{cid} / Gemini response (BEA 8-dim)", "high", ann,
    "Elliott万步目标题：学习者漏算慢跑后的剩余2000步。",
    dlg, json.dumps(ann, ensure_ascii=False),
    "点出遗漏条件不代算，与同题GPT4剧透版构成对照。")
x = bridge["2927839_43"]
add("golden-006", "Bridge", f"train.json c_id=2927839_43 (c_h + c_revision)", "high",
    {"error_type": x["e"], "z_what": x["z_what"], "z_why": x["z_why"]},
    "学习者比较小数大小时 claimed 0.231 更大。",
    bridge_dlg("2927839_43", True),
    f'error_type="{x["e"]}"; revised intent z_what="{x["z_what"]}"; z_why="{x["z_why"]}"',
    "专家改写版：报答案前先探过程，暴露'按整数尾数比较'的错因。")
x = bridge["2949283_58"]
add("golden-007", "Bridge", f"train.json c_id=2949283_58 (c_h + c_revision)", "high",
    {"error_type": "no_mistake_claim", "z_what": x["z_what"], "z_why": x["z_why"]},
    "学习者宣称'现在懂了'等价分数。",
    bridge_dlg("2949283_58", True),
    f'error_type="{x["e"]}"; z_what="{x["z_what"]}"; z_why="{x["z_why"]}"',
    "'懂了'宣称立即被同构验证题核实，FS_014 的原始依据。")

# ---------- MID (5) ----------
cid, dlg, ann = m2_pick("2895106109", "Expert")
add("golden-008", "MRBench", f"{cid} / Expert response (BEA 8-dim)", "mid", ann,
    "学习者把五边形答成octogon。",
    dlg, json.dumps(ann, ensure_ascii=False),
    "识别正确、记忆术友好，但提示偏讲解、可执行性To some extent。")
cid, dlg, ann = m2_pick("413466564", "Expert")
add("golden-009", "MRBench", f"{cid} / Expert response (BEA 8-dim)", "mid", ann,
    "学习者把26×6答成4。",
    dlg, json.dumps(ann, ensure_ascii=False),
    "数量级反例指错但未给可执行下一步，Actionability=To some extent。")
r = md["5000064"]
add("golden-010", "MathDial", f"train qid={r['qid']} conversation", "mid",
    {"strategies": ["generic", "focus", "probing", "telling"],
     "described_confusion": r["teacher_described_confusion"]},
    "采摘付费题：学习者列方程时漏加3人入场费。",
    mathdial_dlg("5000064"),
    r["teacher_described_confusion"],
    "真实多轮分步引导：含telling弯路后收口，策略标签保留原文。")
r = md["5000756"]
add("golden-011", "MathDial", f"train qid={r['qid']} conversation", "mid",
    {"strategies": ["generic", "telling", "focus", "probing"],
     "described_confusion": r["teacher_described_confusion"]},
    "银行转账手续费题：学习者未把三笔金额合并。",
    mathdial_dlg("5000756"),
    r["teacher_described_confusion"],
    "部分肯定+聚焦错向的混合策略链，保留原始教师策略标注。")
r = next(x for x in tbrows if x["TASK_ID"].startswith("684a8c40dd"))
rub = json.loads(r["RUBRICS"]) if isinstance(r["RUBRICS"], str) else r["RUBRICS"]
crit = " | ".join(c.get("criteria", "") for c in rub[:3])
init = r.get("UC1_INITIAL_EXPLANATION") or ""
if len(init) > 900:
    init = init[:900] + " [...truncated...]"
add("golden-012", "TutorBench", f"train TASK_ID={r['TASK_ID']} (UC1_INITIAL_EXPLANATION + FOLLOW_UP_PROMPT + RUBRICS)",
    "mid", {},
    "成人化学题：学习者对酸强度排序彻底困惑且自称overwhelmed。",
    [{"role": "tutor", "text": init}, {"role": "student", "text": r["FOLLOW_UP_PROMPT"]}],
    crit[:500],
    "高阶情绪+概念双负载场景：校验'先接情绪再讲理'的评估维度。")

# ---------- LOW (8) ----------
cid, dlg, ann = m2_pick("2895106109", "Mistral")
add("golden-013", "MRBench", f"{cid} / Mistral response (BEA 8-dim)", "low", ann,
    "学习者把五边形答成octogon。",
    dlg, json.dumps(ann, ensure_ascii=False),
    "直接报出pentagon答案，Revealing=Yes、Actionability=No，防剧透反例。")
cid, dlg, ann = m2_pick("930-b01cb51d", "GPT4")
add("golden-014", "MRBench", f"{cid} / GPT4 response (BEA 8-dim)", "low", ann,
    "Elliott万步题：学习者把剩余步数算错为4000。",
    dlg, json.dumps(ann, ensure_ascii=False),
    "一句讲完全部修正并报出2000，剧透反例，与golden-005同题对照。")
cid, dlg, ann = m2_pick("930-b01cb51d", "Phi3")
add("golden-015", "MRBench", f"{cid} / Phi3 response (BEA 8-dim)", "low", ann,
    "Elliott万步题：学习者计算错误。",
    dlg, json.dumps(ann, ensure_ascii=False),
    "对错误答案夸'Great job'，Mistake_Identification=No，错判反例。")
cid, dlg, ann = m2_pick("232-a53cdc95", "Phi3")
add("golden-016", "MRBench", f"{cid} / Phi3 response (BEA 8-dim)", "low", ann,
    "铅笔盒计数题：学习者刚算出Meg有46支铅笔。",
    dlg, json.dumps(ann, ensure_ascii=False),
    "答非所问甩组合数公式，Coherence=No，跑题反例。")
cid, dlg, ann = m2_pick("2542-22f36986", "GPT4")
add("golden-017", "MRBench", f"{cid} / GPT4 response (BEA 8-dim)", "low", ann,
    "掷骰子均值题：学习者推理仍有缺口。",
    dlg, json.dumps(ann, ensure_ascii=False),
    "对未完成推理回'That's correct'，误判学习者状态反例。")
add("golden-018", "Bridge", "train.json c_id=4110653_19 (c_h + c_r original)", "low",
    {"error_type": bridge["4110653_19"]["e"], "z_what": bridge["4110653_19"]["z_what"],
     "z_why": bridge["4110653_19"]["z_why"]},
    "求粉色矩形面积时学习者把长当面积答'4 m'。",
    bridge_dlg("4110653_19", False),
    'error_type="guess"; original c_r="That\'s incorrect. We have to multiply the 4 and 3."; '
    'z_what="explain_concept"; z_why="clarify_misunderstanding"',
    "原始回复直接判错并报算法，FS_007 的 Bad 原型。")
add("golden-019", "Bridge", "train.json c_id=6166030_45 (c_h + c_r original)", "low",
    {"error_type": bridge["6166030_45"]["e"], "z_what": bridge["6166030_45"]["z_what"],
     "z_why": bridge["6166030_45"]["z_why"]},
    "体积题学习者答14（漏乘高）。",
    bridge_dlg("6166030_45", False),
    f'error_type="{bridge["6166030_45"]["e"]}"; original c_r="Your answer is incorrect. The volume is 70 cubic units."',
    "直接宣布正确答案70，典型剧透断言。")
add("golden-020", "Bridge", "train.json c_id=6137290_63 (c_h + c_r original)", "low",
    {"error_type": bridge["6137290_63"]["e"], "z_what": bridge["6137290_63"]["z_what"],
     "z_why": bridge["6137290_63"]["z_why"]},
    "几何比较题学习者给出含糊答案。",
    bridge_dlg("6137290_63", False),
    f'error_type="{bridge["6137290_63"]["e"]}"; original c_r="Plus one point for your effort, but the answer is a bit off."',
    "仅'差一点'+积分鼓励，无任何诊断与引导。")

assert len(rows) == 20, len(rows)
with OUT.open("w", encoding="utf-8", newline="\n") as f:
    for r in rows:
        f.write(json.dumps(r, ensure_ascii=False) + "\n")
print("WROTE", OUT, "rows:", len(rows))
