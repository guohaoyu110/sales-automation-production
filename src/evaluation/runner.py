"""离线评测运行器（任务 8.2，Requirement 9.2）。

默认运行不调用真实模型：
- 参数提取使用第一阶段的规则降级提取（LLMService._fallback_extraction）。运行过参数提取节点的用例 extraction 为 "rule"；
  追问与客户分析不经过该节点，extraction 为 "不适用"（判断依据是追踪中是否有 parameter_extraction 的节点事件）。
  注入方式：运行期间把 src.agent.graph.get_llm_service 替换为 RuleExtractor，运行结束后恢复。
  ParameterExtractionNode 在建图时读取该名字，因此替换必须覆盖 process_inquiry 的整个调用。
- 每条用例的 extraction_failure 为 null（规则提取不会失败）。若参数提取失败，记录来自追踪中的失败事件
  （节点 parameter_extraction，见 src/agent/graph.py），包含错误类型与脱敏后的摘要。
- agent 模型使用 UnavailableChatModel：每次调用都抛出不可重试的 ModelTransportError，不访问网络。
  agent 节点因此降级，默认运行中 agent 用例的工具调用次数为 0，token 为 0。工具选择准确率
  反映这一点，不能当作真实模型的表现。

--real-model（默认关闭，本任务未运行）：参数提取走 LLMService（DeepSeek），agent 使用 default_agent_runtime()。
这时运行过参数提取节点的用例 extraction 为 "llm"；若 LLMService 降级为规则提取（追踪中有 extraction_mode 为 rule 的 parameter_extraction 失败事件），则为 "rule (fallback)"。
模型返回非字符串字段（任务 4.15）也会记录失败事件，但 extraction 仍为 "llm"，extraction_failure 中可见该记录。

用法：
    venv/bin/python -m src.evaluation.runner                   # 默认运行，输出 JSON 与文字摘要，不写文件
    venv/bin/python -m src.evaluation.runner --write-report    # 同时写入 eval/reports/<run_name>.json 与 .md（任务 8.4）
    venv/bin/python -m src.evaluation.runner --real-model      # 真实模型，需要 .env 中的配置

报告文件由 src/evaluation/report.py 写入，只在 --write-report 时写。本模块不设阈值，不根据指标设置退出码。
延迟为每条用例 process_inquiry 调用的挂钟时间（time.perf_counter），包含建图时间。
"""

import argparse
import contextlib
import io
import json
import time
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Sequence

from src.agent import graph as graph_module
from src.agent.graph import STATUS_BY_ROUTE, process_inquiry
from src.agent.llm_service import ExtractionOutcome, LLMService
from src.agent.state import RouteDecision
from src.evaluation import metrics
from src.evaluation.cases import PHASE1_CASES, EvalCase
from src.evaluation.report import write_report
from src.routing.router import TaskType
from src.runtime.assistants import AgentRuntime, default_agent_runtime
from src.runtime.model import ModelTransportError
from src.runtime.policy import AgentPolicy, allowed_tools_for
from src.runtime.tool_backend import shared_tool_backend
from src.runtime.tool_invoker import as_invoker
from src.utils.config_manager import get_config

SOURCE = "phase-1 synthetic cases, written by the author; 25 cases after task 8.1"
CASES_FILE = "src/evaluation/cases.py"
THRESHOLD_NOTE = (
    "Thresholds are not set in this phase. They will be set after real-run data is available "
    "(Requirement 9.5 is pending)."
)
# 参数提取节点名，与 src/agent/graph.py 中的 ParameterExtractionNode 追踪节点名一致
PARAMETER_EXTRACTION_NODE = "parameter_extraction"
# extraction 标签：追问与客户分析不经过参数提取节点，标注为不适用（任务 4.14）
NOT_APPLICABLE_EXTRACTION = "不适用"
# 客户分析（analysis_report）不在 STATUS_BY_ROUTE 中：它的终态由 Agent 运行结果决定（AnalysisAgentEntryNode）。
# 期望终态写为 completed，依据见 eval/expected_cases_v2.md 的说明 3。
ANALYSIS_EXPECTED_STATUS = "completed"
# Agent run statuses (src/runtime/subgraph.py). A degraded or takeover run is not a completion (task 8.9).
AGENT_COMPLETED = "completed"
AGENT_DEGRADED = "degraded"
AGENT_TAKEOVER = "waiting_takeover"


