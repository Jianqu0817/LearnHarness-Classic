"""Interactive persistent terminal CLI (`learnharness`) with Rich streaming and slash commands."""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Optional

import typer
from rich.console import Console
from rich.panel import Panel
from rich.table import Table

from ..api.mock_scenario import stream_mock_paper_events
from ..agents.designer import BlueprintCompilationError, CoursePlanExhaustedError
from ..agents.practitioner import PracticeProtocolError
from ..grounding.document_store import SensitivePathError
from ..grounding.research import ResearchUnavailableError
from .course_workspace import CourseWorkspace, classroom_artifact
from .output_filter import sanitize_user_text
from .models.export_schemas import export_all_schemas
from .models.lesson_blueprint import ControlMode, ScenarioType, TargetDepth
from .models.session import SessionState
from .providers.base import ProviderConfigError
from .runtime import LearningHarnessRuntime, LessonProgressError, SessionBusyError, SessionNotFoundError

app = typer.Typer(name="learnharness", help="EducationSys_withAI Learning Harness CLI")
console = Console()


def _print_help() -> None:
    console.print(
        Panel(
            "/sessions               列出所有持久化历史会话\n"
            "/resume <session_id>    恢复并接续指定会话\n"
            "/status                 查看当前课程蓝图状态机与 Token 用量\n"
            "/memory                 查看 4 层透明学习者记忆（含证据引用）\n"
            "/memory-edit <id> <txt> 修改第 4 层用户理解条目\n"
            "/memory-del <id>        删除第 4 层用户理解条目\n"
            "/side <问题>            发起不阻塞主课堂的侧边追问\n"
            "/assess                 查看课后评估并更新学习记忆\n"
            "/next-lesson            根据上一节课的评估开始下一节\n"
            "/due                    查看本主题到期的复习概念\n"
            "/homework               按偏好领取作业或口头复述卡\n"
            "/research <查询词>      为本课查找并保存参考资料\n"
            "/logs                   查看本课系统日志（开发者）\n"
            "/compact                手动压缩早期历史对话\n"
            "/mode <guided|self_directed|hybrid> 切换控制权模式\n"
            "/attach <file_path>     挂载本地 Tier 1 学习资料（PDF/MD/TXT）\n"
            "/help                   显示帮助\n"
            "/quit                   退出终端（会话进度已持久落盘）",
            title="Slash Commands",
            border_style="cyan",
        )
    )


def _render_memory(runtime: LearningHarnessRuntime, learner_id: str) -> None:
    state = runtime.sqlite_store.get_full_learner_state(learner_id)
    console.print(
        Panel(
            f"Learner: [bold]{state.profile.display_name}[/bold] ({state.profile.learner_id})\n"
            f"Target depth: {state.profile.target_depth} | Pace: {state.profile.pace_preference}\n"
            f"Cognitive style (L1): {state.profile.cognitive_style_summary or '(暂无提炼)'}",
            title="L1 画像与认知风格",
            border_style="blue",
        )
    )
    ks_table = Table(title="知识状态与学习证据")
    ks_table.add_column("Concept")
    ks_table.add_column("Status")
    ks_table.add_column("SOLO")
    ks_table.add_column("Evidence Count")
    for ks in state.knowledge_states.values():
        ks_table.add_row(ks.concept_name, ks.status, str(ks.solo_level), str(len(ks.evidence_ids)))
    console.print(ks_table)

    if state.proposition_graph.propositions:
        prop_lines = "\n".join(
            f"- [{p.domain_tag}] {p.statement}" for p in state.proposition_graph.propositions[-8:]
        )
        console.print(Panel(prop_lines, title="L3 命题图谱", border_style="green"))

    ins_table = Table(title="L4 用户理解 Insights（完全透明可编辑）")
    ins_table.add_column("ID")
    ins_table.add_column("Category")
    ins_table.add_column("Summary")
    ins_table.add_column("Evidence Quote")
    for ins in state.user_insights:
        ins_table.add_row(ins.insight_id, ins.category, ins.summary, ins.evidence_quote[:48])
    console.print(ins_table)


