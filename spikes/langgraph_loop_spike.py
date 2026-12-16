"""
SPIKE（任务 0.2）：验证 LangGraph 0.0.38 的条件边与循环。

这是验证脚本，不是生产代码，pytest 不会收集它（testpaths = tests）。
模型用脚本化的假模型替代，不调用任何外部服务。

运行：
    venv/bin/python spikes/langgraph_loop_spike.py

图结构：
    agent_model --(有工具调用)--> tool_exec --(正常)--> agent_model   （循环）
                --(最终结果)----> finalize --> END
                --(预算/超时/失败)--> degrade --> END
    tool_exec   --(整次超时/失败)--> degrade
"""

import json
import time
from typing import Any, Callable, Optional, TypedDict

from langgraph.graph import END, StateGraph
from pydantic import BaseModel, ValidationError

import langgraph


class FitmentInput(BaseModel):
    make: str
    model: str
    year: int


EXEC_COUNTS = {"fitment_lookup": 0}


def fitment_lookup(args: FitmentInput) -> dict:
    EXEC_COUNTS["fitment_lookup"] += 1
    return {"make": args.make, "model": args.model, "year": args.year, "fits": True}


TOOLS = {"fitment_lookup": (FitmentInput, fitment_lookup)}
ALLOWED = {"fitment_lookup"}  # customer_history 故意不在允许列表中


class State(TypedDict, total=False):
    messages: list
    pending_calls: list
    tool_calls_used: int
    max_tool_calls: int
    started_at: float
    total_timeout_s: float
    final: Optional[dict]
    failure: Optional[str]
    status: Optional[str]
    current: Optional[str]
    reason: Optional[str]
    transitions: list


def _enter(state: State, name: str) -> dict:
    """记录一次迁移：从上一个节点到当前节点，原因来自上一个节点的决定。"""
    transitions = list(state.get("transitions") or [])
    transitions.append({"from": state.get("current"), "to": name, "reason": state.get("reason")})
    return {"transitions": transitions, "current": name}


def make_graph(model_fn: Callable[[list], dict]):
    def agent_model(state: State) -> dict:
        upd = _enter(state, "agent_model")
        if time.monotonic() - state["started_at"] > state["total_timeout_s"]:
            return {**upd, "failure": "total_timeout", "pending_calls": [], "reason": "total_timeout"}
        if state["tool_calls_used"] >= state["max_tool_calls"]:
            return {**upd, "failure": "budget_exhausted", "pending_calls": [], "reason": "budget_exhausted"}
        out = model_fn(state["messages"])
        if "error" in out:
            return {**upd, "failure": f"model_error: {out['error']}", "pending_calls": [], "reason": "model_error"}
        if "tool_calls" in out:
            msgs = state["messages"] + [{"role": "assistant", "tool_calls": out["tool_calls"]}]
            return {**upd, "messages": msgs, "pending_calls": out["tool_calls"], "reason": "tool_calls_present"}
        return {**upd, "final": out["final"], "pending_calls": [], "reason": "final_output"}

    def tool_exec(state: State) -> dict:
        upd = _enter(state, "tool_exec")
        used = state["tool_calls_used"]
        results, failure = [], None
        for call in state["pending_calls"]:
            if time.monotonic() - state["started_at"] > state["total_timeout_s"]:
                failure = "total_timeout"
                break
            used += 1  # 校验失败与允许列表外的调用也计入次数
            name, args = call["name"], call["args"]
            if name not in ALLOWED:
                results.append({"name": name, "error": "tool_not_allowed"})
                continue
            schema, fn = TOOLS[name]
            try:
                parsed = schema.model_validate(args)
            except ValidationError as e:
                results.append({"name": name, "error": "validation_error", "detail": e.error_count()})
                continue
            results.append({"name": name, "result": fn(parsed)})
        msgs = state["messages"] + [{"role": "tool", "content": json.dumps(results, ensure_ascii=False)}]
        return {
            **upd,
            "messages": msgs,
            "tool_calls_used": used,
            "pending_calls": [],
            "failure": failure,
            "reason": failure or "tool_results_appended",
        }

    def finalize(state: State) -> dict:
        return {**_enter(state, "finalize"), "status": "completed", "reason": "final_output_valid"}

    def degrade(state: State) -> dict:
        return {**_enter(state, "degrade"), "status": "degraded"}

    def route_after_model(state: State) -> str:
        if state.get("failure"):
            return "degrade"
        if state.get("final") is not None:
            return "finalize"
        if state.get("pending_calls"):
            return "tool_exec"
        return "degrade"

    def route_after_tool(state: State) -> str:
        return "degrade" if state.get("failure") else "agent_model"

    g = StateGraph(State)
    g.add_node("agent_model", agent_model)
    g.add_node("tool_exec", tool_exec)
    g.add_node("finalize", finalize)
    g.add_node("degrade", degrade)
    g.set_entry_point("agent_model")
    g.add_conditional_edges(
        "agent_model", route_after_model,
        {"tool_exec": "tool_exec", "finalize": "finalize", "degrade": "degrade"},
    )
    g.add_conditional_edges(
        "tool_exec", route_after_tool,
        {"agent_model": "agent_model", "degrade": "degrade"},
    )
    g.add_edge("finalize", END)
    g.add_edge("degrade", END)
    return g.compile()