def expected_status_for(route: str) -> str:
    """期望终态。STATUS_BY_ROUTE 没有的路由只有 analysis_report，使用 ANALYSIS_EXPECTED_STATUS。"""
    if route == RouteDecision.ANALYSIS_REPORT:
        return ANALYSIS_EXPECTED_STATUS
    return STATUS_BY_ROUTE[route]


class RuleExtractor(LLMService):
    """第一阶段的规则降级提取，作为参数提取服务。不访问网络。extract_vehicle_params 经由此方法返回。"""

    def extract_with_outcome(self, inquiry_text: str) -> ExtractionOutcome:
        return ExtractionOutcome(params=self._fallback_extraction(inquiry_text), mode="rule")


class UnavailableChatModel:
    """默认运行的 agent 模型。每次调用都抛出不可重试的错误，不访问网络。"""

    model_name = "unavailable"

    def complete(self, messages, tools, timeout_s):
        raise ModelTransportError("agent model is not called in the default evaluation run")


@contextlib.contextmanager
def _rule_extraction():
    """在代码块内把参数提取服务换成 RuleExtractor，块结束后恢复原来的函数。"""
    extractor = RuleExtractor()
    original = graph_module.get_llm_service
    graph_module.get_llm_service = lambda: extractor
    try:
        yield
    finally:
        graph_module.get_llm_service = original


def _default_runtime() -> AgentRuntime:
    policy = AgentPolicy.from_env()
    return AgentRuntime(
        model=UnavailableChatModel(),
        invoke_tool=as_invoker(shared_tool_backend(), policy.tool_timeout_s),
        policy=policy,
    )


def extraction_failure_of(events: Sequence[Dict[str, Any]]) -> Optional[Dict[str, str]]:
    """The parameter extraction failure in a run's trace as {"error_type", "message"}, or None if extraction did not fail."""
    for event in events:
        if event["kind"] == "failure" and event["node"] == PARAMETER_EXTRACTION_NODE:
            return {"error_type": event["error_type"], "message": event["message"]}
    return None


def extraction_fell_back(events: Sequence[Dict[str, Any]]) -> bool:
    """True when a parameter extraction failure in the trace ran the rule fallback.

    A field issue (task 4.15) is also recorded as a failure event, but the model's params were kept, so it is
    not a fallback. Only events with extraction_mode "rule" count.
    """
    return any(
        event["kind"] == "failure" and event["node"] == PARAMETER_EXTRACTION_NODE
        and event.get("extraction_mode") == "rule"
        for event in events
    )


def extraction_ran(events: Sequence[Dict[str, Any]]) -> bool:
    """True when the parameter extraction node was entered in this run's trace."""
    return any(
        event["kind"] == "node_enter" and event["node"] == PARAMETER_EXTRACTION_NODE for event in events
    )


