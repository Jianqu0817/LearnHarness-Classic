"""Deprecated Tk workspace, retained for the packaged launcher's --legacy-tk option.

The supported desktop entry point uses webview_desktop.py.
"""

from __future__ import annotations

import asyncio
import ctypes
import queue
import re
import sys
import threading
import tkinter as tk
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from tkinter import filedialog, font, messagebox, ttk
from typing import Any


PAPER = "#F9F8F3"
WHITE = "#FFFDF8"
RULE = "#DEDCD1"
INK = "#233831"
MUTED = "#54655D"
ACCENT = "#245F4C"
GREEN_LIGHT = "#E8EFE6"
SIDEBAR = "#182D27"
SIDEBAR_SUBTLE = "#B1C5B8"
SIDEBAR_ACTIVE = "#2C4D40"
SIDEBAR_INK = "#F2F5ED"
ERROR = "#A13D29"

PHASE_NAMES = {"intake": "课前访谈", "ready": "可以备课", "lesson": "课堂"}
BUSY_COPY = {
    "send": "正在回复…",
    "attach": "正在导入资料…",
    "prepare": "正在备课…",
    "assess": "正在评估…",
    "memory": "正在读取学习记忆…",
}


@dataclass
class _Operation:
    kind: str
    text: str = ""
    history_size: int = 0
    stream: list[str] = field(default_factory=list)


@dataclass
class _Result:
    kind: str
    origin: str | None
    target: str | None
    courses: list[dict[str, Any]] | None = None
    snapshot: dict[str, Any] | None = None
    detail: str = ""
    error: str = ""


def _course_time(course: dict[str, Any]) -> datetime:
    value = course.get("updated_at")
    if not value:
        return datetime.min.replace(tzinfo=timezone.utc)
    parsed = datetime.fromisoformat(value)
    return parsed.astimezone() if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc).astimezone()


