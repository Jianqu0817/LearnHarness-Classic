# Learning Harness：从开课到下一课

## 在 Windows 启动后端

用 PowerShell 在仓库根目录执行。已有 Python 3.12+ 的 `.venv` 时可直接运行；首次安装或依赖变更时运行 `uv sync --locked --extra dev`。应用依赖通过仓库根目录的 `uv.lock` 锁定，与 `pyproject.toml` 一起提交。

```powershell
uv sync --locked --extra dev
$lh = ".\.venv\Scripts\learnharness.exe"
$env:LH_DATA_DIR = Join-Path $env:TEMP ("learnharness-demo-" + [guid]::NewGuid())
$env:LH_ENABLE_WEB_RESEARCH = "false"
& $lh serve --fake --host 127.0.0.1 --port 8000
```

`GET /api/health` 查看运行模式、数据目录和已索引卡片数；`/docs` 打开本机 OpenAPI。保持默认的回环地址：课堂和资料接口没有账号鉴权，`learner_id` 只用于归档，不是权限边界。只看示范流可用 `& $lh mock-demo --fast` 或 `GET /api/mock/stream?delay_ms=0`，无需新建会话。

**换真实模型**时，从 [`.env.example`](../.env.example) 创建或编辑本地 `.env`。Z.AI 用 `LLM_BASE_URL=https://api.z.ai/api/anthropic`、`LLM_MODEL=glm-5.3-flash` 和本机 `LLM_API_KEY`，调用 Anthropic Messages。OpenAI 兼容端点使用同名变量走 Chat Completions；原生 Anthropic 模型使用 `ANTHROPIC_API_KEY`。用同一数据目录启动服务，去掉 `--fake` 并保持 `FAKE_PROVIDER=false`。配置文件改动在重启时读取；通过本机设置页修改则立即生效。

**GLM 单次输出预算。** 模型推理与正文共用输出额度。使用 Z.AI 或智谱官方 Anthropic 兼容端点的 GLM-5.3、GLM-5.3-Flash、GLM-5.4 时，访谈、直接备课、续课、执教、侧问、评估和记忆提炼使用低推理强度，保留模型槽位及配置的输出上限。同一个低推理客户端最多同时生成两个请求。若仍提示输出截断，可在「设置 → 模型与 API → 高级」调整 Anthropic 输出上限，或配置 `LH_ANTHROPIC_MAX_TOKENS`。源码入口优先读取启动目录已有的 `.env`，否则使用仓库根目录；Classic Windows 单文件版优先使用数据目录的 `.env`，没有时沿用工作台根目录旧配置。

主模型用于实时执教；设置 `LLM_STRONG_MODEL` 可为备课和评估单独选模型。`LLM_CHEAP_MODEL` 用于侧边答疑、记忆提炼、压缩和联网搜索词生成。廉价或视觉槽位未填时回用主模型；`LLM_VISION_MODEL` 是预留槽位，课堂当前走文字和工具调用。OpenAI 兼容接入要支持流式 Chat Completions（代码会发出 `stream_options.include_usage`），授课与练习还依赖 function tools；仅验证纯文本能聊，不能确认工具链能用。

**长课的上下文预算。** 自动压缩阈值为 500,000 token。模型窗口较小时，扣除系统提示、资料、工具定义和输出预留后，会按剩余空间提前压缩。可在「设置 → 模型与 API → 模型总窗口」填写实际总量，或设置 `LLM_CONTEXT_WINDOW`。留空或 0 使用内置估算；自定义服务和多个槽位共用时，建议填最小可用窗口。这里的估算不代表实际账单。

已读的长工具结果只带摘录和定位，查证时重新取原文。经济模型汇总的是已讲内容、学生思路、未解问题和后续约束；空摘要或截断不会推进压缩位置。评估仍用原始作答，不用摘要替代证据。

## 从访谈、授课到复习