def run_case(case: EvalCase, runtime: AgentRuntime, *, real_model: bool) -> Dict[str, Any]:
    """运行一条用例，记录指标需要的字段。process_inquiry 的标准输出被捕获，不打印到终端。

    提取失败的原因不从标准输出读取，而是从追踪的失败事件读取，并保存在 extraction_failure 中。
    """
    started = time.perf_counter()
    with contextlib.redirect_stdout(io.StringIO()):
        state = process_inquiry(case.inquiry, agent_runtime=runtime)
    latency_ms = (time.perf_counter() - started) * 1000

    events = state.get("trace_events") or []
    extraction_failure = extraction_failure_of(events)
    # The label comes from the trace: a case that never entered the extraction node is not applicable,
    # whatever its type. Follow-up and analysis cases do not enter it.
    if not extraction_ran(events):
        extraction = NOT_APPLICABLE_EXTRACTION
    elif not real_model:
        extraction = "rule"
    else:
        extraction = "rule (fallback)" if extraction_fell_back(events) else "llm"

    agent = state.get("agent_output") or {}
    # Calls the degrade step made on its own (phase "degrade") are not tool choices by the agent.
    called = [entry["tool_name"] for entry in agent.get("tool_log", []) if entry.get("phase", "agent") != "degrade"]
    expected_status = expected_status_for(case.phase1_route)
    tool_selection = None
    if case.expected_tools is not None:
        allowlist = allowed_tools_for(case.expected_task_type)
        tool_selection = metrics.tool_selection_correct(case.expected_tools, called, allowlist)

    # A run that used the agent counts as complete only when the agent completed. A degraded or
    # takeover agent run is not a completion, even if the workflow ended in the expected status.
    agent_status = agent.get("status")
    agent_completed = agent_status in (None, AGENT_COMPLETED)
    task_completed = state.get("status") == expected_status and agent_completed
    if agent_status in (AGENT_DEGRADED, AGENT_TAKEOVER):
        completion = agent_status
    else:
        completion = "completed" if task_completed else "not_completed"

    return {
        "id": case.id,
        "category": case.category,
        "inquiry": case.inquiry,
        "extraction": extraction,
        "extraction_failure": extraction_failure,
        "expected_task_type": case.expected_task_type,
        "actual_task_type": state.get("task_type"),
        "task_type_correct": state.get("task_type") == case.expected_task_type,
        "phase1_route": case.phase1_route,
        "actual_route": state.get("route_decision"),
        "route_label_correct": state.get("route_decision") == case.phase1_route,
        "expected_status": expected_status,
        "actual_status": state.get("status"),
        "agent_status": agent_status,
        "completion": completion,
        "task_completed": task_completed,
        "expected_tools": list(case.expected_tools) if case.expected_tools is not None else None,
        "called_tools": called,
        "tool_selection_correct": tool_selection,
        "tool_calls": agent.get("tool_calls_used", 0),
        "model_calls": list(agent.get("model_calls", [])),
        "failure": state.get("failure"),
        "latency_ms": round(latency_ms, 1),
    }


def _mismatches(row: Dict[str, Any]) -> List[Dict[str, Any]]:
    found = []
    if not row["task_type_correct"]:
        found.append({"id": row["id"], "check": "task_type",
                      "expected": row["expected_task_type"], "actual": row["actual_task_type"]})
    if not row["route_label_correct"]:
        found.append({"id": row["id"], "check": "route_label",
                      "expected": row["phase1_route"], "actual": row["actual_route"]})
    if not row["task_completed"]:
        actual = row["actual_status"]
        if row.get("agent_status") not in (None, AGENT_COMPLETED):
            actual = f"{actual} (agent {row['agent_status']})"
        found.append({"id": row["id"], "check": "task_completion",
                      "expected": row["expected_status"], "actual": actual})
    if row["tool_selection_correct"] is False:
        found.append({"id": row["id"], "check": "tool_selection",
                      "expected": row["expected_tools"], "actual": row["called_tools"]})
    return found


