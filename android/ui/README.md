# 调整手机界面，从这里开始

解压后保留 **android 和 web 平级**。进入 `android/ui`（这份文件所在目录），用 Node.js 22.18+ 或 24 LTS：

```powershell
npm ci
npm run dev
```

打开终端显示的本机网址，把浏览器视口调到 360 × 640 或 390 × 844。在「今天想弄懂什么」输入“剩余价值率和利润率”，点「开始上课」。浏览器用固定样例，可以走翻页、作答、追问、下课和换主题。**不用填 Key。** 它不访问真实模型、不判断数学正误，刷新后重置。相机、系统文件选择器、离线语音、密钥和备份请在 APK 上验收。

在本机网址后加 `?demo=classroom&step=2`，可以直接看长公式和代码；把步数改为 `5` 可试作答。用 `?demo=reader` 试摘录追问，或用 `?demo=learn&palette=琥珀&dark=1` 预览带续课和复习卡的深色首页。

## 先动这些文件

| 要改的界面 | 入口 |
| --- | --- |
| 主题色、玻璃与纸面、字体和竖屏布局 | `src/theme.css`、`src/styles/tokens.css`、`src/styles/glass.css`、`src/styles/shell.css` |
| 导航、返回、加载与恢复确认 | `src/main.tsx` |
| 模型设置和学习首页、课库 | `src/ModelSetup.tsx`、`src/Home.tsx` |
| 课堂三层布局、表情、板书、自由翻页、答题、旁聊与记录 | `src/Classroom.tsx`、`src/ui/Board.tsx`、`src/ui/StepDeck.tsx`、`src/styles/classroom.css`、`src/avatar/` |
| 阅读器、摘录、按页补录 | `src/Reader.tsx` |
| 课后小结、来源、画像、复习 | `src/Learning.tsx` |
| 我的、小Z 人设、备份 | `src/Settings.tsx` |
| 通用按钮、弹窗、Markdown 与数学 | `src/components.tsx`、`src/math.ts` |

`web/` 这里只用 Classic 的小Z 渲染器、素材、许可说明和公式辅助函数。手机不需要启动桌面版。预览样例在 `dev/preview.ts`，只在 Vite 开发模式加载。换布局不需要改它；要模拟不同内容、板书长度或状态，再调这里。

## 保持交互语义

组件用 `useSchool()` 获取当前快照和操作。保持展示与动作分离。例如上一页和生成新内容的成本不同：

```ts
app.classroom.turn(course, course.cursor - 1)           // 本机翻页
await app.classroom.perform(course.id, {kind: 'next'}) // 明确生成下一段
```

- `src/school.ts` 负责导航、草稿、资料、设置与保存。`src/classroom.ts`（小写、无 x）负责开课、生成、作答、旁聊、中断和结课。不要在渲染或页面挂载时触发模型请求。
- `src/engine/` 决定课程阶段、证据、评课和复习。不要把点「下一步」、跳过、旁聊或复习自评写成答题。未完成请求的片段不能画成已确认的板书。
- `src/phone.ts` 是 APK 的消息接口，`src/ports.ts` 是引擎的模型与搜索接口。不要在 React 组件里直接请求模型、第三方脚本或图片。密钥只在连接表单临时持有，不进入 `StudyData`、URL、调试日志或预览数据。
- `src/library.ts` 同时定义备份结构。要改存储字段时，旧库必须能读取；不要把文案和布局状态随意加入备份。
- 正文和小Z 各占自己的空间；长公式可横滚。键盘出现时把当前题目留在输入框上方。测试亮暗主题、小屏、无 WebGL 2 的静态形象和中文长题目。

## 交付前

```powershell
npm test
npm run build
```

交回修改后的源文件和手机尺寸截图即可，不需要 `node_modules/`、`build/`、`dist/`。首次设置、真实耗费和设备权限在完整仓库打 APK 验收。
