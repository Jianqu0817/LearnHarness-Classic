# 手机直连模型与检索

在设置里选择协议、服务地址和主模型，再填写自己的密钥。测试会向主模型发出两次小请求：先接收非空正文，再让模型调用 `whiteboard_patch` 写入 `OK`。服务商可能计费。两次都通过才会替换旧配置；测试不会发送课程资料，也不会验证其他模型或搜索服务。

- [OpenAI Chat Completions](https://platform.openai.com/docs/api-reference/chat/create)：示例 `https://api.openai.com/v1`。根地址自动补 `/v1/chat/completions`，带路径的地址补 `/chat/completions`。
- [Anthropic Messages](https://platform.claude.com/docs/en/build-with-claude/streaming)：示例 `https://api.anthropic.com`，或兼容网关的 `…/anthropic`。自动补 `/v1/messages`，已有 `/v1` 时只补 `/messages`。
- 两种协议均接受完整接口地址。只支持 HTTPS，例外是无密钥的 `http://127.0.0.1` 或 `http://localhost`，指手机自身。地址里不要填密钥。请求不会跟随重定向或自动重试。
- 强、经济、视觉模型与主模型共用协议、地址、密钥；留空就用主模型。发送图片时，所选模型需支持图像输入。
- 模型服务收到当前任务的提示、对话内容、引用和选用的图片。配置使用 [Android Keystore](https://developer.android.com/privacy-and-security/keystore) 管理的 AES-GCM 密钥加密，写入应用的 `noBackupFilesDir`，不随课程备份迁移。清除配置会删除密文及对应的本机加密密钥，不会撤销服务商签发的 API Key。

## 公开检索

**已知 arXiv 编号时，直接输入 `arXiv:1706.03762`、`1706.03762` 或 arXiv 摘要页、PDF 链接。** 应用只把编号发给 [arXiv 的 `id_list` 接口](https://info.arxiv.org/help/api/user-manual.html)，不调用网页搜索，不下载 PDF。指定 `v1` 等版本时只接受该版本；不指定时使用返回的版本。日期取首次提交日，不用最近修订日。

不知道编号时可输入完整原题，例如 `Attention Is All You Need`。应用优先显示同名论文摘要，再显示相关网页。普通主题搜索会穿插网页片段和学术摘要，检索结果不代表查阅过全文。

除编号直查外，联网检索会将关键词发给下列来源，只输入可公开的内容。

| 搜索设置 | 网页来源 |
| --- | --- |
| 均留空 | [DuckDuckGo HTML](https://duckduckgo.com/duckduckgo-help-pages/features/non-javascript) 和[维基百科](https://www.mediawiki.org/wiki/API:REST_API/Reference) |
| SearXNG 地址 | [SearXNG](https://docs.searxng.org/dev/search_api.html) 实例根地址或 `/search`，需启用 JSON；不使用密钥 |
| Tavily 密钥 | [Tavily Search](https://docs.tavily.com/documentation/api-reference/endpoint/search) 官方接口，消耗该账号额度 |

各模式还会查询 [OpenAlex](https://developers.openalex.org/)。英文题名和含英文关键词的查询也会检索 arXiv；纯中文查询使用中文维基百科（默认网页模式）和 OpenAlex 等来源。网页和论文都不使用模型密钥。已配置的自选网页服务不可用时，不把查询转发给另一家网页引擎；仍可使用学术来源。部分服务会限流或要求人机验证，搜不到论文时可改用简短的英文术语。

## 原生桥约定

`Network.execute` 在后台阻塞执行。模型和检索各自最多一个任务。`cancel()` 取消当前网络操作（含检索），`cancelSearch()` 仅取消检索。连接测试的两次模型调用共用同一个取消信号。

- `config.get` 返回 `ready/baseUrl/protocol/model/strong/cheap/vision/searchUrl/hasKey/hasSearchKey`，不返回密钥值。`config.clear` 删除配置。
- `config.test` 接收完整表单，成功多返回两次请求总耗时 `latencyMs`。空 `apiKey` 仅在规范化后的地址及协议均相同时沿用旧值。空 `searchKey` 且无 SearXNG 地址时沿用旧 Tavily 密钥。显式删除用 `deleteApiKey`、`deleteSearchKey` 布尔值；改用 SearXNG 后不会保留旧 Tavily 密钥。
- `model.complete` 使用 `ui/src/ports.ts` 的请求、响应结构。帧回调在未指定工具时只传正文，有工具时只传参数片段。执行动作必须以最终 `call` 和教学层的字段校验为准。
- `search` 只接收 `query`，返回 `hits`，部分来源失败时可带 `warning`。检索器不访问搜索结果中的任意链接。