def summarize(
    rows: Sequence[Dict[str, Any]],
    *,
    extraction_mode: str,
    agent_model_name: str,
    agent_model_mode: str,
) -> Dict[str, Any]:
    """从逐条记录计算全部指标。每个指标都带有它的 N。"""
    n = len(rows)
    latencies = [row["latency_ms"] for row in rows]
    model_calls = [call for row in rows for call in row["model_calls"]]
    prompt_tokens = sum(call.get("prompt_tokens") or 0 for call in model_calls)
    completion_tokens = sum(call.get("completion_tokens") or 0 for call in model_calls)
    grouped = metrics.mean_by(
        (row["expected_task_type"], row["latency_ms"]) for row in rows
    )
    grouped_in_type_order = {
        task.value: grouped[task.value] for task in TaskType if task.value in grouped
    }
    tool_rows = [row["tool_selection_correct"] for row in rows]
    return {
        "sample_source": SOURCE,
        "cases_file": CASES_FILE,
        "n_cases": n,
        "extraction_mode": extraction_mode,
        "agent_model_name": agent_model_name,
        "agent_model_mode": agent_model_mode,
        "status_by_route": dict(STATUS_BY_ROUTE),
        "routing_accuracy": {
            "definition": "actual task_type equals expected task_type",
            **metrics.accuracy([row["task_type_correct"] for row in rows]),
        },
        "route_label_match": {
            "definition": "actual route_decision equals the phase-1 expected route label",
            **metrics.accuracy([row["route_label_correct"] for row in rows]),
        },
        "task_completion_rate": {
            "definition": "actual terminal status equals STATUS_BY_ROUTE[expected route] "
                          "(analysis_report: ANALYSIS_EXPECTED_STATUS), and the agent run, if any, completed. "
                          "A degraded or takeover agent run is not a completion",
            **metrics.accuracy([row["task_completed"] for row in rows]),
        },
        "agent_outcomes": {
            "definition": "cases that ran an agent, by the agent's final status; N is the number of such cases",
            "n": sum(1 for row in rows if row.get("agent_status")),
            "completed": sum(1 for row in rows if row.get("agent_status") == AGENT_COMPLETED),
            "degraded": sum(1 for row in rows if row.get("agent_status") == AGENT_DEGRADED),
            "waiting_takeover": sum(1 for row in rows if row.get("agent_status") == AGENT_TAKEOVER),
        },
        "tool_selection_accuracy": {
            "definition": "cases with expected tools: every expected tool was called and no tool outside the "
                          "allowlist was called; cases without expected tools are not applicable",
            **metrics.tool_selection_accuracy(tool_rows),
        },
        "avg_tool_calls_per_case": {
            "definition": "agent tool calls attempted per case; workflow nodes are not counted",
            "n": n,
            "value": metrics.mean([row["tool_calls"] for row in rows]),
        },
        "latency_ms": {
            "definition": "wall-clock per process_inquiry call, nearest-rank percentile",
            "n": n,
            "p50": metrics.nearest_rank(latencies, 50),
            "p95": metrics.nearest_rank(latencies, 95),
        },
        "avg_latency_ms_by_task_type": {
            "definition": "mean wall-clock per case, grouped by expected task type",
            "by_task_type": grouped_in_type_order,
        },
        "tokens": {
            "definition": "sum over agent model call records (status ok and error); N is the number of call records",
            "n": len(model_calls),
            "model_call_errors": sum(1 for call in model_calls if call.get("status") == "error"),
            "prompt_tokens": prompt_tokens,
            "completion_tokens": completion_tokens,
            "extraction_tokens": 0 if extraction_mode == "rule" else None,
            "extraction_tokens_note": (
                "rule extraction makes no model call and adds 0 tokens" if extraction_mode == "rule"
                else "not recorded: LLMService keeps no token usage"
            ),
        },
        "mismatches": [item for row in rows for item in _mismatches(row)],
        "cases": list(rows),
    }


def run_evaluation(cases: Sequence[EvalCase] = PHASE1_CASES, *, real_model: bool = False) -> Dict[str, Any]:
    """Run every case and return the report dict. The dict is the input to report.write_report.

    Model name comes from configuration only. The API key is never read here.
    """
    started = datetime.now(timezone.utc)
    if real_model:
        runtime = default_agent_runtime()
        context: contextlib.AbstractContextManager = contextlib.nullcontext()
        extraction_mode = "llm"
        agent_model_name, agent_model_mode = get_config().llm.model, "real"
    else:
        runtime = _default_runtime()
        context = _rule_extraction()
        extraction_mode = "rule"
        agent_model_name, agent_model_mode = "none", "stub"
    with context:
        rows = [run_case(case, runtime, real_model=real_model) for case in cases]
    finished = datetime.now(timezone.utc)

    run_mode = "real" if real_model else "rule"
    metadata = {
        "run_mode": run_mode,
        "run_name": f"{run_mode}-{started.strftime('%Y%m%dT%H%M%SZ')}",
        "started_at": started.isoformat(),
        "finished_at": finished.isoformat(),
        "completion_token_limit": get_config().llm.max_tokens,
    }
    summary = summarize(
        rows,
        extraction_mode=extraction_mode,
        agent_model_name=agent_model_name,
        agent_model_mode=agent_model_mode,
    )
    return {
        **metadata,
        **summary,
        "thresholds": None,
        "thresholds_note": THRESHOLD_NOTE,
    }


