"""Agent_Subgraph: the model and tool loop, built with LangGraph conditional edges (Requirement 2).

Nodes and edges:

    agent_model --(tool calls, budget left, time left)--> tool_exec --> agent_model
    agent_model --(final output passes validation)------> finalize --> END
    agent_model --(model failed, run timed out, output invalid)--> degrade
    tool_exec   --(run timed out)-----------------------> degrade
    degrade     --(template result)----------------------> END           status: degraded
    degrade     --(no template result)-------------------> takeover --> END   status: waiting_takeover

When the tool call budget is used up, or a turn asks only for repeats of earlier calls, the next
agent_model call is the final turn: it is sent without tool schemas. If that reply asks for a tool
anyway, the output is invalid and the run degrades.

The degrade step for analysis_report (Requirement 6.2) does not call the model. It calls
customer_history, sales_analysis and report_generation through invoke_tool, the same invoker the
agent uses. These calls are recorded with phase "degrade" and are not counted against the agent's
tool budget. Each call has its own timeout (policy.tool_timeout_s), not the run deadline, so a run
that timed out can still degrade. A failed call or a customer that is not found sends the run to
takeover with the reason in the transition.

Every node entry appends one transition {from, to, reason, at} to the run's
transitions list. The reason is the one the previous node gave for leaving.

A tool call counts toward the budget when it is executed or rejected (not allowed, or bad
arguments). A rejected call is never executed. A call with the same tool and arguments as an earlier
successful call returns that earlier result and does not count. A call after the budget is used up is
not executed; the model gets a tool error for it.

A tool call that exceeds its own timeout is returned to the model as an error. A timeout
caused by the run deadline sends the run to degrade. The worker thread of a timed-out
tool keeps running until the tool returns, but its result is discarded. Python threads
cannot be stopped from outside.
"""

import concurrent.futures
import json
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Callable, Optional, TypedDict

from langgraph.graph import END, StateGraph

from src.routing.router import TaskType
from src.runtime.degrade import DegradeContext, apply_degrade, customer_report_degraded
from src.runtime.model import ChatModel, ModelError, ModelReply, complete_with_retry
from src.runtime.outputs import VALIDATORS, OutputValidationError, OutputValidator
from src.runtime.policy import AgentPolicy, RunDeadlineExceeded, allowed_tools_for
from src.runtime.tool_specs import tools_for, validate_arguments
from src.tools.schemas import ToolResult
from src.tracing.redact import scrub_error, scrub_message, summarize_arguments
from src.tracing.tracer import Tracer

ToolInvoker = Callable[[str, dict[str, Any]], ToolResult]

STATUS_COMPLETED = "completed"
STATUS_DEGRADED = "degraded"
STATUS_TAKEOVER = "waiting_takeover"

_TIMED_OUT = object()

# Sent as an extra user message on the final turn, which has no tool schemas.
FINAL_TURN_NOTE = "工具调用次数已用完，不能再调用工具。请根据已有的工具结果，直接给出最终回复。"


def _call_key(name: str, args: dict[str, Any]) -> str:
    return name + " " + json.dumps(args, sort_keys=True, ensure_ascii=False)


class AgentSubState(TypedDict, total=False):
    task_type: str
    inquiry_text: str
    vehicle_text: str
    customer_id: Optional[str]
    allowed_tools: list[str]
    messages: list[dict[str, Any]]
    pending_calls: list[dict[str, Any]]
    tool_calls_used: int
    call_cache: dict[str, ToolResult]  # key: tool name and arguments; value: earlier successful result
    forced_final: bool  # the next model call is the final turn (no tool schemas)
    tool_results: list[ToolResult]
    tool_log: list[dict[str, Any]]
    model_calls: list[dict[str, Any]]
    transitions: list[dict[str, Any]]
    current_node: Optional[str]
    reason: str
    next_step: str
    deadline: float
    result: Optional[dict[str, Any]]
    failure: Optional[dict[str, Any]]
    status: str
    takeover_record: Optional[dict[str, Any]]


