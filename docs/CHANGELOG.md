# Learning Harness 变更日志

## [0.4.0] · 2026-12-12 · 沉浸课堂与动态小Z

- 课件、教师和对话分区显示。板书、讲义、原文、追问与课堂练习共用中央阅读区；展开对话记录时课件与人物按剩余高度调整。
- 小Z支持半身近景和全身远景；讲解、指板、思考、提问、倾听和鼓励时采用不同动作。新增雾蓝、松石、琥珀、鸢尾、蔷薇五套课堂配色，可搭配浅色或深色显示。
- 支持多文档逐篇核对、PDF 按页读取与框选追问、图表放大。调整材料引用、联网取材与中断续课流程。
- 新增可跳过的学习偏好引导、教学路线与画像展示。自述知识与有作答证据的掌握状态分开记录。
- 保留 Windows 通用单文件、CLI 与隔离离线预览。内置渲染器和素材说明见 [小Z资产规范](LIVE2D_ASSET_SPEC.md)。

---

## [0.3.5] · 2026-12-10 · LearnHarness Classic

- 保留原版课堂工作台、中文资料检索、终端续课挂文件和长课中断恢复。
- 移除知乎 API、CLI 和开课表单中的专用入口。已有课程里的摘录仍可读取，普通文件上传与联网取材不变。
- Windows 单文件版默认把配置和课程库存放在 `%LOCALAPPDATA%\LearnHarness-Classic`，与原版分开。离线预览用独立配置，可用模拟模型体验建课和上课。

---

## [0.3.3] · 2026-12-05 · 课堂交互与公式渲染升级、讲课框缩放及底座可靠性加固

**版本范围：** `feat/p2-harness-core-foundation`（在合入 PR #10 `feat/p3-classroom-ux-math-and-plain-language` 的 `main` 最新基线 `e022c4e` 上，叠加建课访谈、记忆整合、原子配置持久化与白板/证据状态一致性加固）。

### 核心新增与改进

- **课堂交互、公式渲染、平实话术与讲课框缩放（PR #10）**：
  - **数学公式与逐字演出**：新增 [markdownMath.ts](../web/src/components/markdownMath.ts) 规范化 LaTeX 分隔符并支持公式按完整单元逐字揭示（[MarkdownRenderer.tsx](../web/src/components/MarkdownRenderer.tsx)、[BeatPlayer.ts](../web/src/components/classroom/BeatPlayer.ts)）；
  - **讲课框拖拽缩放与交互快捷键**：新增 [dialogResize.ts](../web/src/components/classroom/dialogResize.ts) 支持沉浸讲课框高度调节与字号线性自适应（[GalgameDialogBox.tsx](../web/src/components/classroom/GalgameDialogBox.tsx)），新增 [shortcuts.ts](../web/src/app/shortcuts.ts) 与 [classroomLabels.ts](../web/src/app/classroomLabels.ts) 规范课堂快捷键与界面文案；
  - **平实直白教学话术**：更新 [designer.md](../skills/designer.md)、[teacher.md](../skills/teacher.md)、[practitioner.md](../skills/practitioner.md)、[intake.py](../src/agents/intake.py) 与 [personas.py](../src/harness/personas.py)，要求面向学习者的正文、卡片与板书使用平实日常中文。
