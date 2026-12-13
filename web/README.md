# LearnHarness · Web 课堂与 Windows 学习工作台

第一次体验，可从 [Classic Releases](https://github.com/Jianqu0817/LearnHarness-Classic/releases) 下载 Windows 单文件客户端，或在浏览器观看「读懂缩放点积注意力」。要用模拟模型试上课，把 `Start-Offline-Preview.cmd` 与 EXE 放在同一目录后双击启动，不需要模型密钥。

![雾蓝浅色主题下的沉浸课堂：板书、动态小Z与底部对话区](evidence/mist-desktop.png)

## 在浏览器看示范课

在项目根目录用 PowerShell 运行（建议 Node.js 24）：

```powershell
cd web
npm ci
if (-not (Test-Path .env.local)) { Copy-Item .env.example .env.local }
npm run dev
```

打开 Vite 打印的本机地址，点击「观看示范课」可直接进入沉浸课堂。按 [Web 环境变量模板](.env.example) 创建的 `.env.local` 默认设置 `VITE_MOCK_MODE=true`；未设置该变量时，首页从本机服务模式开始，也可以手动观看示范课。示范优先读 `/api/mock/stream`，没有可用后端时回放[随前端提供的剧本](src/app/paperLesson.json)。后端可用但只想回放时，也可以在浏览器地址后加 `?demo`。

## 连接本机后端，开课或续课

1. **启动后端。** 开发环境需 Python 3.12 或更新版本。如果还没有 `.venv`，在项目根目录运行 `py -3.12 -m venv .venv`，再用 `.\.venv\Scripts\python.exe -m pip install -e .` 安装依赖。根据[根目录配置模板](../.env.example)设置后端工作目录里的 `.env`，也可以启动后在工作台「设置 → 模型与 API」中配置。

   ```powershell
   .\.venv\Scripts\python.exe -m src.harness.cli serve --host 127.0.0.1 --port 8000
   ```

   要使用 Classic 单文件版的独立配置和课程库，改用下面的入口。

   ```powershell
   .\.venv\Scripts\python.exe tools\glm_flash_launcher.py serve --host 127.0.0.1 --port 8000
   ```

2. **切到本机服务。** 把 `web/.env.local` 的 `VITE_MOCK_MODE` 改为 `false`，重启 Vite，打开它打印的地址。Vite 把同源的 `/api` 请求转发到 `VITE_API_BASE`，默认目标为 `http://127.0.0.1:8000`；后端若用了其他端口，只改这个代理目标。已构建的页面也可以直接由后端在同一地址的 `/` 提供，无需启动 Vite。API 是否就绪可用 `/api/health` 检查。
3. **选课。** 点击「新建或继续课堂」：先与教研员确认目标和起点，可添加材料，再点「一键备课开讲」；也可跳过访谈直接开课。首页的最近课堂可直接接续，完整列表在「新建或继续课堂」里。也可用 `?session=<session_id>` 打开指定会话。旧课保留原老师；课程进度来自本机课程库。主课堂接收公开 SSE 事件，掉线后从最后接收的序号续接；自动重连失败时点击「重新连接」。

不想调用模型服务但想演练建课和对话流程，可以给后端的 `serve` 加 `--fake`，顶部会显示「模拟模型」。这会运行后端并保存会话，与不写学习记录的示范回放不同；演练时使用单独的 `LH_DATA_DIR`。

### 设置与数据位置

- **设置 → 外观与舞台**：切换浅色/深色、90%–130% 字号、默认教师和背景。已有课堂保留老师，背景是当前显示偏好；示范设置仅在当前页面生效，换角换景不会改写录好的台词。
- **设置 → 模型与 API**（本机服务模式）：配置主模型、经济模型、视觉模型、OpenAI 兼容地址、Anthropic 输出上限和对应的 API Key。已保存的 Key 显示为 `****`，留空不变。使用 Z.AI 时选「Z.AI GLM」；已填写的 Key 不必因先填 Key、后改地址而重输。工作台连接本机服务时，示范回放中也能保存 API 和语音配置。模型设置写入后端工作目录的 `.env`，外观设置写入 `<LH_DATA_DIR>/settings.json`。不要把 Key 放进 `VITE_` 变量。
- 从仓库根目录运行通用入口，默认数据目录是 `.learnharness_data`；[Classic 单文件入口](../tools/glm_flash_launcher.py)的工作目录是 `%LOCALAPPDATA%\LearnHarness-Classic`，默认数据目录是其 `data` 子目录。已有 `LH_DATA_DIR` 环境配置会影响实际使用的课程库；看不到旧课时，先核对启动入口与数据目录。

## 课堂里能做什么

| 入口 | 当前操作 |
| --- | --- |
| **工作台** | 以连续对话阅读老师回复、发送问题或答案；打开「课堂板书」可看公式、表格、图解或代码，打开「原文与资料」可读已附材料。顶部布局切换不改变课程或教学控制模式。 |
| **沉浸课堂** | 点击台词或按 Space：先显示整句，再推进下一拍。「展开对话框」查看完整记录，「自动连播」控制逐句播放。右上角「课件」旁的人脸图标切换小Z的半身近景和全身远景。按 H 隐藏或恢复界面。 |
| **课堂配色** | 点击沉浸课堂右上角调色板，切换雾蓝、松石、琥珀、鸢尾、蔷薇。工作台、记忆中心和复习页也会跟着换色。正式课堂自动保存，示范课只在本次预览中生效。在「设置 → 外观与舞台」里可预览配色，不保存就关闭会恢复原色。 |
| **课堂选项** | 在沉浸课堂顶栏查看课堂引导、学习契约与课程操作。答题时从课件栏打开「练习」，按 Esc 回到之前的课件。 |
| **课堂板书** | 沉浸课堂中「放大课件」隐藏人物、铺开阅读区，按 Esc 或点「恢复陪读」返回。窄窗口默认使用头像。使用页签或上一页/下一页翻看已生成页。「导出笔记」在浏览器下载 `课堂板书.md`，内含已写过的所有非空页。板书由老师更新。概念图支持「动手连线」：点选两个节点、填写关系词，再请小Z点评。 |
| **课堂资料 → 原文 / 追问** | 资料抽屉按锚点高亮引用，显示页码与来源；桌面版可复制来源链接。选中文字后点「追问这段原文」，或直接引用整段。追问保留独立记录，沉浸课堂可以继续播放。 |
| **课堂互动卡 / 评估** | 老师发出的卡片支持点选或输入答案，作为课堂回复提交；示范卡片只展示。正式课后在「课堂资料 → 评估」点「生成课后评估」，查看 SOLO、ICAP、课堂证据和下一课调整。开发者日志仅列隐藏事件的序号与类型。 |
| **记忆中心 / 到期复习** | 查看画像、知识证据、命题与推理，编辑、置顶或删除学习洞察。「查找往课」按概念、作答依据和课堂原话在本机检索，点「回到课堂」打开来源课。老师也能按需回查，旧记录不计作本次作答。到期复习中可点「开始练题」。示范回放不读取个人往课。 |
| **数学核对** | 例如请小Z“用本地工具解 `x^2-5*x+6=0`，代回去验算”。老师可调用 `math_check` 做精确计算、化简、展开、因式分解、实数方程求解、求导和不定积分。 |

Windows 桌面版点击发言框旁的听写按钮，再按 Win+H 使用系统听写；支持语音识别的浏览器可直接使用麦克风。文字进入草稿，确认后再发送。沉浸课堂支持逐拍朗读；在「设置 → 语音与音效」配置 MiniMax 音色，课堂音效可独立开关。

## Windows：从源码启动与构建单文件

Windows 桌面版使用 Microsoft Edge WebView2 Runtime。它在本机随机端口启动 API，等服务就绪后打开「学习工作台」，关闭窗口会关闭这个本机服务。桌面版读取构建好的 `web/dist`，不会读取 Vite 开发服务器的页面。

在项目根目录安装或更新 Python 依赖（已有虚拟环境也需安装新增的 pywebview），并用 `npm --prefix web ci` 安装 Web 依赖。将 `web/.env.local` 的 `VITE_MOCK_MODE` 设为 `false`，或不设置该变量，然后构建前端并运行桌面入口：

```powershell
.\.venv\Scripts\python.exe -m pip install -e .
npm --prefix web run build
.\.venv\Scripts\learnharness.exe desktop --fake
```

通用桌面入口去掉 `--fake` 后使用已配置的模型。要沿用 Classic 单文件版的模型和课程库，改跑 `.\.venv\Scripts\python.exe tools\glm_flash_launcher.py`；该启动器无参数打开 WebView2，`--legacy-tk` 打开旧 Tk 界面，`serve` 只开 API 服务。要单独预览前端构建，在 `web` 中运行 `npm run preview`；预览只会使用已有构建。

**需要分发时**，先完成上述前端构建，再从项目根目录用创建 `.venv` 的基础 Python 运行 [打包脚本](../tools/build_glm_flash.py)（需 PATH 上的 `uv`，下例以 Python 3.12 为例）：

```powershell
py -3.12 tools\build_glm_flash.py
```

发布用的通用版支持命令行和离线预览启动器。只需无控制台的图形界面时，可改用 `py -3.12 tools\build_glm_flash.py --windowed`，此版本不接受 CLI 子命令。

脚本在临时目录新建构建环境，把 Python 入口、当前 `web/dist`、美术资源、Skill 和知识库打包，打印新 `LearnHarness-Classic.exe` 的路径；不会覆盖仓库已有的 EXE，不打包本机 `.env` 和课程库。交付时以脚本打印的文件为准。

只需要双击启动软件窗口时，给打包脚本加 `--windowed`，生成 `LearnHarness-Classic-Desktop.exe`。桌面版和控制台版共用本机设置和课程库；运行 `serve`、`chat` 等终端命令时仍用不带该选项构建的版本。

原版工作台截图：[工作台](evidence/ui1-workbench.png) · [沉浸课堂](evidence/immersive-classroom.png) · [课堂选项](evidence/immersive-class-options.png) · [课堂资料抽屉](evidence/ui1-drawer.png)。

## 替换教师素材，或调整演出

- **角色与场景。** 示范默认小Z（智谱娘），还可选暖予老师或林序教授。背景可选极简纯白、暮色书房、日光研讨室。参见[小Z角色设定](../docs/persona_zhipu_xiaoz.md)。真课角色语气由后端读取启动时的 `<LH_DATA_DIR>/personas.json`；按 ID 更新其中的 `personas` / `scenes`，重启服务生效。场景插画由前端按固定场景 ID 选择。
- **动态小Z与角色导入。** 内置小Z由 LangCore 用 WebGL2 在本机渲染，无需图像 API。关闭朗读时，口型跟随逐字显示；开启朗读时使用语音振幅。近景根据课件宽度和对话框上方的可用高度取景，指板和鼓励时镜头略微拉远。打开「角色工坊」，可导入 `.inp` 或包含 `character.json` 的角色 ZIP。当前运行时支持 Creator 0.8 系列的 INP1 容器；如拿到 INP2，请从建模工具另外导出兼容版本。裸 `.inp` 可附带一张 PNG 或 WebP 作为静态立绘；要配置口型、视线和表情的参数映射，请用角色 ZIP。静态差分和旧版 Cubism ZIP 仍可导入。
- **立绘覆写。** 后端托管页面和 WebView2 优先取 `<LH_DATA_DIR>/personas/<角色 ID>/character.json` 及该角色的自定义素材；内置角色没有本地覆写时使用 [`public/assets/personas/`](public/assets/personas/)。Vite 开发服务器直接取仓库自带文件。角色清单里的 `sprites.neutral` 提供静态回退图，缺少指定差分时使用 neutral。
- **板书与指示。** `whiteboard_patch` 先创建有 `element_id` 的块；`stage_directive.pointer.target_id` 指向该块或子元素。SVG 子模块可用 `data-board-id` 或 `id` 标记；数学块支持 `data.markdown` 的行内/块公式，或 `data.latex`。Mermaid 禁用可执行交互；SVG 只用静态图元与同文档引用。
- **图表数据。** 折线和柱状图用 `type: "line" | "bar"`、`labels` 及 `series[].values`；散点用 `type: "scatter"` 及每组的 `series[].points: [{x, y}]`（数字坐标）。当前后端字段说明仍只列折线和柱状；散点经同一 `chart_spec.data` 字典传到前端。