- **直接开一节课。** 运行 `& $lh chat --fake --topic "缩放点积注意力" --scenario paper`，或从 Web 表单、`POST /api/sessions` 直接建课。终端的 `--file <路径>` 或课中的 `/attach <路径>` 可挂 PDF、Markdown、TXT；扫描版 PDF 需先取得可复制的文字。输入问题或答案继续课堂，`/sessions` 查找会话，`/resume <session_id>` 切换；重开终端可用 `chat --resume <session_id>`，保持原数据目录与运行模式。
- **先访谈再备课。** 在 Web 或桌面端选择「新建或继续课堂」，和教研员聊清想学什么、现有材料与起点。可以添加 PDF、Markdown 或 TXT；补充需求或材料后要重新确认。如果模型没整理出可用的回复，可在「确认开课草稿」里沿用上次确认的目标或改写目标，再选起点并备课；原消息和附件仍在，不需要重传。备课失败时可重试当前草稿。课堂沿用设置中的老师和场景。
- **看课堂怎么走。** 在工作台或沉浸课堂点击顶部环节进度，打开「路线」。上半部分看教研员排了哪些课、为什么这样排；下半部分看老师正在哪个环节、给了多少提示。路线分开显示本课实际采用的设置和画像中的个人默认；仅凭自述的记录不计入课堂实证。
- **更新学习方式。** 在「记忆中心 → 学习画像」点「更新画像」修改喜欢的教法、学习习惯和容易卡住的地方。问卷每组最多 12 个标签，新标签最多 80 字，已保存的长说明可以保留。未指定课程偏好时，新课使用画像里的默认设置；本课明确选择的学习深度优先。
- **更新本地资料。** 修改文件后重新导入会创建新版本。新的本地路径导入会保留文件快照，旧课继续引用导入时的版本；升级前已导入的 PDF 仍使用原有路径，不会自动补建快照。
- **接着学。** 完成一轮实际作答后运行 `/assess`，终端会等独立评估和记忆提炼。再运行 `/next-lesson` 进入新会话，读本次调整；它也会在没有最新评估时自行发起课后任务。下一节从最新的授课会话开，先结束正在生成的回合；大纲耗尽时停止。用 `/due` 看当前主题到期项，已到期的概念会进入下一课的开场回忆。
- **练习与作业。** 从终端运行 `& $lh practice --fake --from-session <授课会话ID>`，也可指定 `--topic` 独立开练，或用 `practice --resume <练习会话ID>` 接续。先独立作答，收到只评不解的反馈后提交修订，结题才看参考解法；想继续时再发一条消息开变式。结题后 `/homework` 领取作业，授课会话也可直接领取。偏好 `dual_track`（默认）或 `homework_pack` 返回 15/60 分钟双轨题，`oral_teachback` 返回 3 分钟复述与费曼卡，`practice_session` 或 `none` 不生成作业；`none` 只允许用于概览深度。练习会话有未结题目时先结题；练习结题已单独记录证据，不走 `/assess`。

## 本机 API：建课、提交一轮、读取报告

在 API 运行时打开第二个 PowerShell 窗口。以下示例使用上一节的假模型服务；建议用独立学习者 ID 避开已有记忆。

```powershell
$api = "http://127.0.0.1:8000/api"
$newCourse = @{ topic = "缩放点积注意力"; scenario = "paper"; learner_id = "local_demo" } | ConvertTo-Json
$created = Invoke-RestMethod -Method Post -Uri "$api/sessions" -ContentType "application/json; charset=utf-8" -Body $newCourse
$lesson = "$api/sessions/$($created.session.session_id)"
$answer = @{ message = "维度增加时点积方差增大，除以根号维度能稳住分数，减少梯度变小的情况。" } | ConvertTo-Json
$turn = Invoke-RestMethod -Method Post -Uri "$lesson/turns" -ContentType "application/json; charset=utf-8" -Body $answer
curl.exe -sS -N "$lesson/stream?after_seq=0"
$jobs = Invoke-RestMethod -Method Post -Uri "$lesson/assess?wait=true"
$jobs.assessment_job.status
$jobs.memory_job.status
(Invoke-RestMethod "$lesson/reports").reports
```

