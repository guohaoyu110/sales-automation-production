"""
SPIKE（任务 0.5）：DeepSeek 带 tools 参数的真实调用，记录响应结构。

只输出字段名、字段类型、工具名、usage 的数值和 tool_calls 参数的键名与类型。
不输出 message.content 的文本，不输出 tool_calls 参数的值，不打印或保存 API Key。
API Key 通过 src/utils/config_manager.py 读取（来自项目根目录 .env）。

运行（在 v2 仓库根目录）：
    venv/bin/python spikes/deepseek_tools_spike.py
"""

import json
import os
import sys
import time

import httpx

SPIKE_DIR = os.path.dirname(os.path.abspath(__file__))
REPO_ROOT = os.path.abspath(os.path.join(SPIKE_DIR, ".."))
sys.path.insert(0, REPO_ROOT)
sys.path.insert(0, SPIKE_DIR)

from src.utils.config_manager import get_config  # noqa: E402
from schema_helper_spike import DESCRIPTION, FitmentLookupInput, openai_tool_from_model  # noqa: E402

cfg = get_config().llm


def scrub(text: str) -> str:
    """错误信息里若出现密钥，替换为占位符。"""
    return text.replace(cfg.api_key, "<API_KEY_REDACTED>") if cfg.api_key else text


def type_of(v) -> str:
    if v is None:
        return "null"
    if isinstance(v, bool):
        return "bool"
    if isinstance(v, int):
        return "int"
    if isinstance(v, float):
        return "float"
    if isinstance(v, str):
        return "str"
    if isinstance(v, list):
        return "list"
    if isinstance(v, dict):
        return "object"
    return type(v).__name__


def fields(obj: dict) -> dict:
    return {k: type_of(v) for k, v in obj.items()}


def main():
    tool = openai_tool_from_model(FitmentLookupInput, "fitment_lookup", DESCRIPTION)
    payload = {
        "model": cfg.model,
        "messages": [
            {"role": "system", "content": "你是汽车零件适配助手。需要查询车型适配时调用 fitment_lookup 工具。"},
            {"role": "user", "content": "1978年丰田FJ40的车身面板，帮我查一下适配。"},
        ],
        "tools": [tool],
        "tool_choice": "auto",
        "temperature": cfg.temperature,
        "max_tokens": 200,
    }
    url = cfg.base_url.rstrip("/") + "/chat/completions"
    headers = {"Authorization": f"Bearer {cfg.api_key}", "Content-Type": "application/json"}

    start = time.time()
    try:
        resp = httpx.post(url, headers=headers, json=payload, timeout=30.0)
    except httpx.HTTPError as e:
        print("NETWORK_ERROR:", scrub(f"{type(e).__name__}: {e}"))
        sys.exit(2)
    elapsed = time.time() - start

    print("http_status:", resp.status_code)
    print("latency_s:", round(elapsed, 2))
    if resp.status_code >= 400:
        print("HTTP_ERROR body (truncated):", scrub(resp.text[:300]))
        sys.exit(3)

    data = resp.json()
    print("top-level fields:", fields(data))
    print("object:", data.get("object"), "| model:", data.get("model"))

    choices = data.get("choices") or []
    print("len(choices):", len(choices))
    c0 = choices[0]
    print("choices[0] fields:", fields(c0))
    print("finish_reason:", c0.get("finish_reason"))

    msg = c0["message"]
    print("message fields:", fields(msg))
    print("message.role:", msg.get("role"))
    content = msg.get("content")
    print("message.content type:", type_of(content), "| length:", len(content) if isinstance(content, str) else None)

    tool_calls = msg.get("tool_calls") or []
    print("len(message.tool_calls):", len(tool_calls))
    for i, tc in enumerate(tool_calls):
        print(f"tool_calls[{i}] fields:", fields(tc))
        print(f"tool_calls[{i}].type:", tc.get("type"))
        fn = tc.get("function") or {}
        print(f"tool_calls[{i}].function fields:", fields(fn))
        print(f"tool_calls[{i}].function.name:", fn.get("name"))
        args = fn.get("arguments")
        print(f"tool_calls[{i}].function.arguments type:", type_of(args))
        try:
            parsed = json.loads(args)
            keys = fields(parsed) if isinstance(parsed, dict) else None
            print(f"tool_calls[{i}].function.arguments json_parse: ok, top-level type={type_of(parsed)}, keys={keys}")
        except (TypeError, json.JSONDecodeError) as e:
            print(f"tool_calls[{i}].function.arguments json_parse: failed ({type(e).__name__})")

    usage = data.get("usage") or {}
    print("usage fields:", fields(usage))
    print("usage values:", {k: v for k, v in usage.items() if isinstance(v, (int, float))})
    for k, v in usage.items():
        if isinstance(v, dict):
            print(f"usage.{k} fields:", fields(v))


if __name__ == "__main__":
    main()
