# 小Z Live2D 资产规范

内置小Z（`zhipu_xiaoz`）使用 Nemuri 分层模型和 LangCore WebGL2 渲染。现有 Inochi2D / Cubism 角色工坊导入格式不变；下面保留旧资产的制作和维护说明。

## Nemuri 内置模型

- `web/public/assets/personas/zhipu_xiaoz/langcore/` 保存本地 `live2d_rebuilt` 的 1728×2304 模型、48 个透明图层、挂点、遮罩、角色渲染设置和静态备用图；不转写成 INP1。
- `web/src/theme/langcore-upstream/` 保留原版解析、网格渲染和物理源文件。课堂适配器把黑板焦点、表情、指板和语音振幅送入原引擎，课时推进和教杆仍由课堂处理。原版手臂参数是肩部摆动，不提供独立肘关节。
- 来源、许可及此次接入范围见 `web/public/assets/langcore-notices/README.md`。内置视觉替换不迁移或覆盖用户自行导入的角色。

## 旧版小Z与 Inochi2D 角色包

- 旧半身版以原三视图正面为登记参考，先用 Nano Banana 3 重抠 2K 透明母版，再从同一位置补闭眼、开口与抬手后露出的发束。`tools/xiaoz_inp/flagship.py` 把这几块配准到原画，保留发丝边缘和衣饰的纹理，并输出 INP1 与独立透明立绘。2 张贴图图集各小于 4096²。脚本入口用 `--help` 查看；需要 NumPy、Pillow、OpenCV，桌面播放无需这些依赖。
- 旧版原图制作路线仍可用：`tools/prepare_xiaoz_plate.ps1 -Source 三视图.png -Output 正面透明图.png` 生成登记参考，`python tools/xiaoz_inp/build.py 正面透明图.png xiaoz.inp` 生成旧式膝上版。这个流程借鉴 [LangCore Live2D Studio](https://github.com/Misakago/langcore-live2d-studio) 的坐标锁定方法，但其产物不依赖 LangCore 播放器。
- 课堂通过 `character.json` 的 `inochi2d.parameters` 指定口型、眨眼、视线、呼吸和抬手参数，表情在 `inochi2d.expressions` 映射。抬手动作不带实体杆，板面只显示一根随目标移动的指示杆。角色包附带静态立绘，在模型加载失败时仍可上课。
- 角色工坊支持 Creator 0.8 的 INP1 `.inp`（PNG 或 TGA 纹理），不支持 INP2。直接导入时可附一张 PNG／WebP 静态图。需要保留表情、参数映射或多张静态图时，用 ZIP：在根目录放入 `character.json`、`.inp` 和清单引用的图片，设 `rig_type: "inochi2d"` 和 `inochi2d.model`，按实际模型填写参数映射。另起一个 `id`，导入后就能与内置小Z并列使用。

小Z的外观锚点和六种演出见[小Z角色规范](persona_zhipu_xiaoz.md)：黑狐耳、深色长发与角色右侧银蓝挑染、发带睡眼面罩、颈间银铃、黑白服装和细教杆。从现有待机立绘制作时，以[小Z拆层草稿](../art/templates/xiaoz/README.md)起步。若后续原画另加黑框眼镜，将它作为独立可关闭的配饰；现有待机立绘没有眼镜。

## 1. 给原画师：按运动拆 PSD

- 以待机立绘为准，角色中轴和可见下缘固定，耳尖、教杆摆到极限也不出画。建议原画用 2048 × 3072 的透明画布；六张静态差分同为 1024 × 1536，头顶留约 8%，以膝上构图为准。
- 左右以角色自身为准；图层名唯一，例如 `Eye_L_UpperLid`。同一个会移动的部件合并自己的线、色和固定阴影；会相对移动的部分保持独立。遮挡处补出底图，拉开、转头或抬手时不能露出缺口。
- 保留一份分层原画 PSD 和一份导入 PSD。导入版用 RGB 8 位、透明底，把制作辅助稿放入参考组，不要让它进入运行时纹理。参照官方[材质分离](https://docs.live2d.com/4.2/en/cubism-editor-manual/divide-the-material/)和 [PSD 导入](https://docs.live2d.com/en/cubism-editor-manual/psd-import/)说明。

| 组 | 必拆层 | 动作验收 |
| --- | --- | --- |
| 脸与颈 | 脸轮廓、鼻、左右腮红、颈、下颌阴影 | 头转向板面时，脸颊、发际和领口没有透明裂缝 |
| 刘海与挑染 | 左／中／右刘海，银蓝挑染随其发束；两鬓独立；呆毛独立 | 刘海保留体积，挑染始终在角色右侧，呆毛从发根转动 |
| 后发与尾巴 | 后发内层、外沿、左右长发束；狐尾根／中段／尾尖 | 后发不穿过领口；后发、耳、呆毛和尾尖有各自的物理权重 |
| 狐耳与发饰 | 左右耳的外耳、白内耳、边缘绒毛；发带；睡眼面罩主体与系带 | 耳能独立抬起和垂下，面罩随头部运动，不跟耳尖拉伸 |
| 黑框眼镜（可选配饰） | 左框、右框、鼻桥、左右镜腿、左右镜片反光 | 眼镜随头部变形，反光不遮住眼神；眼镜关闭不留缺口 |
| 左右眼 | 每眼独立：眉、上眼睑／睫毛、下眼睑、眼白、虹膜、竖瞳、高光 | 眼球由眼白裁切，闭眼时看不到眼白或高光；灰蓝半睁仍是默认神态 |
| 嘴 | 上唇、下唇、口腔、上齿、下齿、舌；开口组向口腔裁切 | 说话张合时唇角不裂、牙舌不越界；静音闭口仍保留表情 |
| 躯干与服装 | 肩和胸腹底层、裙装白色胸领的左右领片和胸前褶皱、领结左右与中心结、银铃与铃扣、裙装前后层 | 呼吸轻微带动领结和衣褶；银铃单独摆动，不抖动整件衣服 |
| 双臂与教杆 | 左袖上臂／前臂／手；右袖上臂／前臂／手背／掌／握指；教杆柄、杆身、银环分层 | 右肩、肘、腕各有变形器；教杆绑定握把而非袖口，可从下垂连贯抬到指板位 |

### 九种口型用两条参数布键

以 `ParamMouthOpenY = 0 / 0.5 / 1` 表示闭、半开、全开，以 `ParamMouthForm = -1 / 0 / 1` 表示收圆、中性、展宽，做出这九组组合键。先画齐唇线、口腔、齿和舌在各键的形状，再从闭到开拖动查看插值。课堂口型输入是语音能量，只驱动开合 `ParamMouthOpenY`；嘴形可由表情提供，九个美术关键态不是九类自动音素。

## 2. 给绑定师：参数与课堂动作

1. 在 Cubism Modeling Workspace 导入 PSD，先生成网格，再设躯干、头部、眼与手臂的变形层级。头部转动时先验左右四角，再加狐耳、呆毛、后发、尾尖和银铃的物理摆动。
2. 使用官方[标准参数 ID](https://docs.live2d.com/en/cubism-editor-manual/standard-parameter-list/)：`ParamAngleX/Y/Z`（视线跟随可带动头部）、`ParamEyeBallX/Y`（瞳孔跟随）、`ParamEyeLOpen`／`ParamEyeROpen`（眨眼）、`ParamBreath`（呼吸）、`ParamMouthOpenY`（口型）。将左右眼登记到模型的 `EyeBlink` 组；默认半睁通过眼部形状体现，不靠把打开键压到非标准值。表情和闲置动作不要持续锁死眼球、眨眼或开口参数。
3. 指板表情聚焦黑板方向；可另做一段短动作抬起持杆右臂。前端会跟随黑板目标调整视线，教杆右臂动作由模型预制，并不根据黑板位置计算任意角度的手臂运动。静态差分保留既有教杆动作。
4. 从 Cubism 导出兼容 Cubism 4 的[嵌入用文件](https://docs.live2d.com/en/cubism-editor-manual/export-moc3-motion3-files/)。在 Viewer 检查贴图、物理、九种口型和六种表情后，把表达式加入 `.model3.json` 的 `FileReferences.Expressions`。不把编辑器源文件和 Core 塞入角色 ZIP。

### 六种表情与文件

| 课堂键／`Expressions.Name` | 文件名 | 可见变化 |
| --- | --- | --- |
| `neutral` | `neutral.exp3.json` | 半睁睡眼、狐耳稍垂、教杆自然放低 |
| `explaining` | `explaining.exp3.json` | 眉眼清醒，嘴形略收，常规讲解 |
| `point_board` | `point_board.exp3.json` | 耳尖抬起、眼神集中；可用 `PointBoard` 分组抬教杆 |
| `curious` | `curious.exp3.json` | 略歪头、一侧眉抬高，用于追问 |
| `encouraging` | `encouraging.exp3.json` | 轻微微笑、眼神柔和 |
| `empathetic` | `empathetic.exp3.json` | 眉眼松弛、耳向两侧垂，回到低压姿态 |

## 3. 给工坊：打包并导入

ZIP 解开后应直接看到 `character.json`，或只有一层外包文件夹。以下示例把试制角色取名为小Z（Live2D），使用独立 ID `xiaoz_live2d`，可与内置小Z并列导入。

```text
xiaoz_live2d/
  character.json
  portrait.webp
  sprites/
    neutral.webp
    explaining.webp
    point_board.webp
    curious.webp
    encouraging.webp
    empathetic.webp
  model/
    xiaoz.model3.json
    xiaoz.moc3
    xiaoz.physics3.json
    textures/texture_00.png
    expressions/neutral.exp3.json
    expressions/…其他五种表情
    motions/point_board.motion3.json
```

```json
{
  "id": "xiaoz_live2d",
  "name": "小Z（Live2D）",
  "description": "平时慢半拍，说到推导就利落。",
  "rig_type": "live2d",
  "portrait": "portrait.webp",
  "sprites": {
    "neutral": "sprites/neutral.webp",
    "explaining": "sprites/explaining.webp",
    "point_board": "sprites/point_board.webp",
    "curious": "sprites/curious.webp",
    "encouraging": "sprites/encouraging.webp",
    "empathetic": "sprites/empathetic.webp"
  },
  "live2d": {
    "model": "model/xiaoz.model3.json",
    "expression_map": {
      "neutral": "neutral",
      "explaining": "explaining",
      "point_board": "point_board",
      "curious": "curious",
      "encouraging": "encouraging",
      "empathetic": "empathetic"
    },
    "motion_map": { "point_board": "PointBoard" }
  },
  "voice": {
    "style_prompt": "开场慢半拍，讲推导时紧凑、准确。",
    "catchphrase": "……唔。",
    "forbidden_words": [],
    "minimax_voice_id": ""
  }
}
```

- `live2d.model` 相对角色目录。模型 JSON 中的资源相对模型 JSON 自己的位置，例如表情引用是 `{"Name":"neutral","File":"expressions/neutral.exp3.json"}`。映射值是表情的 **Name** 或动作的**组名**，不是文件名；可省略 `motion_map`，若填写则播放对应分组的第一个动作。普通自建角色可只提交实际具备的表情，模型不能播放时以静态差分回退，最低要求是 `portrait` 与 `sprites.neutral`。
- ZIP 支持 `.json`、`.moc3`、`.png`、`.webp`。不放 PSD、CMO3、脚本、链接、额外音频或隐藏文件；路径用包内正斜杠，不含 `..`、外部 URL 或本机绝对路径。上传总计 32 MiB；ZIP 解压后 96 MiB、最多 256 项，单文件 24 MiB，JSON 512 KiB。封面不超过 2 MiB 时导入前会显示缩略图。
- 进入 **角色工坊 → 创建角色 → Live2D ZIP**，拖入 ZIP。工坊校验包结构并显示角色预览；表单留空为沿用包中设定。导入后在角色库可设为默认老师，也能在建课时单独选用。普通六张差分可直接拖入工坊；使用上述英文键命名即可自动匹配表情。
- 角色落在 `<LH_DATA_DIR>/personas/<id>/`，改本机清单不用重启，重新载入角色或刷新工作台即可读取。工坊不能覆盖、删除内置角色；若要在本机为内置小Z试绑，可手工把完整包放在 `personas/zhipu_xiaoz/`，清单 ID 一并改为 `zhipu_xiaoz`。移开该覆盖目录即可还原。
- `voice` 仅控制课堂措辞及音色。MiniMax 音色 ID 留空时沿用设置；单独为该角色设置的 MiniMax 音色优先于包内配置。ZIP 不存 API Key。

## 4. 在课堂验收

用有授权的 [Cubism SDK for Web](https://www.live2d.com/en/sdk/download/web/) 官方 Core（Cubism 4 R7 或更新版本，且须与模型导出目标兼容）。把其中的 `live2dcubismcore.min.js` 部署到与应用同源的 `/assets/live2d/live2dcubismcore.min.js`；从项目运行时对应位置是 `web/public/assets/live2d/`。仓库不含 Core。Web 或桌面随应用分发前，按 Live2D 的 [发布授权说明](https://www.live2d.com/en/sdk/license/)核对 AI 与可扩展应用的适用条件、Core 和角色素材的发布权。

- 打开课堂，验收六种表情在对话和教杆指点时正确切换；没有特定表情配置的自建角色也应能正常站在画面中。
- 指向黑板两端，瞳孔跟随并在目标清除时回中；导出动作收回教杆后无残留。待机时仍有眨眼与轻微呼吸。
- 放一段已有课堂语音，检查张口随响度变化，结束后闭口；观察暂停和快速换段。静态小头像始终使用封面图。
- 在不加载 Core 或不启用 WebGL 的环境打开同一课堂，应回到静态差分并继续上课。
