"""Agent entry points for the two agent task types (tasks 4.5 and 4.6).

Technician assistant (4.5): runs only after routing has sent a case to technician review.
Its output is stored as agent_output and is used only to pre-fill the technician form.
It does not change route_decision, price_calculation, inventory_status, line_items,
customer_history, final_output or review_record (Property 5, tested in 4.8).

Customer analysis (4.6): run_customer_analysis returns the report produced by
report_generation, or the degraded report, or a takeover record.
"""

import copy
import time
from dataclasses import dataclass, field
from typing import Any, Callable, Optional

from src.agent.state import AgentState, RouteDecision
from src.routing.router import TaskType
from src.runtime.model import ChatModel, DeepSeekChatModel
from src.runtime.policy import AgentPolicy
from src.runtime.subgraph import STATUS_TAKEOVER, AgentRunResult, ToolInvoker, run_agent
from src.runtime.tool_backend import shared_tool_backend
from src.runtime.tool_invoker import as_invoker


@dataclass(frozen=True)
class AgentRuntime:
    """What the agent nodes need: the model, the tool invoker, and the limits.

    The workflow builds the default from configuration. Tests pass a scripted model here.
    """

    model: ChatModel
    invoke_tool: ToolInvoker
    policy: AgentPolicy = field(default_factory=AgentPolicy)
    clock: Callable[[], float] = time.monotonic
    sleep: Callable[[float], None] = time.sleep


def default_agent_runtime() -> AgentRuntime:
    """DeepSeek model, and the tool backend chosen by TOOL_BACKEND (local or mcp).

    Raises ToolBackendConfigError or DataSourceConfigError when the configuration is invalid.
    """
    policy = AgentPolicy.from_env()
    backend = shared_tool_backend()
    return AgentRuntime(
        model=DeepSeekChatModel.from_config(),
        invoke_tool=as_invoker(backend, policy.tool_timeout_s),
        policy=policy,
    )

TECHNICIAN_SYSTEM_PROMPT = """你是汽车改装技师助手。根据询盘，用工具查询适配、安装前置条件、已知改装记录和手册，为技师复核表单提供预填建议。

规则：
1. 只能使用工具返回的信息。所有字段中出现的零件编号（main_part、accessories，以及 findings、manual_refs、notes 中形如 XX-XX-00 的带连字符编号）都必须与某个工具成功返回的结果中出现的编号逐字相同（大小写与符号一致），不得编造、改写或推断。
2. 你不能决定路由、价格、折扣或库存，输出中不要包含价格或折扣。
3. 信息不足时，main_part 填 null，并在 findings 中说明原因。
4. manual_refs 中的每一项必须包含 manual_search 返回的文档名。

完成查询后，只输出一个 JSON 对象：
{"main_part": 字符串或 null, "accessories": [字符串], "findings": [字符串], "manual_refs": [字符串], "notes": 字符串}"""

ANALYSIS_SYSTEM_PROMPT = """你是客户分析助手。请按以下顺序调用工具：
1. customer_history：取得客户名称和等级。
2. sales_analysis：取得采购指标。
3. report_generation：report_type 为 customer_analysis，参数为 customer_id、customer_name、loyalty_tier 和 analysis（即 sales_analysis 返回的对象）。

报告中的数字只能来自工具返回的结果，不要自行计算或编造。报告生成后，回复"完成"即可。"""


def _vehicle_text(state: AgentState) -> str:
    params = state["extracted_params"]
    parts = [
        f"{params.make} {params.model} {params.year}",
        f"发动机 {params.engine}" if params.engine else "发动机未说明",
        f"零件 {'、'.join(state.get('part_types') or [params.part_type])}",
        f"数量 {params.quantity}",
    ]
    return "，".join(parts)


def technician_messages(state: AgentState) -> list[dict[str, str]]:
    user = f"询盘原文：{state['inquiry_text']}\n车辆信息：{_vehicle_text(state)}\n请给出技师复核的预填建议。"
    return [
        {"role": "system", "content": TECHNICIAN_SYSTEM_PROMPT},
        {"role": "user", "content": user},
    ]