@dataclass(frozen=True)
class AgentRunResult:
    task_type: str
    status: str
    result: Optional[dict[str, Any]]
    failure: Optional[dict[str, Any]]
    takeover: Optional[dict[str, Any]]
    transitions: tuple[dict[str, Any], ...]
    tool_log: tuple[dict[str, Any], ...]
    model_calls: tuple[dict[str, Any], ...]
    tool_results: tuple[ToolResult, ...]
    tool_calls_used: int  # agent tool calls counted against the budget; degrade-step calls are not included
    elapsed_ms: float
    trace: tuple[dict[str, Any], ...] = ()

    @property
    def prompt_tokens(self) -> int:
        return sum(call.get("prompt_tokens") or 0 for call in self.model_calls)

    @property
    def completion_tokens(self) -> int:
        return sum(call.get("completion_tokens") or 0 for call in self.model_calls)


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


def _base(state: AgentSubState, node: str) -> dict[str, Any]:
    """Record the transition into `node` and make it the current node."""
    transitions = list(state.get("transitions") or [])
    transitions.append(
        {"from": state.get("current_node"), "to": node, "reason": state.get("reason", ""), "at": _now()}
    )
    return {"transitions": transitions, "current_node": node}


def _failure(node: str, error_type: str, message: str) -> dict[str, Any]:
    return {"node": node, "error_type": error_type, "message": scrub_error(message)[:300]}


def _to_degrade(state: AgentSubState, node: str, error_type: str, message: str, reason: str) -> dict[str, Any]:
    return {"failure": _failure(node, error_type, message), "reason": reason, "next_step": "degrade"}


def _tool_message(outcome: ToolResult) -> str:
    if outcome.ok:
        return json.dumps(outcome.output, ensure_ascii=False)
    return json.dumps(
        {"ok": False, "error_type": outcome.error_type, "error_message": outcome.error_message},
        ensure_ascii=False,
    )


def _invoke_with_timeout(invoke: ToolInvoker, name: str, args: dict[str, Any], timeout_s: float) -> Any:
    """Run one tool call in a worker thread. Returns the ToolResult, or _TIMED_OUT."""
    executor = concurrent.futures.ThreadPoolExecutor(max_workers=1, thread_name_prefix="agent-tool")
    try:
        future = executor.submit(invoke, name, args)
        done, _ = concurrent.futures.wait([future], timeout=timeout_s)
        if not done:
            return _TIMED_OUT
        try:
            value = future.result()
        except Exception as exc:  # the invoker failed; report it to the model
            return ToolResult.failure(name, "ToolException", f"{type(exc).__name__}: {scrub_error(str(exc))[:200]}")
        if not isinstance(value, ToolResult):
            return ToolResult.failure(name, "InvalidToolResult", "tool invoker did not return a ToolResult")
        return value
    finally:
        executor.shutdown(wait=False, cancel_futures=True)


def _parse_and_validate(name: str, raw_text: str) -> tuple[Optional[dict[str, Any]], Optional[str]]:
    try:
        raw = json.loads(raw_text or "{}")
    except json.JSONDecodeError:
        return None, "arguments are not valid JSON"
    return validate_arguments(name, raw)


def _deterministic_call(
    invoke: ToolInvoker, timeout_s: float, tracer: Tracer, name: str, args: dict[str, Any], seq: int,
) -> tuple[ToolResult, dict[str, Any]]:
    """One tool call made by the degrade step. Returns the result and its tool_log entry."""
    started = time.monotonic()
    returned = _invoke_with_timeout(invoke, name, args, timeout_s)
    if returned is _TIMED_OUT:
        outcome = ToolResult.failure(name, "ToolTimeout", f"no result within {timeout_s:.1f}s")
    else:
        outcome = returned
    duration_ms = round((time.monotonic() - started) * 1000, 1)
    raw_args = json.dumps(args, ensure_ascii=False)
    tracer.tool_call(
        node="degrade", tool=name, args_summary=summarize_arguments(raw_args),
        ok=outcome.ok, error_type=outcome.error_type, duration_ms=duration_ms,
    )
    if not outcome.ok:
        tracer.failure(node="degrade", error_type=outcome.error_type or "ToolError",
                       message=scrub_message(outcome.error_message or "", raw_args))
    entry = {"seq": seq, "tool_name": name, "ok": outcome.ok, "error_type": outcome.error_type,
             "duration_ms": duration_ms, "phase": "degrade"}
    return outcome, entry


