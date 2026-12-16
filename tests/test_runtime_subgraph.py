"""Agent_Subgraph with a scripted model and real tool implementations (tasks 4.1, 4.2, 4.7).

Validates: Requirements 2.1-2.6, 6.1, 6.2, 6.3
Properties: 2 (allowlist), 3 (budget), 4 (validation before execution), 6 (complete transitions), 7 (visible failure)

The model is scripted. The tools are real functions over MockDataSource (tests/runtime_support.py).
"""

import json
import time

import pytest

from src.runtime.model import ModelServerError, ModelTimeoutError
from src.runtime.policy import AgentPolicy, allowed_tools_for
from src.runtime.subgraph import run_agent
from runtime_support import FakeClock, ScriptedModel, ToolRecorder, reply, tool_outputs

INQUIRY = "丰田FJ40的车身面板，改装 LS3 发动机"
VEHICLE = "toyota fj40 1978，零件 body_panels，数量 1"

FJ40_FITMENT = ("fitment_lookup", {"make": "toyota", "model": "fj40", "year": 1978, "part_type": "body_panels"})
# Same tool with different arguments, so each is a distinct call (not a repeat).
FJ40_1979 = ("fitment_lookup", {"make": "toyota", "model": "fj40", "year": 1979, "part_type": "body_panels"})
FJ40_1980 = ("fitment_lookup", {"make": "toyota", "model": "fj40", "year": 1980, "part_type": "body_panels"})
FINAL_EMPTY = json.dumps({"main_part": None, "accessories": [], "findings": [], "manual_refs": [], "notes": ""})
FINAL_BP = json.dumps(
    {"main_part": "BP-FJ40-78", "accessories": [], "findings": ["适配置信度较高"], "manual_refs": [], "notes": ""},
    ensure_ascii=False,
)

ANALYSIS_INQUIRY = "请分析客户 B204 的采购情况"


def _messages(text: str) -> list[dict]:
    return [{"role": "system", "content": "test system prompt"}, {"role": "user", "content": text}]


def run_nonstandard(script, *, policy=None, clock=None, invoker=None, sleep=None):
    clock = clock or FakeClock()
    model = ScriptedModel(script)
    invoker = invoker or ToolRecorder()
    result = run_agent(
        task_type="nonstandard_review", inquiry_text=INQUIRY, vehicle_text=VEHICLE,
        messages=_messages(INQUIRY), model=model, invoke_tool=invoker,
        policy=policy or AgentPolicy(), clock=clock, sleep=sleep or clock.sleep,
    )
    return result, model, invoker


def run_analysis(script, *, policy=None, clock=None, invoker=None, customer_id="B204"):
    clock = clock or FakeClock()
    model = ScriptedModel(script)
    invoker = invoker or ToolRecorder()
    result = run_agent(
        task_type="analysis_report", inquiry_text=ANALYSIS_INQUIRY, vehicle_text="不适用",
        messages=_messages(ANALYSIS_INQUIRY), model=model, invoke_tool=invoker,
        policy=policy or AgentPolicy(), clock=clock, sleep=clock.sleep, customer_id=customer_id,
    )
    return result, model, invoker


def path(result) -> list[tuple]:
    return [(t["from"], t["to"]) for t in result.transitions]


def last_reason(result, to_node: str) -> str:
    return [t["reason"] for t in result.transitions if t["to"] == to_node][-1]


# ---- 4.2 policy and allowlists -------------------------------------------------

def test_defaults_match_the_spec():
    policy = AgentPolicy()
    assert policy.max_tool_calls == 6
    assert policy.tool_timeout_s == 10.0
    assert policy.run_timeout_s == 45.0
    assert policy.model_timeout_s == 30.0
    assert policy.model_max_retries == 2


def test_allowlists_per_task_type():
    assert set(allowed_tools_for("nonstandard_review")) == {
        "fitment_lookup", "install_rules_lookup", "modification_lookup", "manual_search",
    }
    assert set(allowed_tools_for("analysis_report")) == {"customer_history", "sales_analysis", "report_generation"}
    with pytest.raises(ValueError):
        allowed_tools_for("standard_quote")


def test_budget_can_be_set_from_environment(monkeypatch):
    monkeypatch.setenv("AGENT_MAX_TOOL_CALLS", "3")
    assert AgentPolicy.from_env().max_tool_calls == 3


@pytest.mark.parametrize("kwargs", [{"max_tool_calls": 0}, {"tool_timeout_s": 0}, {"model_max_retries": -1}])
def test_invalid_policy_is_rejected(kwargs):
    with pytest.raises(ValueError):
        AgentPolicy(**kwargs)