def run(app, max_tool_calls: int = 5, total_timeout_s: float = 45.0, recursion_limit: int = 25) -> dict:
    init: State = {
        "messages": [{"role": "user", "content": "测试询盘"}],
        "pending_calls": [],
        "tool_calls_used": 0,
        "max_tool_calls": max_tool_calls,
        "started_at": time.monotonic(),
        "total_timeout_s": total_timeout_s,
        "final": None,
        "failure": None,
        "status": None,
        "current": None,
        "reason": None,
        "transitions": [],
    }
    return app.invoke(init, config={"recursion_limit": recursion_limit})


def path_of(result: dict) -> str:
    return " → ".join(t["to"] for t in result["transitions"])


def tool_call(name: str, args: dict) -> dict:
    return {"tool_calls": [{"name": name, "args": args}]}


def scripted(responses: list):
    """按顺序返回预设输出；用完后返回一个超过预期的假模型错误，避免静默结束。"""
    it = iter(responses)

    def model(_messages):
        try:
            return next(it)
        except StopIteration:
            return {"error": "script exhausted"}

    return model


VALID = {"make": "toyota", "model": "fj40", "year": 1978}
FINAL = {"final": {"summary": "ok"}}
results = {}


def check(name: str, cond: bool, detail: str):
    results[name] = cond
    print(f"[{'PASS' if cond else 'FAIL'}] {name}: {detail}")


def main():
    print(f"langgraph version: {langgraph.__file__}")

    # 1. 正常循环：一次工具调用后给出最终结果
    EXEC_COUNTS["fitment_lookup"] = 0
    r = run(make_graph(scripted([tool_call("fitment_lookup", VALID), FINAL])))
    p = path_of(r)
    check("S1 tool-then-final", p == "agent_model → tool_exec → agent_model → finalize"
          and r["status"] == "completed" and EXEC_COUNTS["fitment_lookup"] == 1,
          f"path={p}, status={r['status']}, execs={EXEC_COUNTS['fitment_lookup']}")

    # 2. 参数校验失败：不执行工具，错误返回模型，模型改正后结束
    EXEC_COUNTS["fitment_lookup"] = 0
    r = run(make_graph(scripted([tool_call("fitment_lookup", {"make": "toyota", "model": "fj40", "year": "abc"}), FINAL])))
    p = path_of(r)
    check("S2 invalid-args-not-executed", p == "agent_model → tool_exec → agent_model → finalize"
          and r["status"] == "completed" and EXEC_COUNTS["fitment_lookup"] == 0 and r["tool_calls_used"] == 1,
          f"path={p}, execs={EXEC_COUNTS['fitment_lookup']}, used={r['tool_calls_used']}")

    # 3. 允许列表外的工具：不执行
    EXEC_COUNTS["fitment_lookup"] = 0
    r = run(make_graph(scripted([tool_call("customer_history", {"customer_id": "B204"}), FINAL])))
    msg = r["messages"][-1]["content"] if r["messages"][-1]["role"] == "tool" else ""
    check("S3 disallowed-tool-not-executed", r["status"] == "completed" and "tool_not_allowed" in msg
          and r["tool_calls_used"] == 1, f"path={path_of(r)}, tool_msg={msg}")

    # 4. 预算用尽：模型一直要求调用工具，必须在上限处进入降级，而不是靠递归上限终止
    EXEC_COUNTS["fitment_lookup"] = 0
    always_tool = lambda _m: tool_call("fitment_lookup", VALID)
    r = run(make_graph(always_tool), max_tool_calls=3)
    p = path_of(r)
    check("S4 budget-exhausted-degrades", r["status"] == "degraded" and r["failure"] == "budget_exhausted"
          and EXEC_COUNTS["fitment_lookup"] == 3 and p.endswith("degrade"),
          f"status={r['status']}, failure={r['failure']}, execs={EXEC_COUNTS['fitment_lookup']}, steps={len(r['transitions'])}, path={p}")

    # 5. 整次超时：超时后不再调用模型，进入降级
    calls = {"n": 0}

    def counting_model(_m):
        calls["n"] += 1
        return tool_call("fitment_lookup", VALID)

    r = run(make_graph(counting_model), total_timeout_s=0.0)
    check("S5 total-timeout-degrades", r["status"] == "degraded" and r["failure"] == "total_timeout"
          and calls["n"] == 0, f"status={r['status']}, failure={r['failure']}, model_calls={calls['n']}, path={path_of(r)}")

    # 6. 模型错误：进入降级
    r = run(make_graph(scripted([{"error": "HTTP 503"}])))
    check("S6 model-error-degrades", r["status"] == "degraded" and r["failure"].startswith("model_error"),
          f"status={r['status']}, failure={r['failure']}, path={path_of(r)}")

    # 7. 对照：去掉预算限制后，循环只会被 LangGraph 的递归上限切断。
    #    这说明子图必须自己设置预算，并显式设置 recursion_limit。
    stopped_by_recursion = False
    try:
        run(make_graph(always_tool), max_tool_calls=10**6, recursion_limit=25)
    except Exception as e:  # noqa: BLE001 - 记录实际异常类型
        stopped_by_recursion = type(e).__name__
    check("S7 control-no-budget-hits-recursion-limit", bool(stopped_by_recursion),
          f"exception={stopped_by_recursion}")

    ok = all(results.values())
    print("\nRESULT:", "ALL PASS" if ok else "FAILURES PRESENT")
    raise SystemExit(0 if ok else 1)


if __name__ == "__main__":
    main()