- **底座可靠性与状态一致性加固**：
  - **建课访谈自动修复重试**（[intake.py](../src/agents/intake.py)、[test_intake_agent.py](../tests/test_intake_agent.py)）：访谈 JSON 输出校验失败或触及长度上限时支持 1 次基于分类诊断（`_intake_failure`）的结构化自动修复重试；
  - **记忆整合异常显式上抛**（[memory_consolidator.py](../src/agents/memory_consolidator.py)、[test_memory_and_recovery.py](../tests/test_memory_and_recovery.py)）：非法 JSON/Schema 不再静默吞错，显式抛出 `ValueError` 且不将模型原始输出写入持久化任务错误；
  - **多文件原子保存与生成态保护**（[app.py](../src/api/app.py)、[runtime.py](../src/harness/runtime.py)、[test_settings_and_audio_admin.py](../tests/test_settings_and_audio_admin.py)）：`.env` 与 `settings.json` 通过同文件系统备份实现多文件联合提交与失败回滚，仅在落盘后更新内存状态；切模型模式前统一校验 `rt.generation_busy`；
  - **中断回合恢复与白板补丁/回放对齐**（[runtime.py](../src/harness/runtime.py)、[projection.py](../src/harness/projection.py)、[boardState.ts](../web/src/whiteboard/boardState.ts)、[test_runtime_and_projection.py](../tests/test_runtime_and_projection.py)、[test_stage_and_board.py](../tests/test_stage_and_board.py)、[concept-builder.test.mjs](../web/tests/concept-builder.test.mjs)）：新增启动中断回合恢复 `_recover_interrupted_turns()`，统一 `new_page` 附带块、`append_graph` 历史图块回退与已知页面校验；
  - **证据门控与间隔复习事务隔离**（[sqlite_store.py](../src/harness/storage/sqlite_store.py)、[test_storage_and_memory.py](../tests/test_storage_and_memory.py)）：为 `evidence_records` 新增 `review_advanced` 列并在 `BEGIN IMMEDIATE` 事务中更新，确保仅成功通过复习的记录消耗当前回合的提取机会。
- **验证基线**：后端 `uv run pytest -q` **259/259 通过**；前端 `npm --prefix web run typecheck` **0 错误**、`npm --prefix web test` **23/23 通过**、`vite build` 生产构建与 Windows 单文件打包（`LearningHarness-v0.3.3-win64.exe`）冒烟校验通过。

---

## [0.3.2] · 2026-12-04 · 通识概览教学契约优化、模型模式切换与对话交互修复

**版本范围：** `feat/p2-harness-core-foundation`（在 `v0.3.1` 基础上优化通识概览教学流程、新增课堂模型模式切换、加固评估器与历史压缩链路并打磨沉浸对话滚动体验）。

### 核心新增与改进

- **通识概览（`overview`）契约与执教体验优化**（[designer.md](../skills/designer.md)、[teacher.md](../skills/teacher.md)、[designer.py](../src/agents/designer.py)、[teacher.py](../src/agents/teacher.py)、[projection.py](../src/harness/projection.py)、[fake_provider.py](../src/harness/providers/fake_provider.py)）：
  - 明确区分 `overview / apply / mastery` 执教策略：通识概览以讲完约定要点与工作样例为退出条件，不设强制先备摸底、到期复习必答热身或必答推进门槛（复习、练习与复述均可选，推进讲解不授予掌握）；
  - 教师主循环先接住当下学习请求（讲解 / 练习 / 检验）再按需选招与检验，避免将连贯讲解或继续听讲机械打断为必做测验。
- **独立评估器 Schema 对齐与历史压缩恢复加固**（[assessor.py](../src/agents/assessor.py)、[projection.py](../src/harness/projection.py)）：
  - 评估器向系统提示词注入精简后的 `AssessmentReport` JSON Schema 约束输出结构，无活动改课指令时由受信任输入规范化 `previous_directive_*` 字段；
  - 修复历史消息压缩切分点可能拆断 `assistant(tool_calls)` 与后续 `tool` 结果组的问题，确保工具调用与返回精准对齐并兼容旧压缩标记。
- **课堂模型模式显式切换与状态横幅**（[app.py](../src/api/app.py)、[SettingsDialog.tsx](../web/src/dashboard/SettingsDialog.tsx)、[App.tsx](../web/src/app/App.tsx)）：
  - 设置中心「模型与接口」新增「模拟模型 / 真实模型」显式切换并原子持久化至 `.env`；切真实模型前校验全槽位模型及 API Key 配置，生成回复期间阻止切换（返回 `409`）；
  - 非演示课堂处于模拟模型模式时显示顶部状态横幅及「模型设置」快捷跳转按钮。