# ---- 4.1 graph paths and transitions (4.7: normal finish, finish after a tool call) ----

def test_normal_finish_without_tool_calls():
    result, model, invoker = run_nonstandard([reply(FINAL_EMPTY)])

    assert result.status == "completed"
    assert result.result["kind"] == "technician_prefill"
    assert path(result) == [(None, "agent_model"), ("agent_model", "finalize")]
    assert invoker.calls == []
    assert len(model.calls) == 1


def test_finish_after_a_tool_call_uses_the_tool_result():
    result, model, invoker = run_nonstandard([reply(tool_calls=[FJ40_FITMENT]), reply(FINAL_BP)])

    assert result.status == "completed"
    assert result.result["main_part"] == "BP-FJ40-78"
    assert invoker.calls == ["fitment_lookup"]
    assert result.tool_calls_used == 1
    assert path(result) == [
        (None, "agent_model"),
        ("agent_model", "tool_exec"),
        ("tool_exec", "agent_model"),
        ("agent_model", "finalize"),
    ]
    # Second model call sees: system, user, assistant tool call, tool result.
    assert model.calls[1]["messages"] == 4


def test_every_transition_records_reason_and_time():
    result, _, _ = run_nonstandard([reply(tool_calls=[FJ40_FITMENT]), reply(FINAL_BP)])

    assert all(t["reason"] for t in result.transitions)
    assert all(t["at"] for t in result.transitions)
    assert [t["reason"] for t in result.transitions] == [
        "run_started", "tool_calls_present", "tool_results_appended", "final_output_valid",
    ]


# ---- 4.2 tool rules --------------------------------------------------------------

def test_bad_arguments_are_returned_to_the_model_and_not_executed():
    bad_year = {"make": "toyota", "model": "fj40", "year": "abc", "part_type": "body_panels"}
    result, model, invoker = run_nonstandard([reply(tool_calls=[("fitment_lookup", bad_year)]), reply(FINAL_EMPTY)])

    assert invoker.calls == []
    assert result.tool_log[0]["error_type"] == "ValidationError"
    assert result.tool_calls_used == 1
    assert result.status == "completed"
    # The model's next call sees the error as a tool message: system, user, assistant tool call, tool error.
    assert model.calls[1]["messages"] == 4


def test_argument_text_that_is_not_json_is_not_executed():
    result, _, invoker = run_nonstandard([reply(tool_calls=[("fitment_lookup", "{not json")]), reply(FINAL_EMPTY)])

    assert invoker.calls == []
    assert result.tool_log[0]["error_type"] == "ValidationError"
    assert result.tool_results[0].error_message == "arguments are not valid JSON"


def test_disallowed_tool_is_not_executed_and_counts_toward_budget():
    result, _, invoker = run_nonstandard(
        [reply(tool_calls=[("customer_history", {"customer_id": "B204"})]), reply(FINAL_EMPTY)]
    )

    assert invoker.calls == []
    assert result.tool_log[0]["error_type"] == "ToolNotAllowed"
    assert result.tool_calls_used == 1
    assert result.status == "completed"


def test_rejected_calls_count_toward_budget_and_later_calls_are_not_executed():
    disallowed = ("customer_history", {"customer_id": "B204"})
    policy = AgentPolicy(max_tool_calls=2)
    result, model, invoker = run_nonstandard(
        [reply(tool_calls=[FJ40_FITMENT, disallowed, FJ40_1979]), reply(FINAL_EMPTY)], policy=policy,
    )

    assert invoker.calls == ["fitment_lookup"]  # the disallowed call is rejected, the third is not executed
    assert result.tool_calls_used == 2
    assert [entry["tool_name"] for entry in result.tool_log] == ["fitment_lookup", "customer_history"]
    assert result.status == "completed"
    assert model.calls[1]["tools"] == []  # budget used up, so the next turn has no tool schemas


def test_calls_after_the_budget_in_one_turn_get_a_tool_error_and_are_not_executed():
    policy = AgentPolicy(max_tool_calls=2)
    result, model, invoker = run_nonstandard(
        [reply(tool_calls=[FJ40_FITMENT, FJ40_1979, FJ40_1980]), reply(FINAL_EMPTY)], policy=policy,
    )

    assert invoker.calls == ["fitment_lookup", "fitment_lookup"]
    assert result.tool_calls_used == 2
    assert result.status == "completed"
    # system, user, assistant tool calls, one tool message per call (the third is a budget error),
    # and the final-turn note that the budget is used up.
    assert model.calls[1]["messages"] == 7


