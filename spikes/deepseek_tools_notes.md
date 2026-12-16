# 任务 0.5 记录：DeepSeek 带 tools 参数的调用结构

运行命令（v2 仓库根目录）：

```
venv/bin/python -W error spikes/deepseek_tools_spike.py
```

脚本：`spikes/deepseek_tools_spike.py`。工具描述由 `spikes/schema_helper_spike.py` 的 `openai_tool_from_model(FitmentLookupInput, ...)` 生成。
只记录字段名、类型、工具名、usage 数值和 tool_calls 参数的键名。不记录 message.content 的文本，也不记录 tool_calls 参数的值。

## 结果

- HTTP 200，单次调用延迟约 0.6 秒。
- 请求的模型为 `deepseek-chat`，响应中的 `model` 字段为 `deepseek-flash`。以后比较模型版本时以响应字段为准。
- `finish_reason` 为 `tool_calls`。

## 响应结构

顶层字段：`id`(str)、`object`(str)、`created`(int)、`model`(str)、`choices`(list)、`usage`(object)、`system_fingerprint`(str)。

`choices[0]` 字段：`index`(int)、`message`(object)、`logprobs`(null)、`finish_reason`(str)。

`choices[0].message` 字段：`role`(str)、`content`(str)、`tool_calls`(list)。tool_calls 位于 `choices[0].message.tool_calls`。调用工具时 content 仍为字符串。

`tool_calls[i]` 字段：`index`(int)、`id`(str)、`type`(str，值为 `function`)、`function`(object)。

`tool_calls[i].function` 字段：`name`(str)、`arguments`(str)。arguments 是 JSON 字符串，需要自行 `json.loads`。本次解析成功，顶层为对象，键为 `make`(str)、`model`(str)、`year`(int)、`part_type`(str)。

## usage 字段

| 字段 | 类型 | 本次数值 |
| --- | --- | --- |
| prompt_tokens | int | 462 |
| completion_tokens | int | 111 |
| total_tokens | int | 573 |
| prompt_tokens_details | object，内含 `cached_tokens`(int) | - |
| prompt_cache_hit_tokens | int | 0 |
| prompt_cache_miss_tokens | int | 462 |

DeepSeek 特有字段是 `prompt_cache_hit_tokens` 和 `prompt_cache_miss_tokens`。`prompt_tokens_details.cached_tokens` 是 OpenAI 兼容字段。

## 对设计的影响

- 工具调用解析路径为 `choices[0].message.tool_calls[i].function`，arguments 需要 JSON 解析并校验。
- Token 统计应同时读取 `usage.prompt_tokens`、`completion_tokens`、`total_tokens`。缓存命中数可用 `prompt_cache_hit_tokens`，缺失时按 0 处理。
- 响应中的 `model` 与请求值可能不同，追踪中应同时记录请求模型和响应模型。

## 密钥

本记录和脚本都不包含 API Key。脚本通过 `src/utils/config_manager.py` 读取 `.env`，错误输出会把密钥替换为 `<API_KEY_REDACTED>`。
