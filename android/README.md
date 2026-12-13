# LearnHarness · Android 0.1.1 预览版

适用于 Android 10 及以上的竖屏手机。安装后不需要常开电脑、注册账号或运行 LearnHarness 服务端。可以先在浏览器里[免 Key 试一节短课](ui/README.md)，或[从源码编译 APK](#编译-apk)。预览版包名为 `org.learnharness.classic.preview`，切换到不同包名或签名的版本前请先导出课库。

<p>
  <img src="docs/images/mist-learn.png" width="30%" alt="学习首页：续课、今日复习与新问题">
  <img src="docs/images/mist-classroom.png" width="30%" alt="深色课堂：板书、小Z与讲解">
  <img src="docs/images/mist-answer.png" width="30%" alt="弹出键盘时对照本步板书作答">
</p>

## 上第一课

1. 选服务商，填自己的 Key 和模型名，点「测试并启用」。测试会向主模型发送两次短请求，分别验证文字和板书工具，不发送个人资料。高级配置可改 OpenAI 兼容／Anthropic 协议、服务地址、强推理、经济、视觉模型和扩展搜索。三个可选模型留空时沿用主模型。
2. 在「学习」写一个问题，或拍题、添加照片、PDF、TXT、Markdown。文字 PDF 在本机提取，可限定页码。照片或扫描页要先预览，再选择读图或手写。原件保存在本机；开课按授权范围发送相关片段。联网检索默认开启，关键词可能带有题目内容；私密材料请先关闭。
3. 「下一步／上一步」翻看已生成内容，不发新请求。「继续生成」、作答、提示、追问、读图和评课会请求模型。回复中断后检查草稿和已收片段，由你决定是否重试。上一次请求可能已计费。
4. 点小Z 可调整大小。长按板书或材料文字后点「摘录追问」。从旁聊返回原步；追问不推进主课、不计作答。「材料与来源」可回看原文和网页／论文摘要，也能手动检索。PDF 提取可能损坏上下标、分式和换行，涉及公式时请点「看原页」。
5. 可随时下课。第一次选择手动或自动评课，以后可在「我的」更改。掌握结论需要可定位的真实作答和独立迁移，不靠「懂了」或复习自评。「临时课」保留记录，但不读写长期画像和复习计划。

## 长课与本机计算

- 「我的 → 课堂偏好」可填写所用模型中最小的上下文窗口。默认上限 500000 token，按请求内容估算，计入系统提示、工具定义、材料、图片与回复预留。照常按小步取用教学要点；超限时精简历史和资料摘录，不删除课堂记录。完整评课证据放不下就停止并提示。
- 正式课备课时，手机会从画像中选取有关联、有作答出处的记录。除了主题，也看旧课目标、下一课建议、续课关系与材料页。可从「学习画像」回到原作答。关联计算不额外调用模型；命中的记录会随备课请求发送。
- 「旁聊 → 计算」支持实数计算、化简和对 x 求导，例如 `sqrt(16)`、`2*x+x`、`x^2`。使用按需加载的 [mathjs/number](https://mathjs.org/docs/custom_bundling.html) 15.3.0，只允许短算式和限定运算。算式和结果留在本机；待答题会记下使用过工具，不能单凭这道题认定独立迁移。

## 本机数据

- 「我的 → 备份与恢复」导出**未加密 ZIP**，含原件、课程、旁聊、进度、画像、复习卡和偏好。照片原件可能含拍摄位置。记得在卸载、换机或清除数据前备份。
- 新安装可以从连接页直接恢复。检查完先展示现有课库与备份的数量，确认后**整库替换**，不会自动合并。恢复后能离线阅读、写草稿和复习，模型调用需重新测试。
- 模型和搜索配置与课库隔离，不随备份转移。模型服务由手机直接访问。基础公开搜索无需第二把 Key，搜索服务不接收模型密钥。详见 [模型与检索](docs/NETWORK.md)、[学习库与材料限制](docs/LIBRARY.md)。

## 交给前端同学

在完整仓库的 `android` 目录运行 `./pack-ui.ps1`，将生成的 `dist/LearnHarness-Android-UI-0.1.1.zip` 交给前端同学。保留解压后的目录结构，进入 `android/ui` 执行 `npm ci` 和 `npm run dev`。浏览器预览使用固定样例，不调用模型；见[前端交接](ui/README.md)。

## 编译 APK

在完整仓库的 `android` 目录，用 PowerShell 7、JDK 17、Node.js 22.18+（推荐 24 LTS）、Android SDK Platform 35 与 Build Tools 34.0.0：

```powershell
.\build.ps1 -Test             # 前端、教学流程与 JVM 测试，输出本地预览 APK
.\build.ps1 -DebugApk         # 调试包，独立的 .debug 包名
```

预览包输出到 `dist/LearnHarness-Android-0.1.1-preview.apk`。脚本优先使用本机项目内的 `.tools/` 工具；其他机器可用标准 `ANDROID_HOME` 与 Gradle Wrapper。构建工具只在进程里设置变量。预览包使用本地调试证书签名，不是正式发布证书。覆盖安装要求签名一致，勿把签名私钥放进源码包。

也可在 `ui` 先执行 `npm ci`，然后在 `android` 执行 `./gradlew :app:assemblePreview`。设备测试用 `:app:connectedDebugAndroidTest`，请只连接专用测试设备。

### 结构与边界

- `ui/src/engine/` 是手机本地 TypeScript 教学引擎，按教研规划、教师分段执教、独立评课、核对证据、间隔复习衔接。使用 Classic 的 17 条教学优先级与 18 张选用教法卡。更新卡片后可在完整仓库执行 `node ui/tools/cards.mjs` 再跑测试。评课使用独立请求，不传入人设、长期画像、旁聊或教师的判分字段。
- `ui/src/school.ts` 和 `ui/src/classroom.ts` 管本机状态、资料授权、请求记录和断点。原生能力经 `ui/src/phone.ts` 调用。React 不需要持有已保存的凭据。
- `app/src/main/java/org/learnharness/classic/` 是 Android 宿主。WebView 只加载打包资源，原生端处理网络、文件选择器、相机、PDF、密钥和本机离线语音。旧 WebView 使用限定本地来源的消息端口；不支持 WebGL 2 时显示静态小Z。
- 编译时只读引用仓库 `web/` 的 LangCore 小Z 渲染器、角色包和公式辅助函数。角色与渲染器说明见 [上游声明](../web/public/assets/langcore-notices/README.md)，同目录许可文本随 APK 打包。浏览器预览数据、SDK、测试课库和用户配置不打包进 APK。

[本轮测试、已修问题、截图与未确认事项](docs/QA.md)