def test_budget_exhaustion_gives_the_model_one_final_turn_without_tools():
    policy = AgentPolicy(max_tool_calls=3)
    script = [reply(tool_calls=[FJ40_FITMENT]), reply(tool_calls=[FJ40_1979]), reply(tool_calls=[FJ40_1980]),
              reply(FINAL_BP)]
    result, model, invoker = run_nonstandard(script, policy=policy)

    assert result.status == "completed"
    assert result.result["main_part"] == "BP-FJ40-78"
    assert invoker.calls == ["fitment_lookup"] * 3
    assert result.tool_calls_used == 3
    assert model.calls[-1]["tools"] == []
    assert last_reason(result, "agent_model") == "budget_exhausted"
    assert path(result)[-1] == ("agent_model", "finalize")


def test_final_turn_that_requests_a_tool_degrades_without_executing_it():
    policy = AgentPolicy(max_tool_calls=2)
    script = [reply(tool_calls=[FJ40_FITMENT]), reply(tool_calls=[FJ40_1979]),
              reply(tool_calls=[FJ40_1980])]
    result, model, invoker = run_nonstandard(script, policy=policy)

    assert result.status == "degraded"
    assert result.failure["error_type"] == "OutputValidationError"
    assert invoker.calls == ["fitment_lookup", "fitment_lookup"]  # the request on the final turn is not run
    assert model.calls[-1]["tools"] == []
    assert last_reason(result, "degrade") == "output_validation_failed"


def test_repeat_of_an_earlier_call_returns_the_stored_result_and_is_not_counted():
    seen = []

    def second_turn(messages, tools, timeout_s):
        seen.append(tool_outputs(messages, "fitment_lookup"))
        return reply(tool_calls=[FJ40_FITMENT])  # the same call again

    def final_turn(messages, tools, timeout_s):
        seen.append(tool_outputs(messages, "fitment_lookup"))
        return reply(FINAL_BP)

    result, model, invoker = run_nonstandard(
        [reply(tool_calls=[FJ40_FITMENT]), second_turn, final_turn],
    )

    assert result.status == "completed"
    assert invoker.calls == ["fitment_lookup"]  # executed once
    assert result.tool_calls_used == 1
    assert len(seen[0]) == 1  # the second turn sees the first result
    # The final turn sees the first result and the repeat's reply, which is the same stored result.
    assert len(seen[1]) == 2 and seen[1][0] == seen[1][1]
    assert result.tool_log[0]["tool_name"] == "fitment_lookup"
    assert len(result.tool_log) == 1
    # A turn of repeats only makes the next turn a final turn, so the loop ends.
    assert model.calls[2]["tools"] == []


def test_repeats_only_turn_forces_the_final_turn_and_can_still_finish():
    result, model, invoker = run_nonstandard(
        [reply(tool_calls=[FJ40_FITMENT]), reply(tool_calls=[FJ40_FITMENT]), reply(FINAL_BP)],
    )

    assert result.status == "completed"
    assert invoker.calls == ["fitment_lookup"]
    assert result.tool_calls_used == 1
    assert last_reason(result, "agent_model") == "repeats_only"
    assert model.calls[2]["tools"] == []


def test_tool_timeout_is_returned_to_the_model():
    class SlowTool(ToolRecorder):
        def __call__(self, name, args):
            time.sleep(0.6)
            return super().__call__(name, args)

    policy = AgentPolicy(tool_timeout_s=0.1)
    result, model, _ = run_nonstandard(
        [reply(tool_calls=[FJ40_FITMENT]), reply(FINAL_EMPTY)], policy=policy, invoker=SlowTool(),
    )

    assert result.tool_log[0]["error_type"] == "ToolTimeout"
    assert result.status == "completed"  # the model got the timeout as a tool error and finished
    assert result.failure is None


# ---- 4.7 timeouts (run limit and model limit) ----------------------------------------

def test_run_deadline_passed_between_steps_degrades():
    clock = FakeClock()

    class ClockJumpTool(ToolRecorder):
        def __call__(self, name, args):
            clock.advance(46.0)  # the run limit (45 s) has passed when the tool returns
            return super().__call__(name, args)

    result, model, _ = run_nonstandard(
        [reply(tool_calls=[FJ40_FITMENT]), reply(FINAL_BP)], clock=clock, invoker=ClockJumpTool(),
    )

    assert result.status == "degraded"
    assert result.failure["error_type"] == "RunDeadlineExceeded"
    assert len(model.calls) == 1
    assert last_reason(result, "degrade") == "total_timeout"