- **沉浸对话滚动与完整对话抽屉自动贴底**（[GalgameDialogBox.tsx](../web/src/components/classroom/GalgameDialogBox.tsx)、[galgame-dialog.css](../web/src/theme/galgame-dialog.css)、[RightDrawer.tsx](../web/src/components/classroom/RightDrawer.tsx)）：
  - 解除沉浸对话框 2 行截断改为可滚动容器（切换节拍重置滚动状态）；
  - 完整对话抽屉新增 `ResizeObserver` 自动贴底跟随，用户手动上滚回看历史时自动暂停跟随。
- **验证基线**：后端 `uv run pytest -q` **153/153 通过**；前端 `npm --prefix web run typecheck` **0 错误**、`npm --prefix web test` **6/6 通过**、`vite build` 生产构建与 Windows 单文件打包通过。

---

## [0.3.1] · 2026-12-03 · 教学 Skill 学术准则升级与沉浸课堂舞台体验打磨

**版本范围：** `feat/p2-harness-core-foundation`（在 `v0.3.0` 基础上升级 4 份教学 Skill 并打磨 Galgame 沉浸舞台与板书布局）。

### 核心新增与改进

- **教学 Skill 学术化升级**（[assessor.md](../skills/assessor.md)、[designer.md](../skills/designer.md)、[teacher.md](../skills/teacher.md)、[practitioner.md](../skills/practitioner.md)）：
  - **学习成效优先的逆向归因**：课后复盘先核验实质学习成效及高频即时形成性评估/反馈闭环，再按 `RU_035` 逆向追查蓝图失配与执教问题；
  - **先备知识基线参照**：教师主课堂引擎新增前置微型学情探查（Step 0），SOLO/ICAP 评估与精准诊断显式纳入已有先备知识基线，区分结构增值与旧知惯性复述；
  - **阶梯式泛化出题与低摩擦诊断作业**：支持单轴纠偏后向 2–3 个正交变量轴协同扰动提升知识泛化性（`MS_063`），并在诊断性微测与轻量化作业中显式启用不定项/多项选择（`MS_060`）。
- **沉浸课堂舞台与对话框视觉打磨**：
  - 优化 `GalgameStageView`、`GalgameDialogBox`、`BlackboardStage` 与对应样式（`galgame.css`、`galgame-dialog.css`、`wave-classroom.css`、`App.tsx`）的布局紧凑度与交互细节。

---

## [0.3.0] · 2026-12-03 · 多步联网与 PDF 下载 Harness、长文精读、继续讲课与小Z桌面图标

**版本范围：** `feat/p2-harness-core-foundation`（在 `v0.2.0` 基础上补齐多步工具链、课堂长文体验与桌面端品牌图标）。

### 核心新增与改进

- **多步联网与文档/沙盒 Harness 引擎**：
  - 将老师主回合工具循环升级为有界多步执行（支持连续检索、抓取网页、下载论文 PDF 与翻页精读，自动熔断重复工具调用并实时向前端推送 `tool_progress` 步骤状态）。
  - 新增 `fetch_url`、`download_paper_pdf`（自动归一化 arXiv 链接、SSRF 与 `%PDF-` 魔数校验并入库左栏/裁图链路）与 `read_course_document`（有界滑窗按页读取），同时扩展工作区只读审批命令至 `find` / `read`。
- **互动课堂长文精读与「继续讲课」交互**：
  - 白板新增 `markdown_doc` 长文本精读块（[MarkdownDocBlock.tsx](../web/src/whiteboard/MarkdownDocBlock.tsx)），支持表格/代码/公式、全屏精读弹窗与划词追问；沉浸舞台的完整对话历史 `Transcript` 同步接入 Markdown/KaTeX 渲染。
  - 在线课堂无待作答交互卡时，沉浸舞台与工作台统一提供「继续讲课」与「举个例子」快捷操作（遵守 P2 证据门控，不伪造掌握状态）。
