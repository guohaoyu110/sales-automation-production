"""
SPIKE（任务 0.3）：langsmith.traceable 与当前依赖共存，并观察追踪开关的行为。

本脚本把 LANGSMITH_ENDPOINT 指向本机的捕获服务（127.0.0.1），
因此"是否尝试导出"可以直接观察，且不会把数据发送到 LangSmith 云端。

观察的模式：
- off：没有任何追踪相关环境变量。装饰后的函数应正常返回，不产生任何导出请求。
- on-nokey：LANGSMITH_TRACING=true，没有 API Key。记录是否产生导出请求、请求头是否带 x-api-key、
  以及是否产生警告。

运行：
    venv/bin/python spikes/langsmith_tracing_spike.py
"""

import json
import os
import subprocess
import sys
import threading
import warnings
from http.server import BaseHTTPRequestHandler, HTTPServer

TRACING_VARS = [
    "LANGSMITH_TRACING", "LANGSMITH_TRACING_V2", "LANGCHAIN_TRACING_V2", "LANGCHAIN_TRACING",
    "LANGSMITH_API_KEY", "LANGCHAIN_API_KEY", "LANGSMITH_ENDPOINT", "LANGCHAIN_ENDPOINT",
]


def child(mode: str):
    """子进程：在指定模式下调用装饰后的函数。"""
    from langsmith import traceable

    @traceable(name="spike_model_call")
    def fake_model_call(x: int) -> dict:
        return {"doubled": x * 2}

    with warnings.catch_warnings(record=True) as w:
        warnings.simplefilter("always")
        value = fake_model_call(21)
        # 追踪在后台线程批量导出，等待一段时间以便观察请求
        import time
        time.sleep(4)
    print("RESULT " + json.dumps({
        "mode": mode,
        "value": value,
        "warnings": sorted({x.category.__name__ for x in w}),
    }))


class Capture(BaseHTTPRequestHandler):
    hits: list = []

    def _record(self):
        length = int(self.headers.get("Content-Length") or 0)
        if length:
            self.rfile.read(length)
        Capture.hits.append({
            "method": self.command,
            "path": self.path,
            "has_api_key_header": "x-api-key" in {k.lower() for k in self.headers.keys()},
        })
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(b"{}")

    do_POST = _record
    do_GET = _record
    do_PATCH = _record

    def log_message(self, *args):
        return


def run_mode(mode: str, endpoint: str) -> dict:
    env = {k: v for k, v in os.environ.items() if k not in TRACING_VARS}
    env["LANGSMITH_ENDPOINT"] = endpoint
    if mode == "on-nokey":
        env["LANGSMITH_TRACING"] = "true"
    proc = subprocess.run(
        [sys.executable, __file__, "--child", mode],
        env=env, capture_output=True, text=True, timeout=60,
    )
    result_line = next((ln for ln in proc.stdout.splitlines() if ln.startswith("RESULT ")), None)
    return {
        "exit": proc.returncode,
        "result": json.loads(result_line[len("RESULT "):]) if result_line else None,
        "stderr_tail": proc.stderr.strip().splitlines()[-3:],
    }


def main():
    server = HTTPServer(("127.0.0.1", 0), Capture)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    endpoint = f"http://127.0.0.1:{server.server_address[1]}"
    print(f"capture endpoint: {endpoint}")

    all_ok = True
    for mode in ["off", "on-nokey"]:
        Capture.hits.clear()
        out = run_mode(mode, endpoint)
        hits = list(Capture.hits)
        r = out["result"] or {}
        print(f"\n== mode={mode}")
        print(f"  child exit={out['exit']}, value={r.get('value')}, warnings={r.get('warnings')}")
        print(f"  export requests received={len(hits)}, sample={hits[:2]}")
        if out["stderr_tail"]:
            print(f"  stderr tail={out['stderr_tail']}")
        ok = out["exit"] == 0 and r.get("value") == {"doubled": 42}
        all_ok = all_ok and ok
        if mode == "off":
            all_ok = all_ok and len(hits) == 0

    server.shutdown()
    print("\nRESULT:", "ALL PASS" if all_ok else "FAILURES PRESENT")
    raise SystemExit(0 if all_ok else 1)


if __name__ == "__main__":
    if len(sys.argv) == 3 and sys.argv[1] == "--child":
        child(sys.argv[2])
    else:
        main()