def _reason_field(update: dict[str, Any]) -> str:
    return str(update.get("reason") or "")


def build_agent_graph(
    *,
    allowed_tools: tuple[str, ...],
    policy: AgentPolicy,
    model: ChatModel,
    invoke_tool: ToolInvoker,
    validator: OutputValidator,
    clock: Callable[[], float],
    sleep: Callable[[float], None],
    tracer: Tracer,
):
    tools = tools_for(allowed_tools)
    allowed = set(allowed_tools)

    def traced(name: str, node: Callable[[AgentSubState], dict[str, Any]]):
        return lambda state: tracer.call_node(name, node, state, reason_of=_reason_field, start_reason="run_started")

    def agent_model(state: AgentSubState) -> dict[str, Any]:
        update = _base(state, "agent_model")
        if clock() >= state["deadline"]:
            return {**update, **_to_degrade(state, "agent_model", "RunDeadlineExceeded",
                                            "run timeout reached before a model call", "total_timeout")}
        # The final turn is the one after the budget is used up, or after a turn of repeats only.
        # It is sent without tool schemas, so the model can only answer from the results it has.
        final_turn = state["tool_calls_used"] >= policy.max_tool_calls or state.get("forced_final", False)
        offered_tools = [] if final_turn else tools
        request_messages = list(state["messages"])
        if final_turn:
            request_messages.append({"role": "user", "content": FINAL_TURN_NOTE})

        attempts: list[dict[str, Any]] = []

        def record(attempt: int, outcome: ModelReply | ModelError) -> None:
            purpose = state["task_type"]
            if isinstance(outcome, ModelReply):
                attempts.append({
                    "node": "agent_model", "attempt": attempt, "status": "ok",
                    "model": outcome.response_model, "prompt_tokens": outcome.prompt_tokens,
                    "completion_tokens": outcome.completion_tokens,
                    "latency_ms": round(outcome.latency_ms, 1),
                    "tool_calls": len(outcome.tool_calls), "error_type": None,
                })
                tracer.model_call(
                    node="agent_model", purpose=purpose, model=outcome.response_model, attempt=attempt,
                    status="ok", prompt_tokens=outcome.prompt_tokens,
                    completion_tokens=outcome.completion_tokens,
                    latency_ms=round(outcome.latency_ms, 1), error_type=None,
                )
            else:
                attempts.append({
                    "node": "agent_model", "attempt": attempt, "status": "error",
                    "model": model_name, "prompt_tokens": None, "completion_tokens": None,
                    "latency_ms": None, "tool_calls": 0, "error_type": outcome.error_type,
                })
                latency = outcome.latency_ms
                tracer.model_call(
                    node="agent_model", purpose=purpose, model=model_name, attempt=attempt,
                    status="error", prompt_tokens=None, completion_tokens=None,
                    latency_ms=round(latency, 1) if latency is not None else None,
                    error_type=outcome.error_type,
                )
                tracer.failure(node="agent_model", error_type=outcome.error_type, message=str(outcome))

        model_name = getattr(model, "model_name", "unknown")
        try:
            reply = complete_with_retry(
                model, request_messages, offered_tools, policy,
                deadline=state["deadline"], clock=clock, sleep=sleep, on_attempt=record,
            )
        except RunDeadlineExceeded as exc:
            return {**update, "model_calls": [*state.get("model_calls", []), *attempts],
                    **_to_degrade(state, "agent_model", type(exc).__name__, str(exc), "total_timeout")}
        except ModelError as exc:
            reason = "total_timeout" if clock() >= state["deadline"] else "model_failed"
            return {**update, "model_calls": [*state.get("model_calls", []), *attempts],
                    **_to_degrade(state, "agent_model", exc.error_type, str(exc), reason)}

        model_calls = [*state.get("model_calls", []), *attempts]
        if clock() >= state["deadline"]:
            # The reply arrived after the run limit. It is not used, even if it is a final answer.
            return {**update, "model_calls": model_calls,
                    **_to_degrade(state, "agent_model", "RunDeadlineExceeded",
                                  "run timeout reached while waiting for the model", "total_timeout")}
        if final_turn and reply.tool_calls:
            return {**update, "model_calls": model_calls,
                    **_to_degrade(state, "agent_model", "OutputValidationError",
                                  "model requested a tool on the final turn, after the tool calls were used up",
                                  "output_validation_failed")}
        if reply.tool_calls:
            assistant_message = {
                "role": "assistant",
                "content": reply.content or "",
                "tool_calls": [
                    {"id": call.id, "type": "function",
                     "function": {"name": call.name, "arguments": call.arguments}}
                    for call in reply.tool_calls
                ],
            }
            pending = [{"id": c.id, "name": c.name, "arguments": c.arguments} for c in reply.tool_calls]
            return {**update, "model_calls": model_calls,
                    "messages": [*state["messages"], assistant_message],
                    "pending_calls": pending, "reason": "tool_calls_present", "next_step": "tool_exec"}

        try:
            result = validator(reply.content, list(state.get("tool_results", [])))
        except OutputValidationError as exc:
            return {**update, "model_calls": model_calls,
                    **_to_degrade(state, "agent_model", exc.error_type, str(exc), "output_validation_failed")}
        return {**update, "model_calls": model_calls, "result": result,
                "reason": "final_output_valid", "next_step": "finalize"}

    def tool_exec(state: AgentSubState) -> dict[str, Any]:
        update = _base(state, "tool_exec")
        used = state["tool_calls_used"]
        used_before = used
        messages = list(state["messages"])
        tool_results = list(state.get("tool_results", []))
        tool_log = list(state.get("tool_log", []))
        call_cache = dict(state.get("call_cache", {}))
        stop: Optional[tuple[str, str, str]] = None

        for call in state["pending_calls"]:
            name = call["name"]
            remaining = state["deadline"] - clock()
            if remaining <= 0:
                stop = ("RunDeadlineExceeded", "run timeout reached before a tool call", "total_timeout")
                break

            args, error = None, None
            key: Optional[str] = None
            if name in allowed:
                args, error = _parse_and_validate(name, call["arguments"])
                if error is None:
                    key = _call_key(name, args or {})

            if key is not None and key in call_cache:
                # A repeat of an earlier successful call: return that result. It is not executed or counted.
                outcome = call_cache[key]
                tracer.tool_reused(node="tool_exec", tool=name,
                                   args_summary=summarize_arguments(call["arguments"]))
                messages.append({"role": "tool", "tool_call_id": call["id"], "content": _tool_message(outcome)})
                continue

            if used >= policy.max_tool_calls:
                # Budget used up: the call is not executed and not counted. The model still gets a reply for it.
                outcome = ToolResult.failure(name, "BudgetExhausted",
                                             "tool call budget is used up; this call was not executed")
                messages.append({"role": "tool", "tool_call_id": call["id"], "content": _tool_message(outcome)})
                continue
            used += 1  # counted when attempted, including rejected calls

            started = time.monotonic()
            if name not in allowed:
                outcome = ToolResult.failure(name, "ToolNotAllowed", f"tool {name} is not allowed for this task")
            elif error is not None:
                outcome = ToolResult.failure(name, "ValidationError", error)
            else:
                timeout_s = min(policy.tool_timeout_s, remaining)
                returned = _invoke_with_timeout(invoke_tool, name, args or {}, timeout_s)
                if returned is _TIMED_OUT:
                    outcome = ToolResult.failure(name, "ToolTimeout", f"no result within {timeout_s:.1f}s")
                    if remaining < policy.tool_timeout_s:
                        stop = ("RunDeadlineExceeded", "run timeout during a tool call", "total_timeout")
                else:
                    outcome = returned
                    if outcome.ok and key is not None:
                        call_cache[key] = outcome

            tool_results.append(outcome)
            duration_ms = round((time.monotonic() - started) * 1000, 1)
            tool_log.append({
                "seq": used, "tool_name": name, "ok": outcome.ok, "error_type": outcome.error_type,
                "duration_ms": duration_ms, "phase": "agent",
            })
            tracer.tool_call(
                node="tool_exec", tool=name, args_summary=summarize_arguments(call["arguments"]),
                ok=outcome.ok, error_type=outcome.error_type, duration_ms=duration_ms,
            )
            if not outcome.ok:
                tracer.failure(node="tool_exec", error_type=outcome.error_type or "ToolError",
                               message=scrub_message(outcome.error_message or "", call["arguments"]))
            messages.append({"role": "tool", "tool_call_id": call["id"], "content": _tool_message(outcome)})
            if stop is not None:
                break

        # A turn that counted no call (only repeats) makes the next turn the final turn, so the loop ends.
        common = {**update, "messages": messages, "tool_results": tool_results, "tool_log": tool_log,
                  "tool_calls_used": used, "pending_calls": [], "call_cache": call_cache,
                  "forced_final": used == used_before}
        if stop is not None:
            return {**common, **_to_degrade(state, "tool_exec", *stop)}
        if used >= policy.max_tool_calls:
            return {**common, "reason": "budget_exhausted", "next_step": "agent_model"}
        if used == used_before:
            return {**common, "reason": "repeats_only", "next_step": "agent_model"}
        return {**common, "reason": "tool_results_appended", "next_step": "agent_model"}

    def finalize(state: AgentSubState) -> dict[str, Any]:
        return {**_base(state, "finalize"), "status": STATUS_COMPLETED,
                "reason": "run_completed", "next_step": "end"}

    def degrade_customer_report(state: AgentSubState, update: dict[str, Any]) -> dict[str, Any]:
        """Analysis fallback (Requirement 6.2). The deterministic tools run here through invoke_tool, not the model."""
        new_results: list[ToolResult] = []
        new_log: list[dict[str, Any]] = []
        log_before = len(state.get("tool_log", []))

        def call(name: str, args: dict[str, Any]) -> ToolResult:
            outcome, entry = _deterministic_call(
                invoke_tool, policy.tool_timeout_s, tracer, name, args, log_before + len(new_log) + 1,
            )
            new_results.append(outcome)
            new_log.append(entry)
            return outcome

        try:
            outcome = customer_report_degraded(state.get("customer_id"), call)
        except Exception as exc:  # a broken degrade step must not hide the original failure
            tracer.failure(node="degrade", error_type=type(exc).__name__, message=str(exc))
            outcome = None
            error_reason = "degrade_template_error"
            error_detail = f"{type(exc).__name__}: {scrub_error(str(exc))[:200]}"

        base = {
            **update,
            "tool_results": [*state.get("tool_results", []), *new_results],
            "tool_log": [*state.get("tool_log", []), *new_log],
        }
        if outcome is not None and outcome.result is not None:
            return {**base, "status": STATUS_DEGRADED, "result": outcome.result,
                    "reason": "degrade_template_applied", "next_step": "end"}
        reason = outcome.reason if outcome is not None else error_reason
        detail = outcome.detail if outcome is not None else error_detail
        return {**base, "takeover_record": {"degrade_error": detail},
                "reason": reason, "next_step": "takeover"}

    def degrade(state: AgentSubState) -> dict[str, Any]:
        update = _base(state, "degrade")
        failure = state.get("failure") or {}
        failure_text = f"{failure.get('error_type', 'unknown')}: {failure.get('message', '')}"
        if state["task_type"] == TaskType.ANALYSIS_REPORT.value:
            return degrade_customer_report(state, update)

        ctx = DegradeContext(
            task_type=state["task_type"],
            inquiry_text=state["inquiry_text"],
            vehicle_text=state["vehicle_text"],
            tool_results=tuple(state.get("tool_results", [])),
            failure=failure_text,
        )
        try:
            result = apply_degrade(ctx)
            template_error = None
        except Exception as exc:  # a broken template must not hide the original failure
            result = None
            template_error = f"{type(exc).__name__}: {scrub_error(str(exc))[:200]}"
            tracer.failure(node="degrade", error_type=type(exc).__name__, message=str(exc))

        if result is not None:
            return {**update, "status": STATUS_DEGRADED, "result": result,
                    "reason": "degrade_template_applied", "next_step": "end"}
        return {**update, "takeover_record": {"degrade_error": template_error or "no template result"},
                "reason": "degrade_template_unavailable", "next_step": "takeover"}

    def takeover(state: AgentSubState) -> dict[str, Any]:
        record = {
            "task_type": state["task_type"],
            "inquiry_text": state["inquiry_text"],
            "failure": state.get("failure"),
            "state_before": "degrade_failed",
            "degrade": (state.get("takeover_record") or {}).get("degrade_error"),
            "reason": state.get("reason"),
            "tool_calls_used": state.get("tool_calls_used", 0),
        }
        return {**_base(state, "takeover"), "status": STATUS_TAKEOVER, "takeover_record": record,
                "reason": "takeover_created", "next_step": "end"}

    graph = StateGraph(AgentSubState)
    graph.add_node("agent_model", traced("agent_model", agent_model))
    graph.add_node("tool_exec", traced("tool_exec", tool_exec))
    graph.add_node("finalize", traced("finalize", finalize))
    graph.add_node("degrade", traced("degrade", degrade))
    graph.add_node("takeover", traced("takeover", takeover))
    graph.set_entry_point("agent_model")
    graph.add_conditional_edges(
        "agent_model", lambda s: s["next_step"],
        {"tool_exec": "tool_exec", "finalize": "finalize", "degrade": "degrade"},
    )
    graph.add_conditional_edges(
        "tool_exec", lambda s: s["next_step"],
        {"agent_model": "agent_model", "degrade": "degrade"},
    )
    graph.add_edge("finalize", END)
    graph.add_conditional_edges(
        "degrade", lambda s: s["next_step"],
        {"end": END, "takeover": "takeover"},
    )
    graph.add_edge("takeover", END)
    return graph.compile()