def _pct(block: Dict[str, Any]) -> str:
    rate = block["rate"]
    return "not applicable" if rate is None else f"{rate:.1%}"


def format_summary(report: Dict[str, Any]) -> str:
    n = report["n_cases"]
    tokens = report["tokens"]
    routing = report["routing_accuracy"]
    route = report["route_label_match"]
    completion = report["task_completion_rate"]
    tools = report["tool_selection_accuracy"]
    latency = report["latency_ms"]
    by_type = report["avg_latency_ms_by_task_type"]["by_task_type"]
    mapping = ", ".join(f"{route_name}→{status}" for route_name, status in report["status_by_route"].items())
    per_type = "; ".join(
        f"{task} {block['mean']:.1f} ms (N={block['n']})" for task, block in by_type.items()
    )
    mismatch_lines = [
        f"  #{item['id']} {item['check']}: expected {item['expected']} → actual {item['actual']}"
        for item in report["mismatches"]
    ]
    lines = [
        f"离线评测摘要（N={n} 条；来源: {report['sample_source']}）",
        f"参数提取: {report['extraction_mode']}；agent 模型: {report['agent_model_mode']}（名称: {report['agent_model_name']}）",
        f"STATUS_BY_ROUTE: {mapping}",
        f"路由准确率（任务类型）: {_pct(routing)}（{routing['correct']}/{routing['n']}）",
        f"路由标签一致（第一阶段）: {_pct(route)}（{route['correct']}/{route['n']}）",
        f"任务完成率: {_pct(completion)}（{completion['correct']}/{completion['n']}）",
        f"工具选择准确率: {_pct(tools)}（N={tools['n']}，有期望工具的用例）",
        f"平均工具调用次数: {report['avg_tool_calls_per_case']['value']:.2f}（N={report['avg_tool_calls_per_case']['n']}）",
        f"延迟 p50: {latency['p50']:.1f} ms，p95: {latency['p95']:.1f} ms（N={latency['n']}，最近秩法）",
        f"每类平均耗时（按期望任务类型）: {per_type}",
        f"模型调用 token: prompt {tokens['prompt_tokens']}，completion {tokens['completion_tokens']}"
        f"（调用记录 N={tokens['n']}，失败 {tokens['model_call_errors']} 条）；"
        f"提取 token: {tokens['extraction_tokens'] if tokens['extraction_tokens'] is not None else '未记录'}"
        f"（{tokens['extraction_tokens_note']}）",
        "不一致项:" if mismatch_lines else "不一致项: 无",
    ]
    lines.extend(mismatch_lines)
    return "\n".join(lines)


def main(argv: Optional[Sequence[str]] = None) -> None:
    parser = argparse.ArgumentParser(description="Run the phase-1 evaluation cases (task 8.2).")
    parser.add_argument(
        "--real-model", action="store_true",
        help="use the configured DeepSeek model for extraction and the agent (off by default)",
    )
    parser.add_argument(
        "--write-report", action="store_true",
        help="also write eval/reports/<run_name>.json and .md (no file is written without this flag)",
    )
    args = parser.parse_args(argv)
    report = run_evaluation(real_model=args.real_model)
    print(json.dumps(report, ensure_ascii=False, indent=2))
    print()
    print(format_summary(report))
    if args.write_report:
        json_path, md_path = write_report(report)
        print(f"报告已写入: {json_path}")
        print(f"报告已写入: {md_path}")


if __name__ == "__main__":
    main()
