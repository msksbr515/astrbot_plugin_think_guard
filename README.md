# astrbot_plugin_think_guard

**Think Guard · 推理模型防吞消息与思考净化插件（适用于 AstrBot >= 4.29.0）**

解决推理模型（如 DeepSeek、QwQ 等）在长上下文或高负载下因思考标签异常引发的两大顽疾，并在**写入对话历史与发送消息之前**完成拦截处理，从根源阻断上下文雪球污染。

---

## 为什么需要它？

在 AstrBot 中使用开启了深度思考的 OpenAI 兼容模型（且关闭 `display_reasoning_text`）时，常遇到两类问题：

1. **静默吃消息（丢了 `</think>`）**：模型把最终要发给用户的回复直接写进了 `reasoning_content`，导致 `content` 为空且无工具调用。AstrBot 认为存在 `reasoning_content` 而不抛空输出异常，过滤思考后正文为空，结果**静默吞掉整条回复**；更糟的是，这条「仅思考、无正文」的残缺记录会被写进对话历史，诱导模型后续越漏越频。
2. **思考过程泄漏到正文（丢了 `<think>` 或发生复读退化）**：模型把思考草稿、`<think>...</think>` 裸标签，或 `Good. / One. / Output. / Done. / Final.` 重复循环直接吐进正文，不仅影响聊天体验，还会留在历史记录中持续污染后续轮次。

**与传统「发送前过滤」插件的区别**：本插件直接拦截 `ProviderOpenAIOfficial` 的 `text_chat` 与 `text_chat_stream`，在 AstrBot 将响应持久化到对话数据库**之前**就完成重试、兜底提取和净化，真正做到**不漏发、不污染历史**。

---

## 核心特性

- **空正文自动重试**：识别「`reasoning_content` 非空 + `completion_text` 为空 + 无工具调用」的异常响应，自动重发请求（默认最多 2 次，可配置 0~5 次）。
- **流式 & 非流式双支持**：同时覆盖 `text_chat` 与 `text_chat_stream`。正常流式输出零缓冲实时透传；仅流出了思考分片、零正文分片时自动静默重试，并在最终汇总帧入库前完成清洗。
- **思考区兜底提取**：重试耗尽后若正文仍为空，可按内置或自定义正则从 `reasoning_content` 末尾挽救出最终正文，最大限度避免丢消息。
- **入库前正文净化**：
  - 自动剥离正文中裸露的 `<think>...</think>` / `<thinking>...</thinking>` 及孤立闭合标签；
  - 可选开启针对 DeepSeek 等推理模型长上下文常见的 `Good.` 草稿前缀剥离与多段复读退化截断；
  - 支持在 WebUI 配置自定义提取正则与清洗正则列表，以及按模型名关键词精准过滤生效范围。
- **安全不干扰工具调用**：带 `tool_calls` 或错误响应的回合自动放行，不误重试、不破坏 Agent 工具链。
- **运行状态指令**：发送 `/think_guard` 随时查看当前生效配置与拦截/重试/清洗统计。

---

## 配置说明（WebUI 可视化配置）

安装后可在 AstrBot WebUI 的插件配置页调整以下选项（默认配置开箱即用）：

| 配置项 | 类型 | 默认值 | 说明 |
| :--- | :---: | :---: | :--- |
| `enable` | bool | `true` | 总开关 |
| `max_empty_retries` | int | `2` | 空正文且有思考内容时的最大自动重试次数（0~5） |
| `enable_stream_guard` | bool | `true` | 是否同时保护流式响应（`text_chat_stream`） |
| `enable_reasoning_rescue` | bool | `true` | 重试耗尽后是否尝试从思考区兜底提取正文 |
| `enable_text_sanitize` | bool | `true` | 是否清洗泄漏到正文的思考内容与复读循环 |
| `strip_literal_think_tags` | bool | `true` | 是否剥离裸露的 `<think>` / `<thinking>` 标签块 |
| `enable_good_delimiter_rules` | bool | `true` | 是否启用 `Good.` 草稿分隔与复读截断规则 |
| `model_filter` | string | `""` | 仅对模型名包含指定关键词的请求生效（逗号分隔，留空为全部） |
| `custom_rescue_regex` | string | `""` | 自定义兜底提取正则（需含 2 个捕获组：思考、正文） |
| `custom_strip_regexes` | list | `[]` | 自定义正文清洗正则列表 |

---

## 指令

- `/think_guard`：查看当前防护配置及本次启动后的拦截统计（已检查次数、空正文重试次数、重试恢复次数、兜底提取次数、泄漏清洗次数）。

---

## 安装

1. 在 AstrBot WebUI → 插件市场搜索 `astrbot_plugin_think_guard` 安装，或直接填入本仓库地址安装：
   `https://github.com/msksbr515/astrbot_plugin_think_guard`
2. 启用插件即可生效，无需重启主程序；如需调整规则可在插件配置页修改后保存。

## 许可协议

[MIT License](LICENSE)