def run_agent(
    *,
    task_type: str,
    inquiry_text: str,
    vehicle_text: str,
    messages: list[dict[str, Any]],
    model: ChatModel,
    invoke_tool: ToolInvoker,
    policy: Optional[AgentPolicy] = None,
    validator: Optional[OutputValidator] = None,
    clock: Callable[[], float] = time.monotonic,
    sleep: Callable[[float], None] = time.sleep,
    customer_id: Optional[str] = None,
) -> AgentRunResult:
    """Run the Agent_Subgraph once for a task. The result is never a partial quote.

    customer_id is needed only by the analysis_report degrade step, which looks the customer up itself.
    """
    policy = policy or AgentPolicy()
    allowed = allowed_tools_for(task_type)
    tracer = Tracer()
    graph = build_agent_graph(
        allowed_tools=allowed,
        policy=policy,
        model=model,
        invoke_tool=invoke_tool,
        validator=validator or VALIDATORS[task_type],
        clock=clock,
        sleep=sleep,
        tracer=tracer,
    )
    started = clock()
    initial: AgentSubState = {
        "task_type": task_type,
        "inquiry_text": inquiry_text,
        "vehicle_text": vehicle_text,
        "customer_id": customer_id,
        "allowed_tools": list(allowed),
        "messages": list(messages),
        "pending_calls": [],
        "tool_calls_used": 0,
        "call_cache": {},
        "forced_final": False,
        "tool_results": [],
        "tool_log": [],
        "model_calls": [],
        "transitions": [],
        "current_node": None,
        "reason": "run_started",
        "next_step": "",
        "deadline": started + policy.run_timeout_s,
        "result": None,
        "failure": None,
        "status": "running",
        "takeover_record": None,
    }
    final = graph.invoke(initial, config={"recursion_limit": 4 * policy.max_tool_calls + 20})
    elapsed_ms = (clock() - started) * 1000
    tracer.run_end(final["status"])

    return AgentRunResult(
        task_type=task_type,
        status=final["status"],
        result=final.get("result"),
        failure=final.get("failure"),
        takeover=final.get("takeover_record") if final["status"] == STATUS_TAKEOVER else None,
        transitions=tuple(final["transitions"]),
        tool_log=tuple(final.get("tool_log", [])),
        model_calls=tuple(final.get("model_calls", [])),
        tool_results=tuple(final.get("tool_results", [])),
        tool_calls_used=final["tool_calls_used"],
        elapsed_ms=elapsed_ms,
        trace=tuple(tracer.events),
    )