class _Desktop:
    def __init__(self, root: tk.Tk, workspace: Any) -> None:
        self.root = root
        self.workspace = workspace
        self.courses: list[dict[str, Any]] = []
        self.views: dict[str, dict[str, Any]] = {}
        self.selected: str | None = None
        self.drafts: dict[str, str] = {}
        self.pending: dict[str, _Operation] = {}
        self.errors: dict[str, str] = {}
        self.assessments: dict[str, str] = {}
        self.rows: dict[str, tk.Frame] = {}
        self.loading = False
        self.creating = False
        self.closing = False
        self.library_error = ""
        self.started = False
        self.events: queue.SimpleQueue[tuple[str, Any]] = queue.SimpleQueue()
        self.loop = asyncio.new_event_loop()
        self.worker = threading.Thread(target=self._run_worker, name="desktop-workspace", daemon=True)

        self.scale = float(root.tk.call("tk", "scaling")) * 72 / 96
        family = "Microsoft YaHei UI" if "Microsoft YaHei UI" in font.families(root) else font.nametofont("TkDefaultFont").actual("family")
        self.font = lambda size, weight="normal": (family, size, weight)
        self.body_font = self.font(12)
        self.small_font = self.font(10)
        self.heading_font = font.Font(root, family=family, size=23, weight="bold")
        self._build()
        self.worker.start()
        self._load_library()
        self.root.after(32, self._poll)

    def _px(self, units: int) -> int:
        return max(1, round(units * self.scale))

    def _build(self) -> None:
        self.root.title("学习工作台")
        self.root.configure(bg=PAPER)
        width = min(self._px(1160), int(self.root.winfo_screenwidth() * .95))
        height = min(self._px(760), int(self.root.winfo_screenheight() * .89))
        self.root.geometry(f"{width}x{height}")
        self.root.minsize(min(width, self._px(670)), min(height, self._px(465)))
        self.root.protocol("WM_DELETE_WINDOW", self._close)
        self.root.bind("<Control-n>", lambda _event: self._new())
        self.root.grid_rowconfigure(0, weight=1)
        self.root.grid_columnconfigure(1, weight=1)
        self._style_scrollbars()
        self._build_sidebar()
        self._build_main()
        self.root.bind("<Configure>", self._resize_sidebar)

    def _style_scrollbars(self) -> None:
        style = ttk.Style(self.root)
        style.theme_use("clam")
        for name, track, thumb in (
            ("Sidebar.Vertical.TScrollbar", SIDEBAR, "#577366"),
            ("Paper.Vertical.TScrollbar", PAPER, "#9BA99B"),
        ):
            style.layout(name, [("Vertical.Scrollbar.trough", {
                "sticky": "ns", "children": [("Vertical.Scrollbar.thumb", {"expand": "1", "sticky": "nswe"})],
            })])
            style.configure(name, troughcolor=track, background=thumb, bordercolor=track,
                            lightcolor=thumb, darkcolor=thumb, gripcount=0, width=self._px(7))
            style.map(name, background=[("active", thumb), ("pressed", thumb)])
  
    def _resize_sidebar(self, event: tk.Event) -> None:
        if event.widget is not self.root:
            return
        width = min(self._px(272), max(self._px(185), event.width // 4))
        self.sidebar.configure(width=width)
        for row in self.rows.values():
            row.winfo_children()[0].configure(wraplength=width - self._px(46))


    def _button(
        self, parent: tk.Misc, label: str, command: Any, *, kind: str = "plain", **options: Any,
    ) -> tk.Button:
        colors = {
            "plain": (PAPER, ACCENT, GREEN_LIGHT, MUTED),
            "primary": (ACCENT, "#FFFFFF", "#194B3B", "#BBD0C7"),
            "new": ("#DCEBD8", SIDEBAR, "#C3DBC1", "#577566"),
        }
        background, foreground, active, disabled = colors[kind]
        return tk.Button(
            parent, text=label, command=command, font=self.font(11, "bold"),
            bg=background, fg=foreground, activebackground=active, activeforeground=foreground,
            disabledforeground=disabled, relief="flat", borderwidth=0, cursor="hand2",
            padx=self._px(15), pady=self._px(7), highlightthickness=self._px(1),
            highlightbackground=background, highlightcolor=INK if kind == "new" else ACCENT,
            **options,
        )

    def _build_sidebar(self) -> None:
        sidebar = self.sidebar = tk.Frame(self.root, bg=SIDEBAR, width=self._px(272))
        sidebar.grid(row=0, column=0, sticky="nsew")
        sidebar.grid_propagate(False)
        sidebar.grid_rowconfigure(2, weight=1)
        sidebar.grid_columnconfigure(0, weight=1)

        brand = tk.Frame(sidebar, bg=SIDEBAR)
        brand.grid(row=0, column=0, sticky="ew", padx=self._px(17), pady=(self._px(22), self._px(21)))
        mark = tk.Canvas(brand, bg=SIDEBAR_ACTIVE, width=self._px(39), height=self._px(39), highlightthickness=0)
        mark.pack(side="left", padx=(0, self._px(12)))
        mark.create_line(*(self._px(n) for n in (10, 27, 10, 15, 15, 11, 20, 14, 25, 11, 30, 15, 30, 27, 25, 23, 20, 26, 15, 23, 10, 27)),
                         fill="#DCEBD8", width=self._px(2), joinstyle="round")
        mark.create_line(self._px(20), self._px(14), self._px(20), self._px(26),
                         fill="#DCEBD8", width=self._px(1))
        tk.Label(brand, text="学习工作台", font=self.font(13, "bold"),
                 fg=SIDEBAR_INK, bg=SIDEBAR).pack(side="left")

        self.new_button = self._button(sidebar, "＋   新课程", self._new, kind="new")
        self.new_button.grid(row=1, column=0, sticky="ew", padx=self._px(18), pady=(0, self._px(22)))

        course_area = tk.Frame(sidebar, bg=SIDEBAR)
        course_area.grid(row=2, column=0, sticky="nsew", padx=(self._px(11), self._px(6)))
        self.course_canvas = tk.Canvas(course_area, bg=SIDEBAR, highlightthickness=0, width=1)
        scrollbar = ttk.Scrollbar(course_area, command=self.course_canvas.yview, style="Sidebar.Vertical.TScrollbar")
        self.course_canvas.configure(yscrollcommand=scrollbar.set)
        scrollbar.pack(side="right", fill="y")
        self.course_canvas.pack(side="left", fill="both", expand=True)
        self.course_list = tk.Frame(self.course_canvas, bg=SIDEBAR, takefocus=False)
        panel = self.course_canvas.create_window(0, 0, window=self.course_list, anchor="nw")
        self.course_canvas.bind("<Configure>", lambda event: self.course_canvas.itemconfigure(panel, width=event.width))
        self.course_list.bind("<Configure>", lambda _event: self.course_canvas.configure(
            scrollregion=self.course_canvas.bbox("all")))
        self._bind_course_scroll(self.course_canvas)
        self._bind_course_scroll(self.course_list)

        footer = tk.Frame(sidebar, bg=SIDEBAR)
        footer.grid(row=3, column=0, sticky="ew", padx=self._px(20), pady=(self._px(8), self._px(19)))
        tk.Frame(footer, height=self._px(1), bg=SIDEBAR_ACTIVE).pack(fill="x", pady=(0, self._px(11)))
        tk.Label(footer, text="课程进度保存在本机", font=self.small_font, fg=SIDEBAR_SUBTLE, bg=SIDEBAR).pack(anchor="w")

    def _build_main(self) -> None:
        main = tk.Frame(self.root, bg=PAPER)
        main.grid(row=0, column=1, sticky="nsew")
        main.grid_rowconfigure(1, weight=1)
        main.grid_columnconfigure(0, weight=1)

        self.header = tk.Frame(main, bg=PAPER)
        self.header.grid(row=0, column=0, sticky="ew", padx=self._px(24), pady=(self._px(18), 0))
        self.header.grid_columnconfigure(0, weight=1)
        self.eyebrow = tk.Label(self.header, fg=ACCENT, bg=PAPER, font=self.font(10, "bold"), anchor="w")
        self.eyebrow.grid(row=0, column=0, sticky="w")
        self.title = tk.Label(self.header, fg=INK, bg=PAPER, font=self.heading_font, justify="left", anchor="w")
        self.title.grid(row=1, column=0, sticky="ew", pady=(self._px(3), self._px(7)))
        self.header.bind("<Configure>", self._wrap_header)

        self.progress = tk.Frame(self.header, bg=PAPER)
        self.progress.grid(row=2, column=0, sticky="ew")
        self.progress.grid_columnconfigure(0, weight=1)
        self.phase_info = tk.Label(self.progress, fg=MUTED, bg=PAPER, font=self.small_font,
                                   anchor="w", justify="left")
        self.phase_info.grid(row=0, column=0, sticky="ew", pady=(0, self._px(6)))
        self.stage_bar = tk.Canvas(self.progress, height=self._px(4), bg=RULE, highlightthickness=0)
        self.stage_bar.grid(row=1, column=0, sticky="ew", pady=(0, self._px(9)))
        self.stage_bar.bind("<Configure>", lambda _event: self._paint_stages())
        tk.Frame(self.header, height=self._px(1), bg=RULE).grid(row=3, column=0, sticky="ew")

        self.transcript_panel = tk.Frame(main, bg=PAPER)
        self.transcript_panel.grid(row=1, column=0, sticky="nsew", padx=(self._px(24), self._px(15)))
        self.transcript_panel.grid_rowconfigure(0, weight=1)
        self.transcript_panel.grid_columnconfigure(0, weight=1)
        self.transcript = tk.Text(
            self.transcript_panel, wrap="word", state="disabled", relief="flat", borderwidth=0,
            highlightthickness=0, bg=PAPER, fg=INK, selectbackground="#D2E5D8", selectforeground=INK,
            font=self.body_font, padx=self._px(1), pady=self._px(10), cursor="xterm",
        )
        transcript_scrollbar = ttk.Scrollbar(self.transcript_panel, command=self.transcript.yview,
                                             style="Paper.Vertical.TScrollbar")
        transcript_scrollbar.grid(row=0, column=1, sticky="ns")
        self.transcript.grid(row=0, column=0, sticky="nsew")
        self.transcript.configure(yscrollcommand=transcript_scrollbar.set)
        self._transcript_tags()

        self.welcome = tk.Frame(main, bg=PAPER)
        self.welcome.grid(row=1, column=0, sticky="nsew", padx=self._px(25))
        pad = tk.Frame(self.welcome, bg=PAPER)
        pad.place(relx=0, rely=.36, anchor="w", relwidth=1)
        self.welcome_title = tk.Label(
            pad, text="从一个想学的问题开始", font=self.font(22, "bold"), fg=INK, bg=PAPER,
            anchor="w", justify="left",
        )
        self.welcome_title.pack(fill="x")
        self.welcome_subtitle = tk.Label(
            pad, font=self.body_font, fg=MUTED, bg=PAPER, anchor="w", justify="left",
        )
        self.welcome_subtitle.pack(fill="x", pady=(self._px(12), self._px(20)))
        pad.bind("<Configure>", lambda event: self.welcome_subtitle.configure(wraplength=event.width))
        self.welcome_action = self._button(pad, "新课程", self._new, kind="primary")
        self.welcome_action.pack(anchor="w")

        self.composer = tk.Frame(main, bg=PAPER)
        self.composer.grid(row=2, column=0, sticky="ew", padx=self._px(24), pady=(0, self._px(14)))
        self.composer.grid_columnconfigure(0, weight=1)
        self.ready_panel = tk.Frame(self.composer, bg=GREEN_LIGHT, padx=self._px(13), pady=self._px(8))
        self.ready_panel.grid(row=0, column=0, sticky="ew", pady=(0, self._px(9)))
        self.ready_panel.grid_columnconfigure(0, weight=1)
        self.ready_text = tk.Label(
            self.ready_panel, text="访谈已就绪，可继续补充或修改目标。", font=self.small_font,
            fg=INK, bg=GREEN_LIGHT, anchor="w", justify="left",
        )
        self.ready_text.grid(row=0, column=0, sticky="ew")
        self.ready_text.bind("<Configure>", lambda event: self.ready_text.configure(wraplength=event.width))
        self.prepare_button = self._button(self.ready_panel, "开始备课", self._prepare, kind="primary")
        self.prepare_button.grid(row=0, column=1, padx=(self._px(10), 0))

        self.composer_tools = tk.Frame(self.composer, bg=PAPER)
        self.composer_tools.grid(row=1, column=0, sticky="ew")
        self.attach_button = self._button(self.composer_tools, "添加资料", self._attach)
        self.attach_button.pack(side="left", pady=(0, self._px(5)))
        self.memory_button = self._button(self.composer_tools, "学习记忆", self._memory)
        self.memory_button.pack(side="right", pady=(0, self._px(5)))
        self.assess_button = self._button(self.composer_tools, "课后评估", self._assess)
        self.assess_button.pack(side="right", padx=self._px(5), pady=(0, self._px(5)))
        self.result_button = self._button(self.composer_tools, "评估结果", self._show_assessment)
        self.result_button.pack(side="right", pady=(0, self._px(5)))

        self.materials = tk.Label(self.composer, bg=PAPER, fg=MUTED, font=self.small_font,
                                  anchor="w", justify="left")
        self.materials.grid(row=2, column=0, sticky="ew", pady=(0, self._px(5)))
        self.materials.bind("<Configure>", lambda event: self.materials.configure(wraplength=event.width))
        input_shell = tk.Frame(
            self.composer, bg=WHITE, highlightbackground=RULE,
            highlightcolor=ACCENT, highlightthickness=self._px(1),
        )
        input_shell.grid(row=3, column=0, sticky="ew")
        input_shell.grid_columnconfigure(0, weight=1)
        self.input = tk.Text(
            input_shell, height=2, width=1, font=self.body_font, wrap="word", undo=True,
            fg=INK, bg=WHITE, insertbackground=INK, selectbackground="#D2E5D8",
            relief="flat", borderwidth=0, highlightthickness=0,
            padx=self._px(12), pady=self._px(8),
        )
        self.input.grid(row=0, column=0, sticky="ew")
        self.input.bind("<Control-Return>", self._submit_input)
        self.input.bind("<<Modified>>", self._input_changed)
        self.input.bind("<FocusIn>", lambda _event: input_shell.configure(highlightbackground=ACCENT))
        self.input.bind("<FocusOut>", lambda _event: input_shell.configure(highlightbackground=RULE))
        self.send_button = self._button(input_shell, "发送", self._submit_input, kind="primary")
        self.send_button.grid(row=0, column=1, sticky="se", padx=self._px(9), pady=self._px(8))

        self.status = tk.Label(
            self.composer, fg=MUTED, bg=PAPER, font=self.small_font, anchor="w", justify="left",
        )
        self.status.grid(row=4, column=0, sticky="ew", pady=(self._px(5), 0))
        self.status.bind("<Configure>", lambda event: self.status.configure(wraplength=event.width))

    def _transcript_tags(self) -> None:
        margin = self._px(13)
        self.transcript.tag_configure(
            "speaker", font=self.font(10, "bold"), spacing1=self._px(10), spacing3=self._px(3),
            lmargin1=margin, lmargin2=margin, rmargin=margin,
        )
        self.transcript.tag_configure(
            "body", font=self.body_font, spacing2=self._px(3), spacing3=self._px(2),
            lmargin1=margin, lmargin2=margin, rmargin=margin,
        )
        self.transcript.tag_configure("user", foreground=ACCENT)
        self.transcript.tag_configure("assistant", foreground=INK)
        self.transcript.tag_configure("system", foreground=MUTED)
        self.transcript.tag_configure("lead", font=self.font(16, "bold"), foreground=INK)
        self.transcript.tag_configure("note", font=self.body_font, foreground=MUTED)
        self.transcript.tag_configure("bold", font=self.font(12, "bold"))

    def _run_worker(self) -> None:
        asyncio.set_event_loop(self.loop)
        self.loop.run_forever()
        remaining = asyncio.all_tasks(self.loop)
        for task in remaining:
            task.cancel()
        if remaining:
            self.loop.run_until_complete(asyncio.gather(*remaining, return_exceptions=True))
        self.loop.close()

    def _load_library(self) -> None:
        self.loading = True
        self.library_error = ""
        self._render_main()
        self._request("library")

    def _request(self, kind: str, course_id: str | None = None, value: str = "") -> None:
        # All workspace operations share the same asyncio loop as provider and runtime background jobs.
        asyncio.run_coroutine_threadsafe(self._operate(kind, course_id, value), self.loop)

    async def _operate(self, kind: str, course_id: str | None, value: str) -> None:
        result = _Result(kind, course_id, None if kind == "new" else course_id)
        try:
            if kind == "library" and not self.started:
                self.workspace.start()
                self.started = True
            if kind == "new":
                result.target = self.workspace.new_course()
            elif kind == "send":
                await self.workspace.send(course_id, value, on_delta=lambda delta: self.events.put(("delta", (course_id, delta))))
            elif kind == "attach":
                self.workspace.attach(course_id, Path(value))
            elif kind == "prepare":
                result.target = await self.workspace.prepare(course_id)
            elif kind == "assess":
                result.detail = await self.workspace.assess(course_id)
            elif kind == "memory":
                result.detail = self.workspace.memory(course_id)
        except Exception as exc:
            result.error = str(exc) or exc.__class__.__name__

        try:
            if kind not in ("view", "memory"):
                result.courses = self.workspace.list_courses()
            if result.target is not None:
                result.snapshot = self.workspace.view(result.target)
        except Exception as exc:
            if not result.error:
                result.error = str(exc) or exc.__class__.__name__
        self.events.put(("result", result))

    def _poll(self) -> None:
        deltas: dict[str, list[str]] = {}
        while True:
            try:
                kind, payload = self.events.get_nowait()
            except queue.Empty:
                break
            if kind == "delta":
                course_id, delta = payload
                deltas.setdefault(course_id, []).append(delta)
            else:
                self._show_deltas(deltas)
                deltas.clear()
                self._finish(payload)
        self._show_deltas(deltas)
        self.root.after(32, self._poll)

    def _show_deltas(self, deltas: dict[str, list[str]]) -> None:
        for course_id, chunks in deltas.items():
            operation = self.pending.get(course_id)
            if operation is None:
                continue
            starts_stream = not operation.stream
            operation.stream.extend(chunks)
            if course_id == self.selected:
                near_end = self.transcript.yview()[1] >= .99
                self.transcript.configure(state="normal")
                if starts_stream:
                    self._speaker("assistant", streamed=True)
                self.transcript.insert("end", "".join(chunks), ("body", "assistant"))
                self.transcript.configure(state="disabled")
                if near_end:
                    self.transcript.see("end-1c")

    def _finish(self, result: _Result) -> None:
        operation = self.pending.pop(result.origin, None) if result.kind in BUSY_COPY else None
        if result.courses is not None:
            self.courses = result.courses
        if result.snapshot is not None:
            self.views[result.target] = result.snapshot
        if result.kind == "library":
            self.loading = False
            self.library_error = result.error
        elif result.kind == "new":
            self.creating = False
            if result.error:
                if not self.selected:
                    self.library_error = result.error
                else:
                    messagebox.showerror("新课程未创建", result.error, parent=self.root)
            elif result.target and self.selected == result.origin:
                self._select(result.target, focus=True, fetch=False)
        elif result.kind == "prepare" and not result.error and result.target != result.origin:
            if self.selected == result.origin:
                self._select(result.target, focus=True, fetch=False)
        elif result.kind in ("assess", "memory") and not result.error:
            if result.kind == "assess":
                self.assessments[result.origin] = result.detail
            if self.selected == result.origin:
                self._show_detail("课后评估" if result.kind == "assess" else "学习记忆", result.detail)

        if result.error and result.origin is not None and result.kind != "new":
            prefix = {
                "send": "回复失败", "view": "课程未能打开", "attach": "资料未能导入",
                "prepare": "备课失败", "assess": "评估失败", "memory": "无法读取学习记忆",
            }.get(result.kind, "操作失败")
            self.errors[result.origin] = f"{prefix}：{result.error}"
            if result.kind == "send" and operation is not None:
                messages = self.views.get(result.origin, {}).get("messages", [])
                if not any(
                    msg["role"] == "user" and msg["content"] == operation.text
                    for msg in messages[operation.history_size:]
                ):
                    self.drafts[result.origin] = operation.text
                    if self.selected == result.origin:
                        self._replace_input(operation.text)

        if result.courses is not None or operation is not None:
            self._render_sidebar()
            if result.kind in ("new", "prepare") and self.selected == result.target:
                self._reveal_selected()
        if self.selected is None or self.selected in (result.origin, result.target):
            self._render_main(scroll_end=result.kind in ("view", "send", "new", "prepare"))
            if result.kind == "prepare" and not result.error and self.selected == result.target:
                self.prepare_button.focus_set()
        self._update_buttons()

    def _bind_course_scroll(self, widget: tk.Misc) -> None:
        widget.bind("<MouseWheel>", self._scroll_courses)
        widget.bind("<Button-4>", lambda _event: self.course_canvas.yview_scroll(-1, "units"))
        widget.bind("<Button-5>", lambda _event: self.course_canvas.yview_scroll(1, "units"))

    def _scroll_courses(self, event: tk.Event) -> str:
        self.course_canvas.yview_scroll(-1 if event.delta > 0 else 1, "units")
        return "break"

    def _render_sidebar(self) -> None:
        scroll_top = self.course_canvas.yview()[0]
        prior_focus = self.root.focus_get()
        focused_row = next((course_id for course_id, row in self.rows.items() if row == prior_focus), None)
        for widget in self.course_list.winfo_children():
            widget.destroy()
        self.rows.clear()
        sorted_courses = sorted(self.courses, key=_course_time, reverse=True)
        for heading, phase_filter in (("已备课程", ("lesson",)), ("筹备中", ("intake", "ready"))):
            courses = [course for course in sorted_courses if course["phase"] in phase_filter]
            label = tk.Label(
                self.course_list, text=f"{heading}  ·  {len(courses)}", font=self.font(10, "bold"),
                bg=SIDEBAR, fg=SIDEBAR_SUBTLE, anchor="w",
            )
            label.pack(fill="x", padx=self._px(10), pady=(self._px(4), self._px(5)))
            self._bind_course_scroll(label)
            if not courses:
                empty = tk.Label(self.course_list, text="暂无课程" if phase_filter == ("lesson",) else "暂无草稿",
                                 font=self.small_font, fg=SIDEBAR_SUBTLE, bg=SIDEBAR, anchor="w")
                empty.pack(fill="x", padx=self._px(10), pady=(0, self._px(11)))
                self._bind_course_scroll(empty)
            for course in courses:
                self._course_row(course)

        self.course_list.update_idletasks()
        self.course_canvas.yview_moveto(scroll_top)
        if focused_row in self.rows:
            self.rows[focused_row].focus_set()

    def _course_row(self, course: dict[str, Any]) -> None:
        course_id = course["id"]
        title = course["title"] or "未命名课程"
        if len(title) > 36:
            title = title[:36].rstrip() + "…"
        updated = _course_time(course)
        timestamp = updated.strftime("%m-%d %H:%M" if updated.year == datetime.now().year else "%Y-%m-%d %H:%M")
        if updated.year == 1:
            timestamp = "未更新"
        pending = self.pending.get(course_id)
        status = BUSY_COPY[pending.kind] if pending else PHASE_NAMES[course["phase"]]
        row = tk.Frame(
            self.course_list, takefocus=True, cursor="hand2",
            highlightcolor="#DCEBD8", highlightthickness=self._px(1),
            padx=self._px(9), pady=self._px(7),
        )
        row.pack(fill="x", pady=(0, self._px(4)))
        wrap = int(self.sidebar["width"]) - self._px(46)
        tk.Label(row, text=title, font=self.font(11, "bold"), justify="left", anchor="w",
                 fg=SIDEBAR_INK, wraplength=wrap).pack(fill="x")
        meta = f"{timestamp}  ·  #{course_id[-5:]}"
        if pending or course["phase"] != "lesson":
            meta += f"\n{status}"
        tk.Label(row, text=meta, font=self.font(9), justify="left", anchor="w",
                 fg=SIDEBAR_SUBTLE).pack(fill="x", pady=(self._px(3), 0))

        def activate(_event: tk.Event) -> str:
            row.focus_set()
            self._select(course_id)
            return "break"

        for widget in (row, *row.winfo_children()):
            widget.bind("<Button-1>", activate)
            self._bind_course_scroll(widget)
        for key in ("<Return>", "<space>"):
            row.bind(key, activate)
        self.rows[course_id] = row
        self._paint_course_row(course_id)

    def _paint_course_row(self, course_id: str) -> None:
        row = self.rows[course_id]
        background = SIDEBAR_ACTIVE if course_id == self.selected else SIDEBAR
        row.configure(bg=background, highlightbackground=background)
        for label in row.winfo_children():
            label.configure(bg=background)

    def _reveal_selected(self) -> None:
        if self.selected not in self.rows:
            return
        row = self.rows[self.selected]
        total = self.course_list.winfo_height()
        first, last = self.course_canvas.yview()
        row_top = row.winfo_y() / total
        row_bottom = (row.winfo_y() + row.winfo_height()) / total
        if row_top < first:
            self.course_canvas.yview_moveto(row_top)
        elif row_bottom > last:
            self.course_canvas.yview_moveto(row_bottom - (last - first))

    def _select(self, course_id: str, *, focus: bool = False, fetch: bool = True) -> None:
        if self.selected == course_id and not (fetch and course_id in self.errors):
            return
        if self.selected is not None:
            self.drafts[self.selected] = self.input.get("1.0", "end-1c")
        self.selected = course_id
        self.errors.pop(course_id, None)
        self._replace_input(self.drafts.get(course_id, ""))
        for row_id in self.rows:
            self._paint_course_row(row_id)
        self._render_main(scroll_end=True)
        if focus:
            self.input.focus_set()
        if fetch and course_id not in self.pending:
            self._request("view", course_id)

    def _render_main(self, *, scroll_end: bool = False) -> None:
        snapshot = self.views.get(self.selected)
        if not snapshot:
            self.progress.grid_remove()
            self.transcript_panel.grid_remove()
            self.composer.grid_remove()
            self.welcome.grid()
            self.eyebrow.configure(text="课程库")
            self.title.configure(text="我的课程")
            if self.loading:
                title = "正在读取课程…"
                subtitle = " "
            elif self.selected and self.selected not in self.errors:
                title = "正在打开课程…"
                subtitle = " "
            elif self.library_error or self.selected:
                title = "暂时无法打开"
                subtitle = self.errors.get(self.selected, self.library_error)
            else:
                title = "从一个想学的问题开始"
                subtitle = "新建课程，与教研员聊聊学习目标。"
                if self.courses:
                    subtitle = "在左侧选择一门课继续学习，或新建课程，与教研员聊聊新的学习目标。"
            self.welcome_title.configure(text=title)
            self.welcome_subtitle.configure(text=subtitle)
            if self.loading or (self.selected and not self.errors.get(self.selected)):
                self.welcome_action.pack_forget()
            else:
                retry = bool(self.library_error or self.selected)
                command = (lambda: self._select(self.selected)) if self.selected else self._load_library
                self.welcome_action.configure(text="重新打开" if retry else "新课程",
                                              command=command if retry else self._new)
                self.welcome_action.pack(anchor="w")
            return

        self.welcome.grid_remove()
        self.progress.grid()
        self.transcript_panel.grid()
        self.composer.grid()
        self.eyebrow.configure(text=PHASE_NAMES[snapshot["phase"]])
        self.title.configure(text=snapshot["title"] or "未命名课程")
        stage_list = snapshot["stages"]
        if snapshot["phase"] == "lesson" and stage_list:
            stage = min(max(0, snapshot["stage_index"]), len(stage_list) - 1)
            self.phase_info.configure(text=f"第 {stage + 1} / {len(stage_list)} 环节   ·   {stage_list[stage]}")
            self.stage_bar.grid()
        else:
            self.phase_info.configure(text="学习目标  →  备课  →  上课")
            self.stage_bar.grid_remove()
        self._paint_stages()
        self._render_controls()
        self._render_transcript(snapshot, scroll_end=scroll_end)

    def _wrap_header(self, event: tk.Event) -> None:
        self.title.configure(wraplength=event.width)
        self.phase_info.configure(wraplength=event.width)

    def _paint_stages(self) -> None:
        snapshot = self.views.get(self.selected)
        stages = snapshot["stages"] if snapshot else []
        self.stage_bar.delete("all")
        if not stages:
            return
        width = self.stage_bar.winfo_width()
        part = width / len(stages)
        for index in range(len(stages)):
            end = (index + 1) * part - (self._px(4) if index + 1 < len(stages) else 0)
            color = ACCENT if index <= snapshot["stage_index"] else RULE
            self.stage_bar.create_rectangle(index * part, 0, end, self._px(4), fill=color, outline="")

    def _render_controls(self) -> None:
        snapshot = self.views[self.selected]
        is_lesson = snapshot["phase"] == "lesson"
        is_ready = snapshot["phase"] == "ready"
        if is_ready or self._awaiting_class(snapshot):
            self.ready_text.configure(text=(
                "访谈已就绪，可继续补充或修改目标。" if is_ready else "备课完成，随时可以开始第一轮课堂对话。"
            ))
            self.ready_panel.grid()
        else:
            self.ready_panel.grid_remove()
        materials = snapshot["materials"]
        if materials:
            self.materials.configure(text="课程资料  ·  " + "  /  ".join(materials))
            self.materials.grid()
        else:
            self.materials.grid_remove()

        for button in (self.result_button, self.memory_button, self.assess_button):
            button.pack_forget()
        if is_lesson:
            self.memory_button.pack(side="right", pady=(0, self._px(5)))
            self.assess_button.pack(side="right", padx=self._px(5), pady=(0, self._px(5)))
        if self.selected in self.assessments:
            self.result_button.pack(side="right", pady=(0, self._px(5)))
        self._update_buttons()

    def _update_buttons(self) -> None:
        self.new_button.configure(state="disabled" if self.creating else "normal")
        self.welcome_action.configure(state="disabled" if self.creating else "normal")
        if self.selected not in self.views:
            return
        operation = self.pending.get(self.selected)
        error = self.errors.get(self.selected)
        # Lock mutations on the selected course, not navigation or editing other courses.
        state = "disabled" if operation else "normal"
        for control in (self.attach_button, self.memory_button):
            control.configure(state=state)
        awaiting_class = self._awaiting_class(self.views[self.selected])
        self.assess_button.configure(state="disabled" if awaiting_class else state)
        self.prepare_button.configure(
            state="disabled" if operation or self.input.get("1.0", "end-1c").strip() else "normal",
            text=(BUSY_COPY["prepare"] if operation and operation.kind == "prepare"
                  else "开始上课" if awaiting_class else "开始备课"),
        )
        self.input.configure(state=state)
        has_input = bool(self.input.get("1.0", "end-1c").strip())
        self.send_button.configure(state="normal" if has_input and not operation else "disabled")
        if operation:
            status = BUSY_COPY[operation.kind]
        elif error:
            status = error
        elif self.views[self.selected]["phase"] == "ready" and has_input:
            status = "请先发送目标修改，再开始备课。"
        else:
            status = "Ctrl + Enter 发送"
        self.status.configure(text=status, fg=ERROR if error and not operation else MUTED)

    def _render_transcript(self, snapshot: dict[str, Any], *, scroll_end: bool) -> None:
        old_position = self.transcript.yview()
        self.transcript.configure(state="normal")
        self.transcript.delete("1.0", "end")
        messages = snapshot["messages"]
        classroom = snapshot["phase"] == "lesson"
        if not messages:
            if classroom:
                self.transcript.insert("end", "备课完成\n", ("speaker", "lead"))
                self.transcript.insert("end", "给老师发一条消息开始上课，例如「开始上课」。\n", ("body", "note"))
            else:
                self.transcript.insert("end", "你想学什么？\n", ("speaker", "lead"))
                self.transcript.insert(
                    "end", "说说你想解决的问题、已经掌握的内容，以及学完想做到什么。也可以先添加资料。\n",
                    ("body", "note"),
                )
        for message in messages:
            self._speaker(message["role"], classroom=classroom, speaker=message.get("speaker"))
            self._message_body(message["role"], message["content"])

        operation = self.pending.get(snapshot["id"])
        if operation and operation.kind == "send":
            if not any(
                msg["role"] == "user" and msg["content"] == operation.text
                for msg in messages[operation.history_size:]
            ):
                self._speaker("user")
                self._message_body("user", operation.text)
            if operation.stream:
                self._speaker("assistant", streamed=True)
                self.transcript.insert("end", "".join(operation.stream), ("body", "assistant"))
        self.transcript.configure(state="disabled")
        if scroll_end or old_position[1] >= .99:
            self.root.after_idle(self._scroll_to_end, snapshot["id"])
        else:
            self.transcript.yview_moveto(old_position[0])

    def _scroll_to_end(self, course_id: str) -> None:
        if course_id == self.selected:
            self.transcript.update_idletasks()
            if self.closing:
                return
            # Tk defers wrapped-line metrics when the composer changes height.
            self.transcript.count("1.0", "end", "ypixels", "update")
            self.transcript.see("end-1c")

    def _speaker(
        self, role: str, *, classroom: bool = True, streamed: bool = False, speaker: str | None = None,
    ) -> None:
        label = speaker or {
            "user": "你", "assistant": "老师" if classroom else "教研员", "system": "课程记录",
        }[role]
        if streamed:
            label = "老师  ·  正在回复"
        self.transcript.insert("end", label + "\n", ("speaker", role))

    def _message_body(self, role: str, content: str) -> None:
        tags = ("body", role)
        if role != "assistant":
            self.transcript.insert("end", content.strip(), tags)
            self.transcript.insert("end", "\n")
            return
        for line in content.strip().splitlines():
            heading = re.match(r"^#{1,6}\s+(.+)$", line)
            if heading:
                self.transcript.insert("end", heading[1], (*tags, "bold"))
            else:
                for index, part in enumerate(re.split(r"\*\*(.+?)\*\*", line)):
                    self.transcript.insert("end", part, (*tags, "bold") if index % 2 else tags)
            self.transcript.insert("end", "\n", tags)

    def _replace_input(self, text: str) -> None:
        self.input.configure(state="normal")
        self.input.delete("1.0", "end")
        self.input.insert("1.0", text)
        # Undo history must not contain text from another selected course.
        self.input.edit_reset()
        self.input.edit_modified(False)

    def _input_changed(self, _event: tk.Event) -> None:
        if self.input.edit_modified():
            self.input.edit_modified(False)
            self._update_buttons()

    def _new(self) -> None:
        if self.creating:
            return
        self.creating = True
        self._update_buttons()
        self._request("new", self.selected)

    def _start(self, kind: str, value: str = "") -> None:
        course_id = self.selected
        if course_id not in self.views or course_id in self.pending:
            return
        self.errors.pop(course_id, None)
        self.pending[course_id] = _Operation(kind, value, len(self.views[course_id]["messages"]))
        self._render_sidebar()
        self._render_main(scroll_end=kind == "send")
        self._request(kind, course_id, value)

    def _submit_input(self, _event: tk.Event | None = None) -> str:
        text = self.input.get("1.0", "end-1c").strip()
        if text and self.selected in self.views and self.selected not in self.pending:
            self._replace_input("")
            self._start("send", text)
        return "break"

    @staticmethod
    def _awaiting_class(snapshot: dict[str, Any]) -> bool:
        return snapshot["phase"] == "lesson" and not snapshot.get("classroom_started", True)

    def _prepare(self) -> None:
        if self.selected not in self.views or self.input.get("1.0", "end-1c").strip():
            return
        snapshot = self.views[self.selected]
        if snapshot["phase"] == "ready":
            self._start("prepare")
        elif self._awaiting_class(snapshot):
            self._start("send", "开始上课")

    def _attach(self) -> None:
        course_id = self.selected
        selected = filedialog.askopenfilename(
            parent=self.root, title="选择课程资料",
            filetypes=[("学习资料", "*.txt *.md *.pdf"), ("PDF", "*.pdf"), ("文本与 Markdown", "*.txt *.md")],
        )
        if selected and self.selected == course_id:
            self._start("attach", selected)

    def _assess(self) -> None:
        self._start("assess")

    def _memory(self) -> None:
        self._start("memory")

    def _show_assessment(self) -> None:
        if self.selected in self.assessments:
            self._show_detail("课后评估", self.assessments[self.selected])

    def _show_detail(self, label: str, detail: str) -> None:
        title = self.views[self.selected]["title"] or "未命名课程"
        window = tk.Toplevel(self.root, bg=PAPER)
        window.title(f"{label} · {title}")
        window.geometry(f"{self._px(680)}x{self._px(400)}")
        window.transient(self.root)
        window.grid_columnconfigure(0, weight=1)
        window.grid_rowconfigure(1, weight=1)
        tk.Label(window, text=label, font=self.font(17, "bold"), bg=PAPER, fg=INK).grid(
            row=0, column=0, sticky="w", padx=self._px(18), pady=self._px(12),
        )
        text = tk.Text(window, wrap="word", font=self.body_font, bg=WHITE, fg=INK,
                       relief="flat", padx=self._px(12), pady=self._px(10))
        scrollbar = ttk.Scrollbar(window, command=text.yview, style="Paper.Vertical.TScrollbar")
        scrollbar.grid(row=1, column=1, sticky="ns", padx=(0, self._px(15)), pady=(0, self._px(15)))
        text.grid(row=1, column=0, sticky="nsew", padx=(self._px(18), 0), pady=(0, self._px(15)))
        text.configure(yscrollcommand=scrollbar.set)
        text.insert("1.0", detail)
        text.configure(state="disabled")
        self._button(window, "关闭", window.destroy).grid(row=2, column=0, sticky="e",
                                                         pady=(0, self._px(12)))
        window.bind("<Escape>", lambda _event: window.destroy())

    def _close(self) -> None:
        if (self.pending or self.creating) and not messagebox.askyesno(
            "仍有课程在处理", "关闭会中断尚未完成的操作。仍要关闭窗口吗？", parent=self.root,
        ):
            return
        self.closing = True
        self.root.destroy()
        self.loop.call_soon_threadsafe(self.loop.stop)
        self.worker.join(timeout=.5)


def run_desktop(workspace: Any) -> None:
    """Run the graphical workspace on the main thread until the window closes."""
    if sys.platform == "win32":
        ctypes.windll.user32.SetProcessDPIAware()
    root = tk.Tk()
    _Desktop(root, workspace)
    root.mainloop()