def _attach_session_file(runtime: LearningHarnessRuntime, session: SessionState, file_path: str) -> None:
    workspace = CourseWorkspace(runtime, session.learner_id)
    doc = workspace.attach_material(session.session_id, lambda: runtime.grounding.ingest_file(file_path))
    console.print(f"[green]已挂载 Tier 1 文档 {doc.title} ({doc.doc_id})[/green]")


async def _run_interactive_chat(
    *,
    session_id: str | None,
    learner_id: str,
    topic: str,
    scenario: ScenarioType,
    target_depth: TargetDepth | None,
    control_mode: ControlMode | None,
    file_path: str | None,
    force_fake: bool,
    practice_mode: bool = False,
    source_session_id: str | None = None,
) -> None:
    runtime = LearningHarnessRuntime(force_fake=force_fake)
    runtime.jobs.reconcile_pending_jobs()
    if session_id:
        session, blueprint = runtime.get_session(session_id)
        if practice_mode and session.kind != "practice":
            raise LessonProgressError("这是授课会话。请用 --from-session 从它开启练习。")
        if file_path:
            _attach_session_file(runtime, session, file_path)
        console.print(f"[cyan]已恢复持久会话：{session.session_id} | 主题：{blueprint.topic}[/cyan]")
        recent = CourseWorkspace(runtime, session.learner_id).view(session.session_id)["messages"]
        for msg in recent[-4:]:
            speaker = msg.get("speaker") or {"user": "你", "assistant": "老师", "system": "课堂"}[msg["role"]]
            console.print(f"{speaker}：{msg['content'][:140]}", markup=False)
    elif practice_mode:
        session, blueprint, problem = await runtime.create_practice_session(
            source_session_id=source_session_id, topic=topic, learner_id=learner_id,
        )
        console.print(f"变式练习 · {session.session_id}\n{problem['prompt']}", markup=False)
    else:
        doc_ids: list[str] = []
        if file_path:
            doc = runtime.grounding.ingest_file(file_path)
            doc_ids.append(doc.doc_id)
            console.print(f"[green]已挂载 Tier 1 资料：{doc.title} ({len(doc.chunks)} 段)[/green]")
        session, blueprint = await runtime.create_session(
            topic=topic,
            learner_id=learner_id,
            scenario=scenario,
            target_depth=target_depth,
            control_mode=control_mode,
            source_doc_ids=doc_ids,
        )
        console.print(
            Panel(
                f"Session ID: [bold]{session.session_id}[/bold]\n"
                f"主题：{sanitize_user_text(blueprint.topic)}（{len(blueprint.stages)} 个环节）\n"
                f"学习目标：{sanitize_user_text(blueprint.contract.verification_rule)}",
                title="Learning Harness Ready",
                border_style="green",
            )
        )

    _print_help()
    current_sid = session.session_id

    while True:
        try:
            user_input = await asyncio.to_thread(input, f"\n[{current_sid}] > ")
        except (EOFError, KeyboardInterrupt):
            console.print("\n[yellow]已保存会话状态，下次可用 --resume 接续。[/yellow]")
            break

        text = user_input.strip()
        if not text:
            continue

        if text == "/quit":
            console.print("[yellow]已退出，会话已持久化。[/yellow]")
            break
        if text == "/help":
            _print_help()
            continue
        if text == "/sessions":
            tbl = Table(title="Persistent Sessions")
            tbl.add_column("Session ID")
            tbl.add_column("Topic")
            tbl.add_column("Stage")
            tbl.add_column("Turns")
            for s in runtime.sqlite_store.list_sessions():
                tbl.add_row(s.session_id, sanitize_user_text(s.topic), str(s.current_stage_index + 1), str(s.turn_count))
            console.print(tbl)
            continue
        if text.startswith("/resume "):
            target_sid = text.split(maxsplit=1)[1].strip()
            try:
                session, blueprint = runtime.get_session(target_sid)
                current_sid = session.session_id
                console.print(f"[cyan]已切换至会话 {current_sid}: {blueprint.topic}[/cyan]")
            except SessionNotFoundError:
                console.print(f"[red]未找到会话 {target_sid}[/red]")
            continue
        if text == "/next-lesson":
            try:
                session, blueprint, plan = await runtime.create_next_lesson(current_sid)
                current_sid = session.session_id
                console.print(f"第 {blueprint.lesson_index} 节 · {plan.topic} ({current_sid})", markup=False)
                for change in blueprint.adaptation_diff:
                    console.print("· " + sanitize_user_text(change), markup=False)
            except (LessonProgressError, CoursePlanExhaustedError, BlueprintCompilationError) as exc:
                console.print(str(exc), markup=False)
            continue
        if text == "/due":
            session, _ = runtime.get_session(current_sid)
            reviews = runtime.sqlite_store.list_due_reviews(session.learner_id, topic=session.topic)
            if not reviews:
                console.print("本主题暂时没有到期的复习项。")
            for concept in reviews:
                console.print(f"· {concept.concept_name}（上次间隔 {concept.interval_days} 天）", markup=False)
            continue
        if text == "/homework":
            try:
                pack = await runtime.generate_homework_pack(current_sid)
                if pack["oral"]:
                    console.print(pack["oral"]["prompt"], markup=False)
                    for item in pack["oral"]["feynman_card"]:
                        console.print(f'· {item["label"]}：{item["prompt"]}', markup=False)
                elif pack["quick"]:
                    for version in ("quick", "deep"):
                        track = pack[version]
                        console.print(f'{track["duration_minutes"]} 分钟版', style="bold")
                        for number, item in enumerate(track["problems"], 1):
                            console.print(f'{number}. {item["prompt"]}', markup=False)
                else:
                    console.print("按当前偏好，本课不留书面作业。")
            except (LessonProgressError, PracticeProtocolError, ProviderConfigError) as exc:
                console.print(str(exc), markup=False)
            continue
        if text == "/logs":
            s, _ = runtime.get_session(current_sid)
            log = CourseWorkspace(runtime, s.learner_id).system_log(current_sid)
            console.print("\n".join(log.splitlines()[-120:]), markup=False, highlight=False)
            continue
        if text == "/research" or text.startswith("/research "):
            query = text[len("/research"):].strip()
            if not query:
                console.print("用法：/research <要查证的问题>")
                continue
            s, _ = runtime.get_session(current_sid)
            try:
                dossier = await runtime.research_for_course(current_sid, query, s.topic)
                console.print("已加入本课的参考资料：")
                for source in dossier.sources:
                    kind = "论文摘要" if source.source_kind in {"arxiv", "openalex"} else "网页参考"
                    console.print(f"· {source.title}（{kind}，{source.published_at or '发布日期未知'}）\n  {source.url}",
                                  markup=False)
            except ResearchUnavailableError as exc:
                console.print(str(exc), markup=False)
            continue
        if text == "/status":
            s, bp = runtime.get_session(current_sid)
            usage = runtime.sqlite_store.get_session_usage_summary(current_sid)
            console.print(
                Panel(
                    f"Topic: {bp.topic}\n"
                    f"Mode: {s.control_mode} | Stage [{s.current_stage_index + 1}/{len(bp.stages)}]: {sanitize_user_text(bp.stages[s.current_stage_index].title)}\n"
                    f"Hint level: {s.hint_level} | Failures: {s.consecutive_failures}\n"
                    f"Tokens: {usage['total_tokens']} ({usage['call_count']} calls)\n"
                    f"其中历史压缩：{usage['compaction']['total_tokens']} tokens，"
                    f"估算 ${usage['compaction']['estimated_cost_usd']:.6f}",
                    title="Session Status",
                )
            )
            continue
        if text == "/memory":
            s, _ = runtime.get_session(current_sid)
            _render_memory(runtime, s.learner_id)
            continue
        if text.startswith("/memory-edit "):
            parts = text.split(maxsplit=2)
            if len(parts) < 3:
                console.print("[red]用法: /memory-edit <insight_id> <new_summary>[/red]")
                continue
            s, _ = runtime.get_session(current_sid)
            updated = runtime.sqlite_store.update_user_insight(s.learner_id, parts[1], summary=parts[2])
            console.print("[green]已更新记忆条目。[/green]" if updated else "[red]未找到条目。[/red]")
            continue
        if text.startswith("/memory-del "):
            iid = text.split(maxsplit=1)[1].strip()
            s, _ = runtime.get_session(current_sid)
            ok = runtime.sqlite_store.delete_user_insight(s.learner_id, iid)
            console.print("[green]已删除记忆条目。[/green]" if ok else "[red]未找到条目。[/red]")
            continue
        if text.startswith("/side "):
            q = text.split(maxsplit=1)[1].strip()
            try:
                ex = await runtime.ask_side_question(current_sid, q)
                console.print(Panel(sanitize_user_text(ex.answer), title="侧边答疑", border_style="magenta"))
            except LessonProgressError as exc:
                console.print(str(exc), markup=False)
            continue
        if text == "/assess":
            try:
                j_a, j_m = await runtime.run_assessment_and_memory(current_sid)
            except LessonProgressError as exc:
                console.print(str(exc), markup=False)
                continue
            res_a = await runtime.jobs.await_job(j_a.job_id)
            res_m = await runtime.jobs.await_job(j_m.job_id)
            if res_a and res_a.status == "completed":
                reports = runtime.sqlite_store.list_assessment_reports(current_sid)
                report = next(r for r in reports if r.report_id == res_a.result["report_id"])
                console.print(Panel(sanitize_user_text(report.summary), title="课后评估"))
            else:
                console.print("评估未完成。")
            console.print("学习记忆已更新。" if res_m and res_m.status == "completed" else "学习记忆未更新。")
            continue
        if text == "/compact":
            try:
                cid = await runtime.force_compact(current_sid)
            except (SessionBusyError, ProviderConfigError) as exc:
                console.print(str(exc), markup=False)
                continue
            console.print(f"[green]压缩完成：{cid}[/green]" if cid else
                          "[yellow]历史较短或未生成完整摘要，保留原上下文。[/yellow]")
            continue
        if text.startswith("/mode "):
            mode_val = text.split(maxsplit=1)[1].strip()
            if mode_val not in ("guided", "self_directed", "hybrid"):
                console.print("[red]模式必须是 guided | self_directed | hybrid[/red]")
                continue
            s = runtime.update_control_mode(current_sid, mode_val)  # type: ignore[arg-type]
            console.print(f"[green]控制权已切换为：{s.control_mode}[/green]")
            continue
        if text.startswith("/attach "):
            fpath = text.split(maxsplit=1)[1].strip()
            try:
                _attach_session_file(runtime, session, fpath)
            except (SensitivePathError, FileNotFoundError) as exc:
                console.print(f"[red]{exc}[/red]")
            continue

        # Regular tutoring turn
        last_seq = runtime.jsonl_store.next_event_seq(current_sid) - 1
        await runtime.submit_turn(current_sid, text)
        console.print("[bold cyan]老师：[/bold cyan] ", end="")
        node_labels: dict[str, str] = {}
        async for ev in runtime.subscribe_stream(current_sid, after_seq=last_seq):
            if ev.type == "text_message_content":
                console.print(ev.payload.get("delta", ""), end="", markup=False)
            elif artifact := classroom_artifact(ev, node_labels):
                console.print(f"\n{artifact}\n", markup=False)
            elif ev.type == "stage_change":
                console.print(
                    f"\n[green][阶段推进 -> {ev.payload.get('stage_title')}][/green]\n",
                    end="",
                )
            elif ev.type == "run_error":
                console.print(f"\n[red]Error: {ev.payload.get('error')}[/red]")
        console.print()