- **备课稳健性、对比度与小Z桌面应用图标**：
  - 完善蓝图编译截断修复与契约卡片亮/暗对比度，补充 `low` 推理强度开关支持；
  - 将桌面端 EXE 资源图标、WebView 窗口标题栏/任务栏图标与网页 Favicon 统一替换为 **小Z圆角头像图标**（[xiaoz.ico](../art/icons/xiaoz.ico)）。

---

## [0.2.0] · 2026-12-03 · 全链路闭环、多模态教学与 Wave 3 扩展能力

**版本范围：** `feat/p2-harness-core-foundation`（覆盖 Wave 1–3、设置中心、跨任务记忆与实机验证）。

### 核心新增与改进

- **Wave 1–2 · 完整教学闭环与多模态引擎**：
  - 接通建课访谈立约向导（`IntakeWizard`）、资料上传、Fast/Strong 模型槽位、工具参数容错与板书 `element_id` 教杆校准。
  - 新增 `pypdfium2` 论文 PDF 视觉渲染与归一化裁图上黑板（`routes_pdf` + `PdfVisionPane` + `PdfFigureBlock`），支持红框圈选直达侧边栏追问。
  - 新增 MiniMax T2A v2 流式语音代理与 SHA-256 磁盘去重缓存（`routes_audio` + `tts_minimax`），联动 `BeatPlayer` 预取、Web Audio 轻音效、语音提问及口型包络广播。
  - 完成 L3 知识图谱 SVG 布局（`KnowledgeGraphCanvas`）与白板概念图交互共建（`InteractiveCardWidget` + `conceptBuilder`），并产出真实模型 Golden 20 与 VLM E2E 验证报告（[golden_real_latest.json](../eval/reports/golden_real_latest.json)、[e2e_vlm_latest.json](../eval/reports/e2e_vlm_latest.json)）。
- **设置中心与跨任务长期画像**：
  - 升级双栏纯白设置中心（厂商一键预设、`POST /api/settings/test-llm` 本机探针、API Key 显隐与一键清除、TTS 缓存统计/清理、`LearnerProfile` 画像直连）。
  - 打通跨任务长期记忆：分层召回（通用画像跨学科常驻 + 主题关键词过滤）、增量融合不覆盖旧画像、换新课时自动对 `≥ 3` 轮未整合旧课后台静默整合（[test_cross_task_memory.py](../tests/test_cross_task_memory.py)）。
- **Wave 3 · 实操代码沙盒、Live2D 与 AI 角色工坊**：
  - **混合代码沙盒（P2-B）**：前端 Pyodide WASM Worker（10s 超时中止与重建）+ 课程目录受限本地检查命令（`ls`/`pwd`、防符号链接/联接穿越、一次性人工审批弹窗），服务端独立复验后直连 P2 证据门控（[sandbox.py](../src/harness/sandbox.py)、[routes_sandbox.py](../src/api/routes_sandbox.py)）。
  - **Live2D 与角色工坊（P3）**：`AvatarRenderer` 新增 `rig_type: "live2d"` 支持（`pixi-live2d-display` 懒加载、6 表情映射、教杆视线追踪、口型联动，缺失 Core 时自动退回差分立绘）；新增本地角色热加载目录与防 ZipSlip 校验、ChatGPT 6 差分生图提示词生成器及预留 `ImageGenProvider` 接口（[persona_registry.py](../src/grounding/persona_registry.py)、[LIVE2D_ASSET_SPEC.md](LIVE2D_ASSET_SPEC.md)），并附带小Z 6 层拆件 PSD 模板（`art/templates/xiaoz/`）。
- **验证基线**：后端 `uv run pytest -q` **84/84 通过**；前端 `npm run typecheck` **0 错误**、`npm test` **6/6 通过**、`vite build` 生产构建通过；详见 [Wave 3 验收记录](records/2026-12-03/wave3/README.md) 与 [工作台整机调试](records/2026-12-03/workbench-debug.md)。

