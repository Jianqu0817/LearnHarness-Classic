# LearnHarness Classic

面向 18–30 岁成人的、全自动闭环、纯 Prompt 驱动的 **1对1 自适应交互教学系统**（覆盖学科考试、技能实操、论文深读、通识探索四大场景）。

---

Classic 支持连续对话工作台与沉浸课堂。课件居中、小Z在右侧陪读，底部对话区可以展开。点右上角的调色板切换五套配色。上传论文后可以在原文中翻页、框选追问，也可以并读多篇材料。Classic 不接入知乎 API 或 CLI。

Windows x64 用户可从 [Releases](https://github.com/Jianqu0817/LearnHarness-Classic/releases) 下载单文件程序，双击启动。如需离线试用，把同一版本的 `Start-Offline-Preview.cmd` 和 EXE 放在一起，双击启动器。升级前请退出旧版；正式课库保存在 `%LOCALAPPDATA%\LearnHarness-Classic`，离线预览使用独立目录。

**Android 10 及以上**：[手机端预览版](android/README.md)可独立上课、拍题、读 PDF 和复习，课库存放在手机上。可从源码编译 APK，也可先在浏览器里[免 Key 体验一节短课](android/ui/README.md)。

小Z的动态模型、渲染代码和角色素材使用不同条款，见 [LangCore 与 Nemuri 说明](web/public/assets/langcore-notices/README.md) 和 [Inochi2D 运行时说明](web/public/assets/inochi2d/README.md)。

## 从这里试用和接手

- **想先看一堂课**：按 [Web 与 Windows 桌面指南](web/README.md) 启动小Z的离线示范课，或连接本机 API 进入真实课堂。示范回放不需要模型密钥。
- **想接后端或做评测**：[Harness 运行与接口指南](docs/HARNESS_GUIDE.md) 给出 CLI、HTTP/SSE、持久化、续课、练习和离线评测的用法。
- **想知道这批工作改了什么**：看[变更日志与验收结果](docs/CHANGELOG.md)；审查具体文件时用[逐文件变更清单](docs/records/2026-12-02/files.md)。原版工作台的设计和实测证据见 [UI-1／UI-2 交付记录](docs/records/2026-12-02/ui-workbench.md)。

## 必读入口（人类成员 & AI Agent）

> **所有协作成员的 AI Coding Agent 接入本仓库后，请第一时间阅读根目录的 [AGENTS.md](./AGENTS.md)！**

| 文档 | 适用对象 | 说明 |
| :--- | :--- | :--- |
| **[AGENTS.md](./AGENTS.md)** | **所有 AI Coding Agent** | 5 人（2:3）目录所有权、4 份核心契约、UI 事件流协议、教学与工程红线、Git/PR 规范 |
| **[COLLABORATION.md](./COLLABORATION.md)** | **全体成员 & Agent** | 完整 5 人分工表、架构与数据流图、前端 Mock 并行方案、P0/P1/P2 优先级与 M0–M3 里程碑 |
| **[AI教学设计系统_项目交接文档.md](./AI教学设计系统_项目交接文档.md)** | 架构与产品设计 | 系统顶层理念、教研/执教/评估解耦、Learning Harness 与风险应对矩阵 |
| **[专家共创_Skill编写指南与大纲.md](./专家共创_Skill编写指南与大纲.md)** | 教研与 Skill 编写 | 4 份核心 Skill 共创骨架与正反样例规范 |
| **[knowledge-base/CONFLICT_PRIORITY.md](./knowledge-base/CONFLICT_PRIORITY.md)** | 全体成员 & Agent | 17 条跨理论冲突仲裁铁律（系统运行时底线） |

---

## V1.1 基线资产

- **`knowledge-base/`**：250 张机检 0 硬性违规的教学法原子卡片（8 大分类桶）+ `MANIFEST.yaml`（v1.1）+ `GLOSSARY.md` + `CONFLICT_PRIORITY.md`。
- **`eval-sets/golden_tutor_dialogues.jsonl`**：20 段黄金评测对话，其中 12 条来自 MRBench，另有 5 条 Bridge、2 条 MathDial、1 条 TutorBench。
- **`tools/`**：知识库解析、OCR、Schema 机检（`validate_kb.py`）与索引重建（`rebuild_manifest.py`）工具链。
- **`archive/`**：V1.1 建设期历史材料（问卷、任务书、阶段报告、OCR 中间产物、协作包快照），**已封存只读**，清单见 `archive/README.md`。

---

## 克隆与上手避坑（Windows 必看）

由于仓库内 `books/` 目录包含超长文件名 PDF，**Windows 环境克隆前请先开启 Git 长路径支持**：

```powershell
git config --global core.longpaths true
git clone https://github.com/Jianqu0817/LearnHarness-Classic.git
```

*(若日常开发无需拉取 200MB+ 原始 PDF 书籍，可使用 `git clone --filter=blob:none --sparse` 按需检出。)*