@app.command()
def chat(
    session: Optional[str] = typer.Option(None, "--session", "--resume", help="Resume an existing session ID"),
    learner: str = typer.Option("default_learner", "--learner", help="Learner ID for 4-layer memory"),
    topic: str = typer.Option("Transformer Self-Attention 论文深读", "--topic", help="Lesson topic"),
    scenario: str = typer.Option("paper", "--scenario", help="exam | skill | paper | general"),
    depth: Optional[str] = typer.Option(None, "--depth", help="overview | apply | mastery (default: learner profile)"),
    mode: Optional[str] = typer.Option(None, "--mode", help="guided | self_directed | hybrid (default: learner profile)"),
    file: Optional[str] = typer.Option(None, "--file", help="Optional Tier 1 source file (.pdf/.md/.txt)"),
    fake: bool = typer.Option(False, "--fake", help="Run with offline FakeLLMProvider (no API key required)"),
) -> None:
    """Start or resume a durable 1-on-1 tutoring conversation in the terminal."""
    try:
        asyncio.run(
            _run_interactive_chat(
                session_id=session,
                learner_id=learner,
                topic=topic,
                scenario=scenario,  # type: ignore[arg-type]
                target_depth=depth,  # type: ignore[arg-type]
                control_mode=mode,  # type: ignore[arg-type]
                file_path=file,
                force_fake=fake,
            )
        )
    except ProviderConfigError as exc:
        console.print(f"[red]{exc}[/red]")
        raise typer.Exit(code=1)