| 请求 | 输入与返回 |
| --- | --- |
| `POST /api/sessions` | 必填 `topic`；可传 `learner_id`、`scenario`（`exam/skill/paper/general`）、`target_depth`（`overview/apply/mastery`）、`control_mode`（`guided/self_directed/hybrid`）、`persona_id`、`scene_id`、`practice_preference`、`source_doc_ids`、`display_name`、`background`。返回 `session`、学习者版 `blueprint`、`course_plan`。`blueprint.is_fallback=true` 表示使用通用路线；老师和场景 ID 见 `GET /api/personas`。 |
| `GET /api/sessions`、`GET /api/sessions/{id}` | 列表返回 `sessions`；详情还返回 `blueprint`、`messages`、`side_chats`、`usage`，适用的 `course_plan` 或 `problem`，以及路线面板使用的 `teaching_telemetry` 和 `active_profile`。 |
| `POST /api/sessions/{id}/turns` → `GET /api/sessions/{id}/stream` | JSON `{"message":"…"}`；HTTP 202 + `session_id`、`turn_id`、`status:"accepted"` 表示接收成功。SSE 用 `turn_id` 对应正文和结构事件，直到 `run_finished` 或 `run_error`。忙时返回 409；`POST …/abort` 取消当前生成。 |
| `POST /api/sessions/{id}/assess?wait=true`、`GET …/reports`、`POST …/next-lesson` | 无请求体。评估默认异步，`wait=true` 返回等待后的 `assessment_job` 与 `memory_job`，分别检查成功状态。对同一次作答重复提交会复用已完成或进行中的分项，只重试失败项。`GET …/reports` 返回报告历史和最近的两项任务；`assessment_current`、`memory_current` 表示是否覆盖最后一次作答，并不等于任务成功。下一课返回新 `session`、`blueprint`、`adaptation_diff`、`course_plan`。 |
| `GET /api/learners/{learner_id}/reviews/due`、`GET …/memory` | 到期查询可传 `topic`（完整主题名）和 `limit`（默认 3），返回 `reviews`；`memory` 直接返回四层学习者状态。也可在 `…/memory/profile` 更新画像，在 `…/memory/insights` 增改删 L4 条目。 |
| `POST /api/sessions/practice`、`GET /api/sessions/{id}/homework-pack` | 按 `source_session_id` 继承授课上下文，或传 `topic`（可选 `learner_id`、`persona_id`）；返回 `session`、`blueprint`、公开 `problem`，作答仍用 `/turns`。作业返回 `preference` 和 `quick/deep/oral` 中适用的分支；双轨作业的 GET 会调用模型生成题干。 |
| `POST /api/grounding/ingest`、`GET /api/grounding/{doc_id}` | 传 `title` 和 `text`，或传服务进程能读取的本机 `file_path`；返回 `doc_id`、`title`、`chunk_count`。这一步只导入资料，建课时用 `source_doc_ids` 关联；详情返回段落与锚点。 |
| `POST /api/sessions/{id}/research`、`POST …/side-chats` | 调研传 `query`，可选 `prefer_academic`（默认 `true`）、`max_sources`（1–5），返回 `sources`、`doc_ids`、`queries` 与 `overview_markdown` 等。侧边追问传 `question`，可附 `selected_quote`、`anchor_message_id`；返回 `exchange`。 |
| `GET /api/settings`、`PATCH /api/settings` | 仅本机访问，浏览器请求需同源。GET 返回界面偏好、模型槽位、连接地址与 `has_llm_api_key`／`has_anthropic_api_key`。PATCH 接收要更新的字段，`llm_api_key`、`anthropic_api_key` 仅写不回显；省略字段保留原值。 |

## 持久化、再开与输出可见性

