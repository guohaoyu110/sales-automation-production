"""Task 4.9: three real-model samples through the workflow.

Samples: two customer-analysis inquiries (customer IDs B204 and cust_001) and one technician-review
inquiry (scenario 4 of the demo). Each sample calls the DeepSeek endpoint configured in .env, and the
real tool functions run over DATA_SOURCE (mock when unset).

Run from the v2 repository root:
    venv/bin/python scripts/run_agent_samples.py
    venv/bin/python scripts/run_agent_samples.py --only technician_FJ60_LS3

Prints one JSON record per sample to stdout. Workflow progress lines go to stderr. The API key and
other .env values are not printed.

The run stops after the first sample with a client-side model error (HTTP 4xx). A rejected request,
such as a tool schema the endpoint does not accept, is reported and not retried.
"""

import argparse
import contextlib
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.agent.graph import process_inquiry  # noqa: E402
from src.runtime.assistants import AgentRuntime, default_agent_runtime  # noqa: E402
from src.runtime.model import ModelReply  # noqa: E402
from src.runtime.outputs import code_sources, evidence_texts, is_verbatim_in  # noqa: E402
from src.utils.config_manager import get_config  # noqa: E402

SAMPLES = [
    {"name": "analysis_B204", "kind": "analysis", "inquiry": "请分析客户 B204 的采购情况"},
    {"name": "analysis_cust_001", "kind": "analysis", "inquiry": "给 cust_001 出一份采购报告"},
    {
        "name": "technician_FJ60_LS3",
        "kind": "technician",
        "inquiry": "我的丰田Land Cruiser FJ60（1985年）已经换装了LS3 V8发动机，想买一个标准散热器，能直接装上吗？",
    },
]

STOP_ERROR_TYPES = {"ModelClientError", "ModelResponseError"}
# Task 4.10 diagnostics: when the technician final answer fails schema validation, its raw text goes here.
TECH_RAW_LOG_PATH = Path("/tmp/tech_sample_4_10_raw.txt")


class RecordingModel:
    """Passes each call to the real chat model and keeps the reply, so the raw final text can be logged."""

    def __init__(self, inner) -> None:
        self._inner = inner
        self.replies: list[ModelReply] = []

    @property
    def model_name(self) -> str:
        return self._inner.model_name

    def complete(self, messages, tools, timeout_s: float) -> ModelReply:
        reply = self._inner.complete(messages, tools, timeout_s)
        self.replies.append(reply)
        return reply


def write_raw_log(sample: dict, agent_failure: dict, recorder: RecordingModel) -> None:
    """Write the raw text of the last model reply, the final call, with the validation failure."""
    final = recorder.replies[-1] if recorder.replies else None
    text = (final.content if final is not None else None) or "(no text)"
    api_key = get_config().llm.api_key
    if api_key:
        text = text.replace(api_key, "<redacted>")
    TECH_RAW_LOG_PATH.write_text(
        f"sample: {sample['name']}\n"
        f"failure: {agent_failure.get('error_type')} at {agent_failure.get('node')}: "
        f"{agent_failure.get('message')}\n"
        f"final call tool_calls requested: {len(final.tool_calls) if final is not None else 0}\n"
        f"--- raw model text ---\n{text}\n",
        encoding="utf-8",
    )


def summarize(sample: dict, state: dict, seconds: float) -> dict:
    agent = state.get("agent_output") or {}
    model_calls = agent.get("model_calls") or []
    record = {
        "sample": sample["name"],
        "inquiry": sample["inquiry"],
        "task_type": state.get("task_type"),
        "mode": state.get("mode"),
        "route_decision": state.get("route_decision"),
        "status": state.get("status"),
        "failure": state.get("failure"),
        "agent_status": agent.get("status"),
        "agent_result_kind": agent.get("kind"),
        "workflow_seconds": round(seconds, 2),
        "tool_chain": [
            {
                "seq": entry["seq"],
                "tool": entry["tool_name"],
                "ok": entry["ok"],
                "error_type": entry["error_type"],
                "duration_ms": entry["duration_ms"],
            }
            for entry in agent.get("tool_log", [])
        ],
        "model_calls": [
            {
                "attempt": call["attempt"],
                "status": call["status"],
                "error_type": call["error_type"],
                "model": call["model"],
                "latency_ms": call["latency_ms"],
                "prompt_tokens": call["prompt_tokens"],
                "completion_tokens": call["completion_tokens"],
                "tool_calls_requested": call["tool_calls"],
            }
            for call in model_calls
        ],
        "agent_totals": {
            "model_calls": len(model_calls),
            "prompt_tokens": agent.get("prompt_tokens"),
            "completion_tokens": agent.get("completion_tokens"),
            "agent_elapsed_ms": agent.get("elapsed_ms"),
        },
        "transitions": [
            f"{t['from']} -> {t['to']} ({t['reason']})" for t in agent.get("transitions", [])
        ],
    }
    if sample["kind"] == "analysis":
        record["sales_analysis_output"] = next(
            (r.output for r in state.get("tool_results", []) if r.tool_name == "sales_analysis"), None
        )
        record["report"] = state.get("final_output")
    else:
        prefill = agent.get("result") or None
        record["prefill_result"] = prefill
        record["prefill_codes"] = [
            {
                "field": field,
                "code": code,
                "in_successful_tool_outputs": sorted({
                    result.tool_name for result in state.get("tool_results", [])
                    if result.ok and is_verbatim_in(code, evidence_texts([result]))
                }),
            }
            for field, code in code_sources(prefill or {})
        ]
        record["phase1_extraction_note"] = (
            "The phase-1 parameter extraction call runs before the agent. It is not instrumented, "
            "so its tokens and latency are not in the agent totals."
        )
    return record


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run the task 4.9 real-model samples.")
    parser.add_argument(
        "--only", choices=[s["name"] for s in SAMPLES], help="run one sample by name instead of all three"
    )
    args = parser.parse_args(argv)
    selected = [s for s in SAMPLES if args.only is None or s["name"] == args.only]

    records = []
    for sample in selected:
        started = time.monotonic()
        with contextlib.redirect_stdout(sys.stderr):
            runtime = default_agent_runtime()
            recorder = RecordingModel(runtime.model)
            agent_runtime = AgentRuntime(
                model=recorder,
                invoke_tool=runtime.invoke_tool,
                policy=runtime.policy,
                clock=runtime.clock,
                sleep=runtime.sleep,
            )
            state = process_inquiry(sample["inquiry"], agent_runtime=agent_runtime)
        seconds = time.monotonic() - started
        record = summarize(sample, state, seconds)
        records.append(record)
        agent_failure = (state.get("agent_output") or {}).get("failure") or {}
        if sample["kind"] == "technician" and agent_failure.get("error_type") == "OutputValidationError":
            write_raw_log(sample, agent_failure, recorder)
            print(f"Raw final model text written to {TECH_RAW_LOG_PATH}", file=sys.stderr)
        print(json.dumps(record, ensure_ascii=False, indent=2, default=str))
        sys.stdout.flush()

        errors = [call for call in record["model_calls"] if call["error_type"] in STOP_ERROR_TYPES]
        if errors:
            print(
                f"STOP: {sample['name']} got a client error from the model endpoint "
                f"({errors[0]['error_type']}). Remaining samples were not run.",
                file=sys.stderr,
            )
            return 1

    total_calls = sum(r["agent_totals"]["model_calls"] for r in records)
    print(f"Samples run: {len(records)}; agent model calls: {total_calls}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