@app.command()
def practice(
    topic: str = typer.Option("", "--topic", help="要练习的主题"),
    source_session: Optional[str] = typer.Option(None, "--from-session", help="沿用指定课堂的学习材料和目标"),
    session: Optional[str] = typer.Option(None, "--resume", help="恢复尚未做完的练习"),
    learner: str = typer.Option("default_learner", "--learner"),
    fake: bool = typer.Option(False, "--fake"),
) -> None:
    """进入逐题作答、按评语修订、结题后看解析的练习会话。"""
    if not (topic or source_session or session):
        topic = typer.prompt("想练习什么主题？")
    try:
        asyncio.run(_run_interactive_chat(
            session_id=session, learner_id=learner, topic=topic, scenario="skill", target_depth="apply",
            control_mode="guided", file_path=None, force_fake=fake, practice_mode=True, source_session_id=source_session,
        ))
    except (LessonProgressError, SessionNotFoundError, PracticeProtocolError, ProviderConfigError) as exc:
        console.print(str(exc), markup=False)
        raise typer.Exit(code=1)


@app.command()
def serve(
    host: str = typer.Option("127.0.0.1", "--host"),
    port: int = typer.Option(8000, "--port"),
    fake: bool = typer.Option(False, "--fake", help="Use FakeLLMProvider"),
) -> None:
    """Launch FastAPI AG-UI SSE server."""
    import uvicorn

    from ..api.app import create_app

    fastapi_app = create_app(force_fake=fake)
    uvicorn.run(fastapi_app, host=host, port=port)