---

## 2026-12-02 · 从教学法资料库到可运行的一对一课堂

**对照基线：** `feat/p2-harness-core-foundation` 工作区相对 `bd7662b`（V1.1 资料与工程骨架）。以下按功能归并未提交改动；它们不是逐条 Git 提交，也不是同一个 EXE 的发布说明。[逐文件清单](records/2026-12-02/files.md)列出本次快照的修改与新增。

### 用户现在能做什么

| 工作内容 | 交付的行为与边界 | 实现或用法 |
|---|---|---|
| 持久课堂与任务恢复（T1） | 学习者的提问先落盘；会话可恢复，SSE 可按序号续接。启动时重新排队未完成的评估和记忆提炼任务。 | [运行时](../src/harness/runtime.py) · [数据与接口指南](HARNESS_GUIDE.md) |
| 四层记忆与模型配置（T2） | 画像、知识与误区、命题关系、用户偏好分层存储。新偏好可新增、合并或替代；置顶项优先，其他条目的排序权重随时间降低。教师按主题召回记忆。提示词支持本地覆写；用量按模型、输入和输出 token 分项估算，未配置单价的零估算不等于免费。 | [SQLite 存储](../src/harness/storage/sqlite_store.py) · [提示词投影](../src/harness/projection.py) · [模型单价](../src/harness/providers/registry.py) |
| 先访谈，再备课 | `CourseWorkspace` 把草稿和已有课程列在同一处；新课通过多轮对话明确目标、材料与起点，确认后才编译蓝图。此流程在传统桌面工作台可用。当前 React/WebView 与 CLI 的主题建课入口直接创建会话，不能当作已接入访谈。 | [工作台](../src/harness/course_workspace.py) · [访谈](../src/agents/intake.py) |
| 输出隔离与联网资料（A / B） | 学习者看自然台词、题卡和板书；模型返回的思考、工具记录及必要原文留在系统记录。前沿课题经访谈确认可先取材；已开的课也可主动查资料。论文入库的是摘要，网页入库的是正文摘录；两者带来源等级、日期和段落锚点。 | [分流器](../src/harness/output_filter.py) · [联网取材](../src/grounding/research.py) · [课程文档](../src/grounding/document_store.py) |
| 课堂演出与小Z（V1 / V2） | 教师可分页写公式、表格、Mermaid、SVG、图表、概念图及代码，按元素 ID 指点。工作台和沉浸课堂保留同一会话；舞台按节拍演出，工作台直接展示最新内容。小Z有六套教学立绘和工作台头像；角色改变语气与演出，不改变掌握判据。 | [课堂指南](../web/README.md) · [小Z设定](persona_zhipu_xiaoz.md) · [事件契约](../schemas/ui_events.schema.json) |
| 独立评估与 Golden20（P2-1） | 评估器独立读取可见课堂证据，分开评语气、结构与 MRBench 八维，核对上节指令。无效报告只修复一次；仍失败则报错，不写替代报告。20 条黄金对话保留在原数据集，专家标注只用于事后对照。 | [评估技能](../skills/assessor.md) · [校准入口](../eval/run_golden_eval.py) |
| 跨课节与复习（P1-1） | 教研员生成 3–5 节固定课表或单节滚动计划。下一课依据上节评估与误区生成 1–2 条调整说明，到期概念前置为 4 分钟提取热身。同课同时最多一条开放改课指令。复习间隔按 1 → 3 → 7 → 21 天推进，错误或新误区回到 1 天。 | [课程计划](../src/harness/models/lesson_blueprint.py) · [跨课节验收](../tests/test_cross_lesson_and_sm2.py) |
| 强回合练习与模拟学生（P1-2 / P2-2） | 同一时刻只做一道题：先独立作答、得到不揭答案的评语、再修订，结题才显示解法并记证据。后续变式参考已做题目。作业提供首题相同的 15/60 分钟版，或 3 分钟口头复述。三种模拟学生实际经过两节课、评估和记忆链路。 | [练习师](../src/agents/practitioner.py) · [模拟入口](../eval/run_sim_loop.py) |
| 纯白工作台与 Windows 原生窗口（UI-1／UI-2） | 同窗切换工作台与沉浸课堂，侧边追问不暂停演出。记忆中心支持 L4 编辑、置顶和删除；到期复习读取实际队列。WebView2 原生单窗口、设置脱敏、角色资源覆写及单文件打包完成；保留 Tk 回退。 | [UI 交付与维护记录](records/2026-12-02/ui-workbench.md) · [课堂与桌面指南](../web/README.md) |