def test_reply_that_arrives_after_the_run_limit_is_not_used():
    clock = FakeClock()

    def late_final(messages, tools, timeout_s):
        clock.advance(46.0)
        return reply(FINAL_BP)

    result, model, _ = run_nonstandard([late_final], clock=clock)

    assert result.status == "degraded"
    assert result.result["kind"] == "technician_work_order"  # the late final answer is discarded
    assert result.failure["error_type"] == "RunDeadlineExceeded"


def test_model_timeouts_are_retried_then_degrade():
    result, model, _ = run_nonstandard([ModelTimeoutError("t"), ModelTimeoutError("t"), ModelTimeoutError("t")])

    assert result.status == "degraded"
    assert len(model.calls) == 3
    assert result.failure["node"] == "agent_model"
    assert result.failure["error_type"] == "ModelTimeout"
    assert last_reason(result, "degrade") == "model_failed"


def test_transient_server_error_is_retried_and_the_run_completes():
    clock = FakeClock()
    result, model, _ = run_nonstandard([ModelServerError("503"), reply(FINAL_EMPTY)], clock=clock)

    assert result.status == "completed"
    assert clock.sleeps == [1.0]
    assert [call["status"] for call in result.model_calls] == ["error", "ok"]


# ---- 4.7 output validation (Requirement 2.5) --------------------------------------

def test_non_json_final_output_degrades_without_retry():
    result, model, _ = run_nonstandard([reply("这是一段文字，不是 JSON")])

    assert result.status == "degraded"
    assert result.failure["error_type"] == "OutputValidationError"
    assert len(model.calls) == 1
    assert last_reason(result, "degrade") == "output_validation_failed"


def test_prefill_with_a_price_field_is_rejected():
    priced = json.dumps({"main_part": None, "final_price": 1.0}, ensure_ascii=False)
    result, _, _ = run_nonstandard([reply(priced)])

    assert result.status == "degraded"
    assert result.failure["error_type"] == "OutputValidationError"


def test_part_number_not_returned_by_a_tool_is_rejected():
    invented = json.dumps({"main_part": "XX-999", "accessories": []}, ensure_ascii=False)
    result, _, _ = run_nonstandard([reply(tool_calls=[FJ40_FITMENT]), reply(invented)])

    assert result.status == "degraded"
    assert "XX-999" in result.failure["message"]


# ---- 4.4 degrade through the subgraph, and 6.3 takeover ------------------------------

def test_degrade_gives_a_technician_work_order_with_the_review_note():
    script = [reply(tool_calls=[FJ40_FITMENT]), ModelServerError("503"), ModelServerError("503"), ModelServerError("503")]
    result, _, _ = run_nonstandard(script)

    assert result.status == "degraded"
    assert result.result["kind"] == "technician_work_order"
    assert result.result["needs_manual_review"] is True
    assert "需人工复核" in result.result["content"]
    assert "BP-FJ40-78" in result.result["content"]  # material from the tool result before the failure
    assert path(result)[-1] == ("agent_model", "degrade")


def test_analysis_for_an_unknown_customer_goes_to_takeover():
    script = [ModelServerError("503"), ModelServerError("503"), ModelServerError("503")]
    invoker = ToolRecorder()
    result, _, _ = run_analysis(script, invoker=invoker, customer_id="NO-SUCH")

    assert result.status == "waiting_takeover"
    assert result.result is None
    assert result.takeover["inquiry_text"] == ANALYSIS_INQUIRY
    assert result.takeover["state_before"] == "degrade_failed"
    assert result.takeover["failure"]["error_type"] == "ModelServerError"
    assert path(result)[-2:] == [("agent_model", "degrade"), ("degrade", "takeover")]
    # The degrade step looked the customer up through the tools and found no record.
    assert invoker.calls == ["customer_history"]
    assert [entry["phase"] for entry in result.tool_log] == ["degrade"]
    # A transition's reason is the one the source node gave for leaving it.
    assert last_reason(result, "takeover") == "customer_not_found"
    assert result.takeover["reason"] == "customer_not_found"


def test_takeover_is_not_created_when_degrade_succeeds():
    result, _, _ = run_nonstandard([ModelServerError("503"), ModelServerError("503"), ModelServerError("503")])

    assert result.status == "degraded"
    assert result.takeover is None