`LH_DATA_DIR` 默认是启动目录下的 `.learnharness_data`。其中 `learnharness.db` 用 SQLite WAL 保存学习者、课程草稿、蓝图与计划、会话状态、练习、报告、后台任务和用量；`sessions/<id>/` 保存 `meta.json` 及消息、事件、侧边答疑和压缩标记的 JSONL，`grounding/` 保存资料段落与锚点。要接续或备份课程，保留整个数据目录；离线演示另指定目录，避免恢复先前留下的真实任务。

在「设置 → 数据与诊断」中，仅清除画像与记忆会保留历史课堂；旧课中清除后的新学习活动仍可进入跨课记忆。清除全部课程时，如果 PDF 正在处理，请等资料加载完成再清除。

回合先落学生消息，再由服务任务生成。SSE 断线不会取消推理；重连将最后应用的 SSE `id` 作为 `after_seq` 传回，只消费其后事件，必要时按 `turn_id` 分流。默认 `stop_on_terminal=true`，连续监听可设为 `false`。同一会话的序号是存储游标，过滤内部事件后可能跳号。进程重启可回看已保存的消息和事件，但不会自动重跑中断的课堂回合；未完成（`queued/running`）的评估和记忆任务会按原 ID 重新入队，`failed` 不会自动重试。使用 `/compact` 压缩的是模型输入投影，原对话仍保留。

课堂详情、默认 SSE 与模型输入各有投影。课堂界面过滤原始推理、诊断、工具轨迹和卡片绑定，保留可导航的阶段、引用、板书与交互事件。开发时可显式使用 `/logs` 或 SSE 的 `include_internal=true` 排查；调试流没有独立鉴权，不应给普通客户端订阅或把原始日志发到公共渠道。

## 维护时该看哪里

- **证据与独立评估。** P2 权威门在 [`gates.py`](../src/harness/gates.py) 和 SQLite 写入口：自报最多 `tentative`，升级 `mastered` 需表现型证据与至少 8 字符的引文，评估器额外核对引文确实来自学生原话。P17 用全新模型请求，按课堂标识、阶段目标、净化的公开对话、先前掌握状态及适用的改课指令评估，不复用教研和执教上下文。报告带 SOLO、ICAP、摩擦点与一条可验收的改课指令。
- **课程计划与间隔。** `CoursePlan` 可按 `rolling_single` 逐节追加，或用 `multi_lesson_syllabus` 固定 3–5 个里程碑；每节仍单独编译 `LessonBlueprint`。同一计划至多一条生效的改课指令，带目标角色、触发条件、验收标准；下一课按角色接收，评估核对效果，新指令替换旧指令。调度采用简化 SM-2：有效通过按 1 → 3 → 7 → 21 天推进，确认答错或出现误区重排到 1 天；已记过的同一检索不会再次延长间隔。开场回忆只更新间隔，掌握状态仍走 P2。
- **练习协议。** [`practitioner.py`](../src/agents/practitioner.py) 每阶段只接受指定的结构化动作。公开 `problem` 只有 `problem_id`、`prompt`；考点、评分准则和参考解法存在服务端 `PracticeProblem`，结题通过才按证据门控写入掌握，结题后在回复中展示解法。
- **四层记忆。** L1 保存画像、节奏与认知风格，L2 保存概念状态、误区和证据，L3 保存命题与推理链，L4 保存带引文的用户理解。终端用 `/memory` 查看，用 `/memory-edit <id> <文本>`、`/memory-del <id>` 管理 L4；记忆 API 还支持新增和置顶。传给模型的是按当前主题和置顶项选取的短摘要，不是整份档案；L3 命题不是 L2 掌握证据。
- **本机覆写与费用。** 将 `skills/` 对应 Markdown 复制为 `<LH_DATA_DIR>/prompts/<同名文件>` 可就地热改角色 Prompt；访谈提示词在 [`intake.py`](../src/agents/intake.py)。本机同源 `/api/settings` 可热改模型槽位和密钥（写当前目录的 `.env`），密钥字段只返回是否已配置；主题、缩放和默认角色等界面偏好写 `<LH_DATA_DIR>/settings.json`。手改模型 `.env` 后重启服务生效。会话详情的 `usage` 包含压缩请求，`usage.compaction` 单列这部分用量，终端可用 `/status` 查看。`estimated_cost_usd` 按模型名和每百万输入/输出 Token 费率估算，可用 `LH_MODEL_PRICES_USD_PER_MTOK` 的 JSON 映射覆盖。费率表没有对应模型时估算记 0，离线数据为模拟值，取材搜索词等路径未全部入账；实际费用以服务商账单为准。
- **课程取材。** 联网入口是访谈同意后备课、`/research` 或 API 显式请求，以及老师的 `research_topic` 工具。访谈不因缺附件自动联网；需联网时 `prepare` 先取资料再编译。按用户材料 Tier 1、内部知识库 Tier 2、公网来源 Tier 3 使用信源。用户上传的论文与联网检索的同名摘要分开标注。搜索走 arXiv、OpenAlex 与网页检索；网页路由可配 Tavily、Brave、SearXNG，否则用 DDGS，资料保留来源、日期与锚点。论文只取索引摘要，网页保留可读摘录；没有可用资料时报告失败。**`--fake` 只替换模型**：即使没有搜索密钥，显式取材仍可能访问公网；严格离线应设置 `LH_ENABLE_WEB_RESEARCH=false`。