### 本次可核对的记录

| 对象 | 命令或证据 | 结果 |
|---|---|---|
| Python 全量回归 | `.venv\Scripts\pytest.exe -v tests` · [逐项日志](records/2026-12-02/pytest.txt) | **47/47 通过，28.33 秒。** 使用隔离的临时数据目录。 |
| Web 源码 | 在 `web/` 执行 `npm run typecheck && npm run build && npm test` · [构建与联调日志](records/2026-12-02/ui-verification.txt) | **类型检查、生产构建、2 项纯逻辑测试通过。** 实测 Vite 离线回放、FastAPI 假模型会话、SSE 断线续接及三种 SVG 图表。 |
| Windows 单文件 | [原生窗口验收](records/2026-12-02/ui-verification.txt) · [最终 EXE](../dist/GLM-5.3-Flash-WebView.exe) | **实机单个 WebView2 窗口，布局往返及关窗释放端口通过。** `--legacy-tk` 回退通过。测试使用隔离数据及假模型。 |
| Golden20 | `.venv\Scripts\python.exe eval/run_golden_eval.py --fake --output eval/reports/golden_latest.json` · [逐题报告](../eval/reports/golden_latest.json) | **20/20 份合法报告**；低质检出 0/8，高质误杀 0/7。两组平均结构分均为 3.00，MRBench 均为 12/16；`golden-015` 未命中。真实模型是否达到 ≥85% 检出率尚未验证。 |
| 小Z模拟课堂 | `.venv\Scripts\python.exe eval/run_sim_loop.py --fake --persona all --teacher-persona zhipu_xiaoz --output eval/reports/sim_latest.json` · [分人设报告](../eval/reports/sim_latest.json) | **3 人 ×（6＋4）＝30 轮**；每人 4,640 个模拟 token，总费用 $0。敷衍型触发 5 次换例小测、仍为 tentative；卡壳型首课启用急救卡。P15 违规与尝试写入 mastered 被 P2 拒绝的次数均为 0。 |
| 当前界面与历史画面 | [工作台](../web/evidence/ui1-workbench.png) · [沉浸课堂](../web/evidence/ui1-stage.png) · [资料抽屉](../web/evidence/ui1-drawer.png) | UI-1 实测截图；[V2 原舞台](../web/evidence/stage.webp)和[原专注工作台](../web/evidence/studio.webp)供对照。 |

两个 `latest.json` 会在指定相同输出路径时被覆盖。上表保留本次离线结果；比较真实模型时请另取文件名。

### 打包与本地数据

本地交付包为 `dist/GLM-5.3-Flash-WebView.exe`，使用本批的 `web/dist`；`LearningHarness.exe`、`GLM-5.3-Flash.exe`、`GLM-5.3-Flash-学习工作台.exe` 是未覆盖的历史试用包。构建输出不入 Git，其他工作区用[启动与打包步骤](../web/README.md)重建。

工程回归记录放在本目录，学习者的原始课堂记录则在本地数据目录。逐文件清单不收录真实 `.env`、课程数据库、个人对话、依赖缓存或构建目录；[后端指南](HARNESS_GUIDE.md)给出开发者在本机查阅运行记录的入口。
