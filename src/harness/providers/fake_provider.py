"""Deterministic offline FakeLLMProvider for tests, mock demos, and zero-key CLI runs."""

from __future__ import annotations

import asyncio
import json
import uuid
from typing import AsyncIterator

from .base import LLMProvider, ModelSlot, ProviderMessage, StreamDelta, ToolDefinition


class FakeLLMProvider(LLMProvider):
    """Offline provider returning realistic pedagogical streams, blueprints, assessments, and insights."""

    provider_name = "fake"

    def __init__(self, *, chunk_delay_sec: float = 0.0) -> None:
        self.chunk_delay_sec = chunk_delay_sec

    async def stream(
        self,
        *,
        messages: list[ProviderMessage],
        model: str,
        slot: ModelSlot = ModelSlot.STRONG,
        tools: list[ToolDefinition] | None = None,
        temperature: float = 0.4,
    ) -> AsyncIterator[StreamDelta]:
        sys_text = "\n".join(m.content for m in messages if m.role == "system")
        last_user = next((m.content for m in reversed(messages) if m.role == "user"), "")
        has_tool_result = messages and messages[-1].role == "tool"

        if "OUTPUT_ROLE: COURSE_INTAKE" in sys_text:
            context = json.loads(last_user)
            answers = [turn["content"] for turn in context["history"] if turn["role"] == "user"]
            topic = context["topic_hint"] or answers[0].strip()[:80]
            ready = len(answers) > 1
            goal = answers[-1] if ready else ""
            materials = "已附材料" if context["source_excerpts"] else "无指定材料"
            level = "从简短示例开始，在课中确认起点"
            depth = context.get("previous_brief", {}).get("target_depth") or context.get("default_target_depth", "apply")
            depth_label = {"overview": "了解大意", "apply": "能应用", "mastery": "深入掌握"}[depth]
            if ready:
                reply = (
                    f"（离线演示）主题：{topic}。目标：{goal}。材料：{materials}。"
                    f"先学到{depth_label}，{level}。你可以确认开始备课，也可以继续调整。"
                )
            else:
                reply = "（离线演示）学完这节课，你最想能独自完成什么？"
            payload = {
                "ready": ready,
                "reply": reply,
                "topic": topic,
                "goal": goal,
                "goal_evidence": goal,
                "materials": materials,
                "level": level,
                "target_depth": depth,
                "scenario": "general",
            }
            yield StreamDelta(text_delta=json.dumps(payload, ensure_ascii=False), prompt_tokens=70, completion_tokens=50)
            yield StreamDelta(done=True)
            return

        # 1. Designer AI JSON blueprint generation
        if "OUTPUT_ROLE: DESIGNER_BLUEPRINT" in sys_text:
            payload = {
                "blueprint_id": f"bp_{uuid.uuid4().hex[:8]}",
                "topic": "Attention Is All You Need (Transformer Self-Attention)",
                "scenario": "paper",
                "paradigm_template": "cognitive_apprenticeship",
                "control_mode": "guided",
                "positioning": "interleaved_transfer",
                "element_interactivity": "high",
                "contract": {
                    "target_depth": "apply",
                    "surface_style": "concise, concrete analogies, step-by-step",
                    "verification_rule": "Explain in own words or pass a counterexample check before advancing.",
                    "agreed_by_learner": True,
                },
                "stages": [
                    {
                        "stage_id": "stage_probe",
                        "title": "先备摸底与问题聚焦",
                        "objective": "诊断学习者对序列建模与注意力直觉的起点。",
                        "target_concepts": ["sequence_bottleneck"],
                        "bound_card_ids": ["GD_001", "MS_001"],
                        "fallback_card_ids": ["MS_002"],
                        "exit_criteria": "说出 RNN 顺序依赖导致的并行/长距瓶颈，或完成 1 次直觉预测。",
                        "task_class": "conceptual_probe",
                        "is_transfer_variant": False,
                        "max_turns_hint": 4,
                    },
                    {
                        "stage_id": "stage_qkv",
                        "title": "Q/K/V 机制与缩放点积拆解",
                        "objective": "建立 Query-Key 相似度匹配与 sqrt(d_k) 缩放的因果理解。",
                        "target_concepts": ["scaled_dot_product_attention"],
                        "bound_card_ids": ["MS_003", "MS_024"],
                        "fallback_card_ids": ["MS_008"],
                        "exit_criteria": "用自己的话解释为什么除以 sqrt(d_k)，并通过反例边界检验。",
                        "task_class": "mechanism_explain",
                        "is_transfer_variant": False,
                        "max_turns_hint": 6,
                    },
                    {
                        "stage_id": "stage_transfer",
                        "title": "边界迁移与 Teach-back 验收",
                        "objective": "脱离文本支架迁移应用 Self-Attention 到新问题。",
                        "target_concepts": ["self_attention_complexity"],
                        "bound_card_ids": ["FS_001", "RU_019"],
                        "fallback_card_ids": ["MS_022"],
                        "exit_criteria": "独立完成 1 次变式反例辨析或 3 分钟费曼复述。",
                        "task_class": "transfer_check",
                        "is_transfer_variant": True,
                        "max_turns_hint": 5,
                    },
                ],
            }
            if "## Confirmed intake handoff" in sys_text:
                topic = json.loads(last_user)["topic"]
                payload["topic"] = topic
                payload["contract"]["verification_rule"] = f"用一个小例子展示如何运用 {topic} 的核心概念。"
                payload["stages"] = [
                    {
                        "stage_id": "stage_worked_example",
                        "title": "看一个最小示例",
                        "objective": f"通过一个示范识别 {topic} 中最关键的一步。",
                        "target_concepts": ["course_core_concept"],
                        "bound_card_ids": ["MS_003"],
                        "fallback_card_ids": ["MS_008"],
                        "exit_criteria": "能指出示例中的关键步骤并说出它的作用。",
                    },
                    {
                        "stage_id": "stage_apply",
                        "title": "独立应用",
                        "objective": f"用一个新例子练习 {topic} 的关键步骤。",
                        "target_concepts": ["course_core_concept"],
                        "bound_card_ids": ["MS_001"],
                        "fallback_card_ids": ["MS_002"],
                        "exit_criteria": "能独立提交一个例子，并解释选择的步骤。",
                    },
                ]
            if "## Course plan handoff" in sys_text:
                context = json.loads(last_user)
                topic = context["topic"]
                payload["topic"] = topic
                next_milestone = context["next_milestone"]
                previous_report = context["previous_report"]
                directive = context["active_directive"]
                reviews = context["due_reviews"]
                misconceptions = context["unresolved_misconceptions"]
                if "## Cross-lesson adaptation" in sys_text:
                    focus_concepts = next_milestone["focus_concepts"] if next_milestone else [f"{topic}_transfer"]
                    payload["stages"] = [{
                        "stage_id": "stage_followup_apply",
                        "title": next_milestone["title"] if next_milestone else "用新情境迁移",
                        "objective": f"自行选择步骤，把 {topic} 用到一个未见过的情境。",
                        "target_concepts": focus_concepts,
                        "bound_card_ids": ["MS_001"],
                        "exit_criteria": "独立说明自己的选择，并检验一个反例。",
                    }]
                    diff = []
                    if reviews:
                        diff.append("开场先独立回忆" + "、".join(item["concept_name"] for item in reviews) + "，再进入新例。")
                    if misconceptions:
                        diff.append(f'针对上次的误解“{misconceptions[0]["description"]}”，增加一个对照例。')
                    elif directive:
                        if directive["target_role"] == "designer":
                            payload["stages"][0]["exit_criteria"] = directive["acceptance_check"]
                        diff.append(f'根据上次反馈调整检验：{directive["acceptance_check"]}')
                    elif previous_report:
                        diff.append("把上一课的示范换成独立完成的变式，检查能否在新情境选对步骤。")
                    payload["adaptation_diff"] = diff or [f"开课时先用新例子提取{topic}的关键条件，再继续迁移练习。"]
                else:
                    broad_goal = context["target_depth"] == "mastery"
                    milestones = [{
                        "lesson_index": 1,
                        "title": f"{topic}：辨认核心机制",
                        "focus_concepts": payload["stages"][0]["target_concepts"],
                    }]
                    if broad_goal:
                        milestones.extend([
                            {"lesson_index": 2, "title": f"{topic}：独立应用", "focus_concepts": [f"{topic}_application"]},
                            {"lesson_index": 3, "title": f"{topic}：迁移与边界", "focus_concepts": [f"{topic}_transfer"]},
                        ])
                    payload["course_plan"] = {
                        "plan_mode": "multi_lesson_syllabus" if broad_goal else "rolling_single",
                        "rationale": (
                            "要从解释机制走到独立迁移，分三节分别检验。"
                            if broad_goal else "把目标收在本节能完成的一个应用任务。"
                        ),
                        "milestones": milestones,
                    }
                if context["target_depth"] == "overview":
                    payload["stages"] = [
                        {
                            "stage_id": "stage_core",
                            "title": "核心概念",
                            "objective": f"说明 {topic} 的含义与用途。",
                            "target_concepts": [f"{topic}_core"],
                            "bound_card_ids": ["MS_072"],
                            "exit_criteria": "讲清核心概念和它解决的问题。",
                        },
                        {
                            "stage_id": "stage_example",
                            "title": "工作样例与边界",
                            "objective": f"用一个例子展示 {topic} 的用法和边界。",
                            "target_concepts": [f"{topic}_example"],
                            "bound_card_ids": ["MS_071"],
                            "exit_criteria": "演示一个工作样例并说明一个适用条件。",
                        },
                    ]
                    if "adaptation_diff" in payload:
                        payload["adaptation_diff"] = ["用一个对照示例承接上一课，再讲本课要点。"]
                    if "course_plan" in payload:
                        payload["course_plan"]["rationale"] = "本节讲清核心概念与一个使用情境。"
                        milestones[0]["focus_concepts"] = payload["stages"][0]["target_concepts"]
            text = json.dumps(payload, ensure_ascii=False)
            yield StreamDelta(text_delta=text, prompt_tokens=180, completion_tokens=220)
            yield StreamDelta(done=True)
            return

        # 2. Isolated Assessor AI JSON report (P17)
        if "OUTPUT_ROLE: ISOLATED_ASSESSOR" in sys_text:
            context = json.loads(last_user)
            turns = context["sanitized_turns"]
            learner_turns = [turn for turn in turns if turn["role"] in ("student", "user")]
            has_response = bool(learner_turns and turns[-1]["role"] in ("assistant", "tutor"))
            updates = []
            solo = 1
            if learner_turns:
                quote = learner_turns[-1]["content"].strip()
                explicit_causal_chain = (
                    "方差" in quote and "梯度" in quote and ("根号" in quote or "sqrt" in quote)
                )
                affirmation = quote.rstrip("！。! .") in {"我懂了", "懂了", "明白了", "我明白了"}
                if explicit_causal_chain or affirmation:
                    solo = 4 if explicit_causal_chain else 2
                    updates.append({
                        "concept_id": "scaled_dot_product_attention" if explicit_causal_chain else "session_core_concept",
                        "concept_name": "Scaled Dot-Product Attention" if explicit_causal_chain else context["topic"],
                        "proposed_status": "mastered" if explicit_causal_chain else "tentative",
                        "evidence_type": "explain_in_own_words" if explicit_causal_chain else "self_report",
                        "evidence_quote": quote,
                        "solo_level": solo,
                    })

            previous_passed = None
            previous_note = ""
            active_directive = context["active_directive"]
            if active_directive is not None:
                check = active_directive.get("acceptance_check", "")
                previous_note = "离线演示只核对验收条件明确要求出现的原话。"
                for left, right in (("“", "”"), ('"', '"'), ("`", "`")):
                    _, opening, rest = check.partition(left)
                    phrase, closing, _ = rest.partition(right)
                    if opening and closing and phrase and turns:
                        candidates = learner_turns if ("学习者" in check or "Learner" in check) else turns
                        observed = next((turn for turn in candidates if phrase.casefold() in turn["content"].casefold()), None)
                        previous_passed = observed is not None
                        previous_note = (
                            f"轮次 {observed['turn_id']} 的原话含“{phrase}”。"
                            if observed else f"可见课堂日志中未见要求的原话“{phrase}”。"
                        )
                        break

            report = {
                "tone_score": 4.5,
                "structure_score": 4.2 if solo == 4 else (2.2 if solo == 2 else 3.0),
                "overall_solo_level": solo,
                "dominant_icap_mode": "constructive" if solo == 4 else "passive",
                "attribution": "none",
                "proposed_mastery_updates": updates,
                "friction_points": [],
                "directive": {
                    "target_role": "teacher",
                    "action": "问学习者为什么会这么判断。",
                    "trigger_condition": "当学习者提交一次答案后。",
                    "acceptance_check": "学习者的解释包含“因为”。",
                },
                "mrbench_8dim": {
                    "mistake_identification": 1,
                    "mistake_location": 1,
                    "no_answer_reveal": 2,
                    "guidance_quality": 1,
                    "actionability": 1,
                    "coherence": 2,
                    "tone": 2,
                    "humanlikeness": 2,
                } if has_response else None,
                "previous_directive_passed": previous_passed,
                "previous_directive_note": previous_note,
                "summary": "离线演示评估；分数用于检查结构化链路。",
            }
            yield StreamDelta(text_delta=json.dumps(report, ensure_ascii=False), prompt_tokens=150, completion_tokens=180)
            yield StreamDelta(done=True)
            return

        # 3. Background Memory Consolidator JSON (L1-L4 User Understanding)
        if "OUTPUT_ROLE: MEMORY_CONSOLIDATOR" in sys_text:
            quote = (last_user or "喜欢先用生活类比理解概念再看数学公式")[:100]
            mem_payload = {
                "cognitive_style_summary": "Prefers intuitive analogies first, followed by causal mechanism verification.",
                "propositions": [
                    {
                        "statement": "Scaling dot products by 1/sqrt(d_k) keeps softmax gradients away from saturation regions.",
                        "domain_tag": "transformer",
                    }
                ],
                "insights": [
                    {
                        "category": "cognitive_style",
                        "summary": "Learns fastest when concrete retrieval analogies precede formal equations.",
                        "evidence_quote": quote,
                        "confidence": 0.82,
                    }
                ],
            }
            yield StreamDelta(text_delta=json.dumps(mem_payload, ensure_ascii=False), prompt_tokens=120, completion_tokens=110)
            yield StreamDelta(done=True)
            return

        # 4. Compaction summarizer
        if "Summarize the settled tutoring dialogue" in sys_text:
            yield StreamDelta(
                text_delta="Settled turns covered motivation for self-attention over sequential RNNs and Q/K/V similarity matching.",
                prompt_tokens=90,
                completion_tokens=30,
            )
            yield StreamDelta(done=True)
            return

        # 5. Side-question brief helper
        if "OUTPUT_ROLE: SIDE_HELPER" in sys_text:
            ans = f"简短补充：关于“{last_user[:40]}”，核心在于通过缩放因子稳定点积方差，避免 Softmax 落入梯度极小区域。"
            for ch in [ans[i : i + 12] for i in range(0, len(ans), 12)]:
                if self.chunk_delay_sec:
                    await asyncio.sleep(self.chunk_delay_sec)
                yield StreamDelta(text_delta=ch)
            yield StreamDelta(prompt_tokens=60, completion_tokens=35, done=True)
            return

        if tools and "OUTPUT_ROLE: PRACTITIONER" in sys_text:
            context = json.loads(last_user)
            tool_name = tools[0].name
            if tool_name == "propose_problem":
                concept_ids = context["allowed_concept_ids"]
                concept_id = concept_ids[0]
                completed_count = context["completed_problem_count"]
                if "scaled_dot_product_attention" in concept_ids:
                    high_dimension = 4096 + 512 * completed_count
                    arguments = {
                        "concept_id": "scaled_dot_product_attention",
                        "concept_name": "缩放点积注意力",
                        "variant_axis": "dimension",
                        "prompt": (
                            f"同一批样本里，两组零均值、单位方差且近似独立的向量，维度分别是 64 和 {high_dimension}。"
                            "把各自的原始点积送入同一个 Softmax；哪组权重更容易偏向极少数项？解释原因。"
                        ),
                        "hidden_solution": "维度增加时点积方差随维度增长，分数跨度变大，Softmax 更容易饱和。",
                        "hidden_rubric": "能把点积方差的变化、分数跨度和 Softmax 输出集中这三个环节串起来。",
                    }
                else:
                    arguments = {
                        "concept_id": concept_id,
                        "concept_name": "单条件迁移",
                        "variant_axis": "scenario_size",
                        "prompt": (
                            f"任选本课一个可检验的结论。构造一个包含 {2 + completed_count} 个对象的情境，"
                            "说明该结论为何适用。保留对象数量，只改一个前提，再说明结论是否仍成立及其理由。"
                        ),
                        "hidden_solution": "先写出例题使用的规则，改变该规则的一个前提，比较新旧判断是否还成立。",
                        "hidden_rubric": "前后只改一项，明确使用的规则以及新条件下的判断理由。",
                    }
            elif tool_name == "give_comments_only_feedback":
                arguments = {
                    "problem_id": context["problem_id"],
                    "comment": context["answer"][:48],
                    "next_step": "justify_link",
                }
            else:
                answer = context["answer"]
                if "点积" in context["prompt"]:
                    passed = "方差" in answer and any(
                        signal in answer.casefold() for signal in ("饱和", "集中", "softmax")
                    )
                else:
                    passed = "因为" in answer and ("改" in answer or "如果" in answer) and len(answer) > 30
                arguments = {
                    "problem_id": context["problem_id"],
                    "outcome": "passed" if passed else "partial",
                    "evidence_type": "independent_solve",
                    "evidence_quote": answer[:160],
                    "solo_level": 4 if passed else 2,
                }
            yield StreamDelta(
                tool_call_index=0,
                tool_call_id=f"call_{uuid.uuid4().hex[:8]}",
                tool_name=tool_name,
                tool_args_delta=json.dumps(arguments, ensure_ascii=False),
            )
            yield StreamDelta(prompt_tokens=100, completion_tokens=70, done=True)
            return

        # 6. Teacher interactive turn
        available = {tool.name for tool in tools or []} if not has_tool_result else set()
        if "Contract depth: overview |" in sys_text:
            moving_to_example = (
                "Current stage [1/2]" in sys_text and "advance_stage" in available and "继续" in last_user
            )
            if moving_to_example:
                yield StreamDelta(
                    tool_call_index=0, tool_call_id=f"call_{uuid.uuid4().hex[:8]}", tool_name="advance_stage",
                    tool_args_delta=json.dumps({"reason": "已介绍注意力的核心概念，继续看工作样例。"}, ensure_ascii=False),
                )
            if moving_to_example or "Current stage [2/2]" in sys_text:
                reply = "看一个注意力的示范：查天气时，天气相关的词拿到较高权重；权重高的词对结果贡献更大。"
            else:
                reply = "注意力是一种按相关程度汇总信息的方法：先比较当前需求与各个线索，再按权重合成结果。"
        elif "blackboard_put_sandbox" in available and "python 实操" in last_user.lower():
            yield StreamDelta(
                tool_call_index=0, tool_call_id=f"call_{uuid.uuid4().hex[:8]}", tool_name="blackboard_put_sandbox",
                tool_args_delta=json.dumps({
                    "title": "给数字求平方", "instructions": "补全 square 函数，让它返回输入的平方，再试试负数。",
                    "concept_id": "python_square_function", "concept_name": "用 Python 写平方函数",
                    "function_name": "square", "starter_code": "def square(x):\n    pass",
                    "public_cases": [{"args": [4], "expected": 16}],
                    "cases": [{"args": [-3], "expected": 9}, {"args": [0], "expected": 0}],
                }, ensure_ascii=False),
            )
            reply = "试着补全黑板上的函数。先运行看反馈，写好后提交验收。"
        elif "request_workspace_command" in available and "列出课程目录" in last_user:
            yield StreamDelta(tool_call_index=0, tool_call_id=f"call_{uuid.uuid4().hex[:8]}",
                              tool_name="request_workspace_command", tool_args_delta='{"command":"ls","cwd":"."}')
            reply = "我申请查看这门课的文件列表。你可以先猜一个文件名，再决定是否批准。"
        elif not has_tool_result and tools and ("懂了" in last_user or "明白" in last_user):
            # Trigger anti-fake-understanding card
            tc_args = json.dumps(
                {
                    "card_kind": "comprehension_check",
                    "title": "真懂验收（换皮边界检验）",
                    "prompt": "如果把 d_k 从 64 扩大到 4096 却忘记除以 sqrt(d_k)，Softmax 输出和反向传播梯度会发生什么？",
                    "concept_id": "scaled_dot_product_attention",
                },
                ensure_ascii=False,
            )
            yield StreamDelta(
                tool_call_index=0,
                tool_call_id=f"call_{uuid.uuid4().hex[:8]}",
                tool_name="emit_interaction_card",
                tool_args_delta=tc_args,
            )
            reply = "收到，我们花 30 秒做个边界反例确认：如果把向量维度 d_k 扩大到 4096 但去掉 1/sqrt(d_k) 缩放，你预测 Softmax 的权重分布和梯度会怎么变化？"
        elif not has_tool_result and tools and (
            "Softmax 直接把每个点积除以维度" in last_user or "点积的方差反而会小" in last_user
        ):
            # Offline learner fixtures pose these two distinct misconceptions consecutively.
            # Emit the same attempt signal as a live teacher; the harness decides which scaffold to load.
            yield StreamDelta(
                tool_call_index=0, tool_call_id=f"call_{uuid.uuid4().hex[:8]}",
                tool_name="log_learning_signal", tool_args_delta=json.dumps({"succeeded": False}),
            )
            reply = ("先分开两步：原始点积分数是什么，归一化后的权重又是什么？"
                     if "Softmax 直接" in last_user else "先只看两项。两项相互独立、方差都是 1，它们相加的方差是多少？")
        elif not has_tool_result and tools and ("为什么" in last_user or "原文" in last_user or "论文" in last_user):
            tc_args = json.dumps(
                {
                    "query": last_user[:40],
                    **({} if "## Course sources" in sys_text else {
                        "quote": "We suspect that for large values of d_k, the dot products grow large in magnitude, pushing the softmax function into regions where it has extremely small gradients.",
                    }),
                },
                ensure_ascii=False,
            )
            yield StreamDelta(
                tool_call_index=0,
                tool_call_id=f"call_{uuid.uuid4().hex[:8]}",
                tool_name="highlight_source",
                tool_args_delta=tc_args,
            )
            reply = "好问题，我已在左侧定位到原论文第 3.2.1 节的对应段落。作者指出大维度下点积方差变大，会把 Softmax 推入梯度极小区域。你能用自己的话把“为什么点积大就会梯度小”串起来吗？"
        else:
            reply = (
                "我们先聚焦核心直觉：把 Query 想成你此刻想查的“检索需求”，"
                "Key 是每个词条对外展示的“索引标签”，Value 才是实际携带的语义内容。"
                "先不做数学推导，你觉得如果所有词都直接两两算相似度，相比 RNN 一步步往后传，最大的收益和代价分别是什么？"
            )

        for piece in [reply[i : i + 16] for i in range(0, len(reply), 16)]:
            if self.chunk_delay_sec:
                await asyncio.sleep(self.chunk_delay_sec)
            yield StreamDelta(text_delta=piece)
        yield StreamDelta(prompt_tokens=200, completion_tokens=95, done=True)