def run_technician_assist(
    state: AgentState,
    *,
    model: ChatModel,
    invoke_tool: ToolInvoker,
    policy: Optional[AgentPolicy] = None,
    clock: Callable[[], float] = time.monotonic,
    sleep: Callable[[float], None] = time.sleep,
) -> AgentState:
    """Run the technician assistant for a case that is waiting for technician review."""
    if state.get("route_decision") != RouteDecision.TECH_REVIEW:
        raise ValueError("the technician assistant runs only after routing to tech_review")

    run = run_agent(
        task_type=TaskType.NONSTANDARD_REVIEW.value,
        inquiry_text=state["inquiry_text"],
        vehicle_text=_vehicle_text(state),
        messages=technician_messages(state),
        model=model,
        invoke_tool=invoke_tool,
        policy=policy,
        clock=clock,
        sleep=sleep,
    )

    new_state = copy.deepcopy(state)
    new_state["tool_results"] = [*state.get("tool_results", []), *run.tool_results]
    new_state["agent_output"] = agent_output_from_run(run)
    new_state["execution_trace"].extend(agent_trace_lines(run))
    status_text = {"completed": "已预填", "degraded": "降级为技师工单（需人工复核）",
                   STATUS_TAKEOVER: "转人工接管"}[run.status]
    new_state["execution_trace"].append(
        f"技师复核助手（agent）：{status_text}，工具调用 {run.tool_calls_used} 次，"
        f"{len(run.transitions)} 次状态迁移"
    )
    if run.status == STATUS_TAKEOVER:
        new_state["status"] = STATUS_TAKEOVER
        new_state["failure"] = f"技师复核助手无法完成: {run_failure_text(run)}"
    return new_state


def agent_output_from_run(run: AgentRunResult) -> dict[str, Any]:
    """The agent result stored in the workflow state. Plain JSON types only."""
    return {
        "task_type": run.task_type,
        "status": run.status,
        "kind": (run.result or {}).get("kind"),
        "result": run.result,
        "failure": run.failure,
        "takeover": run.takeover,
        "tool_calls_used": run.tool_calls_used,
        "prompt_tokens": run.prompt_tokens,
        "completion_tokens": run.completion_tokens,
        "elapsed_ms": round(run.elapsed_ms, 1),
        "transitions": list(run.transitions),
        "tool_log": list(run.tool_log),
        "model_calls": list(run.model_calls),
        "trace": list(run.trace),
    }


def agent_trace_lines(run: AgentRunResult) -> list[str]:
    """One workflow trace line per Agent_Subgraph transition, the way phase 1 records steps."""
    return [
        f"Agent 迁移: {transition['from'] or '开始'} → {transition['to']}（{transition['reason']}）"
        for transition in run.transitions
    ]


def run_failure_text(run: AgentRunResult) -> str:
    if run.failure is None:
        return "未知"
    return f"{run.failure.get('error_type', 'unknown')}（{run.failure.get('node', '')}）"


def technician_form_prefill(state: AgentState) -> tuple[Optional[str], list[str], str]:
    """(main part, accessories, notes) for the technician form.

    Uses the assistant's validated prefill when it completed. Otherwise uses the phase-1 defaults.
    """
    # Imported here: human_review imports the workflow graph, which imports this module.
    from src.agent.human_review import suggest_tech_defaults

    output = state.get("agent_output") or {}
    result = output.get("result") or {}
    if output.get("status") == "completed" and result.get("kind") == "technician_prefill":
        notes = list(result.get("findings", []))
        if result.get("notes"):
            notes.append(result["notes"])
        refs = result.get("manual_refs", [])
        if refs:
            notes.append("参考手册：" + "；".join(refs))
        return result.get("main_part"), list(result.get("accessories", [])), "\n".join(notes)
    return suggest_tech_defaults(state)


def run_customer_analysis(
    customer_id: str,
    inquiry_text: str,
    *,
    model: ChatModel,
    invoke_tool: ToolInvoker,
    policy: Optional[AgentPolicy] = None,
    clock: Callable[[], float] = time.monotonic,
    sleep: Callable[[float], None] = time.sleep,
) -> AgentRunResult:
    messages = [
        {"role": "system", "content": ANALYSIS_SYSTEM_PROMPT},
        {"role": "user", "content": f"客户编号：{customer_id}\n原始询盘：{inquiry_text}\n请生成客户分析报告。"},
    ]
    return run_agent(
        task_type=TaskType.ANALYSIS_REPORT.value,
        inquiry_text=inquiry_text,
        vehicle_text="不适用",
        messages=messages,
        model=model,
        invoke_tool=invoke_tool,
        policy=policy,
        clock=clock,
        sleep=sleep,
        customer_id=customer_id,
    )