## 导出契约与回归

四份核心 JSON Schema 由 [Python 模型](../src/harness/models/) 生成：学习者状态、课时蓝图、评估报告、UI 事件。调整契约时先按 [协作约定](../AGENTS.md) 与上下游确认，再从根目录运行 `& $lh export-schemas` 更新 `schemas/`；只检查导出可传 `--output-dir <路径>`，避免覆盖共享文件。

改代码用 `.\.venv\Scripts\python.exe -m pytest`；改 Skill 或 Prompt 后，按改动角色选 Golden 或模拟学生回归。以下把结果写到临时目录，便于和仓库的参考报告区分：

```powershell
$py = ".\.venv\Scripts\python.exe"
& $py eval\run_golden_eval.py --fake --output (Join-Path $env:TEMP "golden_fake.json")
& $py eval\run_sim_loop.py --fake --output (Join-Path $env:TEMP "sim_fake.json")
```

Golden 用 [20 段黄金对话](../eval-sets/golden_tutor_dialogues.jsonl) 检查隔离评估，报告保留缺陷检出、误杀、MRBench 对照与逐条结果；默认写 [`eval/reports/golden_latest.json`](../eval/reports/golden_latest.json)。模拟学生脚本用临时课程库跑两节课，输出证据门控、SOLO/ICAP、改课差异和用量；默认打印摘要，传 `--output` 才保存，仓库参考文件为 [`eval/reports/sim_latest.json`](../eval/reports/sim_latest.json)。`--fake` 结果用于结构与流程回归；教学效果需用指定真实模型另跑并保留报告，避免覆盖参考产物。

### 真模型验收

从仓库根目录执行。第三条会检索公开论文，请在这个终端启用 `LH_ENABLE_WEB_RESEARCH=true`。

```powershell
& $py -m eval.run_golden_eval --glm-flash
& $py -m eval.run_sim_loop --persona all --teacher-persona zhipu_xiaoz --output eval/reports/sim_real_latest.json
$env:LH_ENABLE_WEB_RESEARCH = "true"
& $py -m eval.run_e2e_vlm
```

Golden 的正式文件要求 20/20 份可解析的隔离报告。12 段有 MRBench 专家标注的对话必须提供八维评分；其余只在有可评教师回应时评分，不适用记为 null，不计为零分。完整但未达标的结果照实记录：缺陷检出至少 7/8、高质误杀 0/7，并命中 golden-015。限流退避后仍失败或输出不全时，保留单独的 partial 文件，不覆盖正式成绩。