@app.command()
def desktop(
    fake: bool = typer.Option(False, "--fake", help="使用离线教学模型，无需 API 密钥"),
) -> None:
    """在桌面窗口打开学习工作台。"""
    from .webview_desktop import run_webview_desktop

    run_webview_desktop(LearningHarnessRuntime(force_fake=fake))


@app.command("export-schemas")
def export_schemas_cmd(
    output_dir: Optional[Path] = typer.Option(None, "--output-dir"),
) -> None:
    """Export all 4 core JSON Schema contracts into schemas/."""
    written = export_all_schemas(output_dir)
    for p in written:
        console.print(f"[green]Exported:[/green] {p}")


@app.command("mock-demo")
def mock_demo(
    fast: bool = typer.Option(False, "--fast", help="Skip streaming delay"),
) -> None:
    """Replay the canonical Paper Deep-Read AG-UI event stream locally."""

    async def _run() -> None:
        async for ev in stream_mock_paper_events(delay_sec=0.0 if fast else 0.05):
            if ev.type == "text_message_content":
                console.print(ev.payload.get("delta", ""), end="", markup=False)
            elif ev.type in ("stage_change", "source_highlight", "whiteboard_patch", "interaction_card", "evidence_logged"):
                console.print(f"\n[cyan][{ev.type}][/cyan] {ev.payload}")
        console.print("\n[green]Mock demo completed.[/green]")

    asyncio.run(_run())


if __name__ == "__main__":
    app()
