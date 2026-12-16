"""Tracer (task 5.1): events, sensitive-key removal, argument summaries, and traces of real runs.

Validates: Requirements 8.1, 8.2, 8.3 and Property 6 (complete transitions), Property 7 (visible failure).

Agent runs use a scripted model and the real tool functions (tests/runtime_support.py). Workflow runs
use process_inquiry with the phase-1 LLM disabled (the no_llm_network fixture).
"""

import json

import httpx
import pytest

from src.agent import graph as graph_module
from src.agent import llm_service as llm_service_module
from src.agent.graph import process_inquiry
from src.agent.llm_service import LLMService
from src.runtime.assistants import AgentRuntime
from src.runtime.model import ModelTimeoutError
from src.runtime.policy import AgentPolicy
from src.runtime.subgraph import run_agent
from src.tools.schemas import ToolResult
from src.tracing import Tracer, scrub_message, strip_sensitive, summarize_arguments
from src.tracing.redact import scrub_error, scrub_values
from src.utils import config_manager
from runtime_support import FakeClock, ScriptedModel, ToolRecorder, reply

pytestmark = pytest.mark.usefixtures("no_llm_network")

# The real request method, captured at import time. The no_llm_network fixture replaces it during each test.
_REAL_CALL_DEEPSEEK = LLMService._call_deepseek

INQUIRY = "丰田FJ40的车身面板，改装 LS3 发动机"
VEHICLE = "toyota fj40 1978，零件 body_panels，数量 1"
FJ40_FITMENT = ("fitment_lookup", {"make": "toyota", "model": "fj40", "year": 1978, "part_type": "body_panels"})
FINAL_BP = json.dumps(
    {"main_part": "BP-FJ40-78", "accessories": [], "findings": ["适配置信度较高"], "manual_refs": [], "notes": ""},
    ensure_ascii=False,
)
FINAL_EMPTY = json.dumps({"main_part": None, "accessories": [], "findings": [], "manual_refs": [], "notes": ""})
SECRET_KEY = "sk-SECRET-VALUE-123456"
SECRET_BEARER = "Bearer sk-SECRET-VALUE-789012"


def _messages(text):
    return [{"role": "system", "content": "test system prompt"}, {"role": "user", "content": text}]


def run_nonstandard(script, *, invoke_tool=None):
    clock = FakeClock()
    return run_agent(
        task_type="nonstandard_review", inquiry_text=INQUIRY, vehicle_text=VEHICLE,
        messages=_messages(INQUIRY), model=ScriptedModel(script),
        invoke_tool=invoke_tool or ToolRecorder(), policy=AgentPolicy(), clock=clock, sleep=clock.sleep,
    )


def kinds(events, kind):
    return [event for event in events if event["kind"] == kind]


def trace_text(events) -> str:
    return json.dumps(list(events), ensure_ascii=False)


# ---- argument summaries and sensitive keys (8.3) ----------------------------------------

def test_summary_is_capped_at_200_characters():
    summary = summarize_arguments({"query": "车身" * 300})

    assert len(summary) == 200
    assert summary.endswith("...")


def test_short_arguments_are_kept_whole():
    assert summarize_arguments('{"make": "toyota", "model": "fj40"}') == '{"make": "toyota", "model": "fj40"}'


@pytest.mark.parametrize("key", [
    "api_key", "API_KEY", "x-api-key", "secret", "client_secret", "password", "authorization",
    "Authorization", "access_token", "token", "auth_token",
])
def test_sensitive_keys_are_removed_at_any_depth(key):
    arguments = {"query": "车身面板", key: "SECRET-VALUE", "nested": [{key: "SECRET-VALUE", "ok": 1}]}

    summary = summarize_arguments(arguments)

    assert "SECRET-VALUE" not in summary
    assert key not in summary
    assert '"ok": 1' in summary


def test_token_count_fields_are_not_treated_as_credentials():
    kept = strip_sensitive({"max_tokens": 10, "prompt_tokens": 5, "query": "x"})

    assert kept == {"max_tokens": 10, "prompt_tokens": 5, "query": "x"}


def test_unparsed_arguments_are_not_echoed():
    summary = summarize_arguments('{"api_key": "sk-SECRET-VALUE", "query": "broken')

    assert "sk-SECRET-VALUE" not in summary
    assert summary.startswith("<unparsed arguments")


def test_bearer_credentials_in_text_are_replaced():
    summary = summarize_arguments({"note": "use Bearer sk-SECRET-VALUE here"})

    assert "sk-SECRET-VALUE" not in summary
    assert "Bearer <redacted>" in summary


def test_failure_message_hides_secret_field_names():
    arguments = '{"query": "车身", "api_key": "sk-SECRET-VALUE"}'

    message = scrub_message("api_key: Extra inputs are not permitted", arguments)

    assert message == "<sensitive field>: Extra inputs are not permitted"


# ---- Tracer events -----------------------------------------------------------------------

def test_call_node_records_transition_entry_and_exit():
    tracer = Tracer()

    result = tracer.call_node("first", lambda state: {"reason": "done"}, {}, reason_of=lambda r: r["reason"])

    assert result == {"reason": "done"}
    assert [event["kind"] for event in tracer.events] == ["transition", "node_enter", "node_exit"]
    transition, entry, exit_ = tracer.events
    assert transition["from"] is None and transition["to"] == "first" and transition["reason"] == "run_started"
    assert entry["node"] == "first"
    assert exit_["status"] == "ok" and exit_["reason"] == "done" and exit_["duration_ms"] >= 0


def test_second_node_transition_reason_is_the_previous_exit_reason():
    tracer = Tracer()
    tracer.call_node("a", lambda s: {"reason": "a_done"}, {}, reason_of=lambda r: r["reason"])
    tracer.call_node("b", lambda s: {"reason": "b_done"}, {}, reason_of=lambda r: r["reason"])

    transitions = kinds(tracer.events, "transition")
    assert [(t["from"], t["to"], t["reason"]) for t in transitions] == [
        (None, "a", "run_started"),
        ("a", "b", "a_done"),
    ]


def test_node_failure_result_is_recorded_once_as_failed_node():
    tracer = Tracer()
    failure = {"node": "boom", "error_type": "Broken", "message": "it broke"}

    tracer.call_node("boom", lambda s: {"failure": failure, "reason": "gave_up"}, {},
                     reason_of=lambda r: r["reason"])

    assert kinds(tracer.events, "failure") == [
        {"kind": "failure", "node": "boom", "error_type": "Broken", "message": "it broke", "at": tracer.events[-2]["at"]}
    ]
    assert kinds(tracer.events, "node_exit")[0]["status"] == "failed"


def test_node_exception_is_recorded_and_reraised():
    tracer = Tracer()

    def explode(state):
        raise ValueError("bad input")

    with pytest.raises(ValueError):
        tracer.call_node("explode", explode, {}, reason_of=lambda r: "")

    failure = kinds(tracer.events, "failure")[0]
    assert (failure["node"], failure["error_type"], failure["message"]) == ("explode", "ValueError", "bad input")
    assert kinds(tracer.events, "node_exit")[0]["status"] == "failed"


def test_events_are_plain_json_types():
    tracer = Tracer()
    tracer.call_node("n", lambda s: {"reason": "r"}, {}, reason_of=lambda r: r["reason"])
    tracer.route(task_type="standard_quote", mode="workflow", reasons=["x"])
    tracer.run_end("completed")

    assert json.loads(json.dumps(tracer.events)) == tracer.events


# ---- agent run traces (8.1, 8.2) -------------------------------------------------------

def test_normal_agent_run_is_fully_traced():
    result = run_nonstandard([reply(tool_calls=[FJ40_FITMENT]), reply(FINAL_BP)])

    assert result.status == "completed"
    events = list(result.trace)
    entered = [event["node"] for event in kinds(events, "node_enter")]
    assert entered == ["agent_model", "tool_exec", "agent_model", "finalize"]

    traced_transitions = [(t["from"], t["to"], t["reason"]) for t in kinds(events, "transition")]
    assert traced_transitions == [(t["from"], t["to"], t["reason"]) for t in result.transitions]

    models = kinds(events, "model_call")
    assert [(m["status"], m["prompt_tokens"], m["completion_tokens"], m["purpose"]) for m in models] == [
        ("ok", 100, 20, "nonstandard_review"),
        ("ok", 100, 20, "nonstandard_review"),
    ]

    tools = kinds(events, "tool_call")
    assert [(t["tool"], t["ok"], t["error_type"]) for t in tools] == [("fitment_lookup", True, None)]
    assert tools[0]["args_summary"].startswith('{"make": "toyota"')

    assert kinds(events, "failure") == []
    assert events[-1] == {"kind": "run_end", "status": "completed", "at": events[-1]["at"]}


def test_failed_tool_call_appears_as_failure_event():
    def unavailable(name, args):
        return ToolResult.failure(name, "BackendDown", "service unavailable")

    result = run_nonstandard([reply(tool_calls=[FJ40_FITMENT]), reply(FINAL_EMPTY)], invoke_tool=unavailable)

    tools = kinds(result.trace, "tool_call")
    assert [(t["tool"], t["ok"], t["error_type"]) for t in tools] == [("fitment_lookup", False, "BackendDown")]
    failures = kinds(result.trace, "failure")
    assert [(f["node"], f["error_type"], f["message"]) for f in failures] == [
        ("tool_exec", "BackendDown", "service unavailable"),
    ]


def test_failed_model_call_appears_as_failure_events_and_degrades():
    script = [ModelTimeoutError("no response within 30.0s") for _ in range(3)]

    result = run_nonstandard(script)

    assert result.status == "degraded"
    models = kinds(result.trace, "model_call")
    assert [(m["status"], m["error_type"], m["attempt"]) for m in models] == [
        ("error", "ModelTimeout", 0), ("error", "ModelTimeout", 1), ("error", "ModelTimeout", 2),
    ]
    failures = kinds(result.trace, "failure")
    # One event per failed attempt. The terminal failure that ends the step is not recorded a second time.
    assert [(f["node"], f["error_type"]) for f in failures] == [("agent_model", "ModelTimeout")] * 3
    exits = {event["node"]: event["status"] for event in kinds(result.trace, "node_exit")}
    assert exits["agent_model"] == "failed"
    assert exits["degrade"] == "ok"
    assert kinds(result.trace, "run_end")[0]["status"] == "degraded"


def test_long_argument_is_truncated_in_trace_but_the_call_still_runs():
    invoker = ToolRecorder()
    long_query = "车身" * 100  # 200 characters, the schema maximum for manual_search

    result = run_nonstandard(
        [reply(tool_calls=[("manual_search", {"query": long_query})]), reply(FINAL_EMPTY)],
        invoke_tool=invoker,
    )

    assert "manual_search" in invoker.calls
    summary = kinds(result.trace, "tool_call")[0]["args_summary"]
    assert len(summary) <= 200
    assert summary.endswith("...")


def test_secret_key_in_tool_arguments_never_appears_in_trace():
    arguments = {"query": "车身面板", "api_key": SECRET_KEY, "authorization": SECRET_BEARER}

    result = run_nonstandard([reply(tool_calls=[("manual_search", arguments)]), reply(FINAL_EMPTY)])

    text = trace_text(result.trace)
    assert SECRET_KEY not in text
    assert "sk-SECRET" not in text
    assert "api_key" not in text
    assert "authorization" not in text
    # The call was rejected by the schema, and the trace still shows it as a failed tool call.
    assert kinds(result.trace, "tool_call")[0]["ok"] is False


# ---- workflow traces (1.4, 8.1, 8.2) -----------------------------------------------------

STANDARD_NODE_PATH = [
    "router", "parameter_extraction", "completeness_check", "customer_query",
    "knowledge_query", "confidence_check", "inventory_check", "discount_check", "generate_final_output",
]


def test_workflow_trace_has_route_nodes_transitions_and_final_status():
    state = process_inquiry("B204 上次的同样的零件")
    events = state["trace_events"]

    assert [e["node"] for e in kinds(events, "node_enter")] == STANDARD_NODE_PATH
    route = kinds(events, "route")[0]
    assert (route["task_type"], route["mode"]) == (state["task_type"], state["mode"])
    assert route["reasons"] == state["routing_reasons"]
    transitions = kinds(events, "transition")
    assert [(t["from"], t["to"]) for t in transitions] == [(None, "router")] + list(
        zip(STANDARD_NODE_PATH, STANDARD_NODE_PATH[1:])
    )
    assert transitions[1]["reason"] == state["execution_trace"][1]  # the router's own trace line
    # The LLM is disabled here (no_llm_network), so parameter extraction falls back to rules and that is the only failure.
    assert [(f["node"], f["error_type"], f["extraction_mode"]) for f in kinds(events, "failure")] == [
        ("parameter_extraction", "ConnectionError", "rule"),
    ]
    assert events[-1] == {"kind": "run_end", "status": state["status"], "at": events[-1]["at"]}


def test_workflow_failure_is_recorded_with_its_node(monkeypatch):
    def fail(missing_fields, params):
        raise RuntimeError("template unavailable")

    monkeypatch.setattr(graph_module.professional_output, "generate_follow_up", fail)

    state = process_inquiry("福特Mustang的排气系统")

    assert state["status"] == "waiting_takeover"
    failure = kinds(state["trace_events"], "failure")[0]
    assert failure["node"] == "followup"
    assert failure["error_type"] == "NodeFailure"
    assert "追问无法生成" in failure["message"]
    assert kinds(state["trace_events"], "run_end")[0]["status"] == "waiting_takeover"


def test_agent_branch_trace_is_stored_in_agent_output():
    clock = FakeClock()
    runtime = AgentRuntime(
        model=ScriptedModel([ModelTimeoutError("no response within 30.0s") for _ in range(3)]),
        invoke_tool=ToolRecorder(),
        policy=AgentPolicy(),
        clock=clock,
        sleep=clock.sleep,
    )

    state = process_inquiry(INQUIRY, agent_runtime=runtime)

    agent_trace = state["agent_output"]["trace"]
    assert [e["node"] for e in kinds(agent_trace, "node_enter")][0] == "agent_model"
    assert len(kinds(agent_trace, "model_call")) == 3
    assert kinds(agent_trace, "run_end")[0]["status"] == state["agent_output"]["status"]
    # The workflow trace records the technician assistant as one node, not its inner steps.
    workflow_nodes = [e["node"] for e in kinds(state["trace_events"], "node_enter")]
    assert "agent_model" not in workflow_nodes
    assert workflow_nodes[-1] == "technician_assist"


def test_error_outside_a_node_is_recorded_on_the_error_state(monkeypatch):
    class BrokenGraph:
        def invoke(self, state):
            raise RuntimeError("graph is broken")

    monkeypatch.setattr(graph_module, "create_agent_graph", lambda agent_runtime=None: BrokenGraph())

    state = process_inquiry("B204 上次的同样的零件")

    assert state["status"] == "failed"
    failure = kinds(state["trace_events"], "failure")[0]
    assert (failure["node"], failure["error_type"]) == ("graph", "RuntimeError")
    assert kinds(state["trace_events"], "run_end")[0]["status"] == "failed"


# ---- parameter extraction failures (task 4.13) ------------------------------------------

EXTRACTION_INQUIRY = "丰田FJ40的车身面板，1978年的，要2套"
FAKE_API_KEY = "sk-test-fake-key-0123456789abcdef"
FAKE_MYSQL_URL = "mysql+pymysql://fake_user:fake_password@127.0.0.1:3307/fake_db"
LLM_REPLY = json.dumps(
    {"make": "toyota", "model": "fj40", "year": 1978, "engine": None,
     "part_type": "body_panels", "quantity": 2, "requirements": []},
    ensure_ascii=False,
)


class UnreachableClient:
    """Stands in for the HTTP client. Every request fails at the connection, so nothing leaves the process."""

    def __init__(self, message: str) -> None:
        self.message = message

    def post(self, url, json=None):
        raise httpx.ConnectError(self.message)


def _unreachable_llm(monkeypatch, message: str) -> LLMService:
    """Make the real DeepSeek request method run against an unreachable client, with the fake key and MYSQL_URL set.

    The service is installed as the process-wide extraction service, so ParameterExtractionNode uses it.
    """
    monkeypatch.setenv("OPENAI_API_KEY", FAKE_API_KEY)
    monkeypatch.setenv("MYSQL_URL", FAKE_MYSQL_URL)
    monkeypatch.setattr(config_manager, "_config", None)
    monkeypatch.setattr(LLMService, "_call_deepseek", _REAL_CALL_DEEPSEEK)
    service = LLMService()
    service.client = UnreachableClient(message)
    monkeypatch.setattr(llm_service_module, "_llm_service", service)
    return service


def test_llm_extraction_failure_is_traced_and_rule_fallback_still_runs(monkeypatch):
    _unreachable_llm(monkeypatch, "connection refused by test")

    state = process_inquiry(EXTRACTION_INQUIRY)

    failures = kinds(state["trace_events"], "failure")
    assert [(f["node"], f["error_type"], f["extraction_mode"]) for f in failures] == [
        ("parameter_extraction", "ConnectError", "rule"),
    ]
    assert "connection refused by test" in failures[0]["message"]
    # The params are the rule-based fallback's output for this inquiry, the same as a direct rule extraction.
    expected = LLMService()._fallback_extraction(EXTRACTION_INQUIRY)
    params = state["extracted_params"]
    assert (params.make, params.model, params.part_type, params.year, params.quantity) == (
        expected["make"], expected["model"], expected["part_type"], expected["year"], expected["quantity"],
    )
    assert (params.make, params.model, params.part_type) == ("toyota", "fj40", "body_panels")
    assert state["missing_fields"] == []


def test_extraction_outcome_names_the_root_error_and_removes_the_api_key(monkeypatch):
    service = _unreachable_llm(monkeypatch, f"connection refused; Authorization: Bearer {FAKE_API_KEY}")

    outcome = service.extract_with_outcome(EXTRACTION_INQUIRY)

    assert outcome.mode == "rule"
    assert outcome.failure.error_type == "ConnectError"  # the cause, not the wrapping Exception
    assert FAKE_API_KEY not in outcome.failure.message
    assert "<redacted>" in outcome.failure.message
    assert outcome.params["make"] == "toyota"


def test_failure_event_has_no_api_key_or_mysql_url_and_is_bounded(monkeypatch):
    long_detail = "y" * 500
    _unreachable_llm(monkeypatch, f"connection refused {long_detail}; key {FAKE_API_KEY}")

    state = process_inquiry(EXTRACTION_INQUIRY)

    text = trace_text(state["trace_events"])
    assert FAKE_API_KEY not in text
    assert FAKE_MYSQL_URL not in text
    assert "fake_password" not in text
    failure = kinds(state["trace_events"], "failure")[0]
    assert len(failure["message"]) <= 300


def test_successful_llm_extraction_has_no_failure_event(monkeypatch):
    monkeypatch.setattr(LLMService, "_call_deepseek", lambda self, prompt: LLM_REPLY)

    outcome = LLMService().extract_with_outcome(EXTRACTION_INQUIRY)
    state = process_inquiry(EXTRACTION_INQUIRY)

    assert outcome.mode == "llm"
    assert outcome.failure is None
    assert kinds(state["trace_events"], "failure") == []
    assert state["extracted_params"].make == "toyota"


def test_error_outside_a_node_is_still_recorded_after_an_extraction_fallback(monkeypatch):
    class ExtractionThenBrokenGraph:
        def invoke(self, state):
            def extract(node_state):
                Tracer(node_state["trace_events"]).failure(
                    node="parameter_extraction", error_type="ConnectError",
                    message="connection refused", extraction_mode="rule",
                )
                return {"reason": "extracted"}

            Tracer(state["trace_events"]).call_node("parameter_extraction", extract, state,
                                                   reason_of=lambda result: result["reason"])
            raise RuntimeError("edge after extraction is broken")

    monkeypatch.setattr(graph_module, "create_agent_graph", lambda agent_runtime=None: ExtractionThenBrokenGraph())

    state = process_inquiry(EXTRACTION_INQUIRY)

    failures = kinds(state["trace_events"], "failure")
    assert [(f["node"], f["error_type"]) for f in failures] == [
        ("parameter_extraction", "ConnectError"),
        ("parameter_extraction", "RuntimeError"),
    ]
    assert failures[0]["extraction_mode"] == "rule"


def test_scrub_values_replaces_each_known_secret_and_skips_empty_values():
    assert scrub_values("key sk-1 and db pw", ["sk-1", "", "pw"]) == "key <redacted> and db <redacted>"


# ---- stored error text is redacted and bounded (task 4.14) ------------------------------

def _secret_env(monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", FAKE_API_KEY)
    monkeypatch.setenv("MYSQL_URL", FAKE_MYSQL_URL)
    monkeypatch.setattr(config_manager, "_config", None)


def test_scrub_error_removes_bearer_api_key_and_mysql_url(monkeypatch):
    _secret_env(monkeypatch)

    text = scrub_error(f"{FAKE_MYSQL_URL} / {FAKE_API_KEY} / Bearer sk-SECRET-VALUE-789012")

    assert FAKE_MYSQL_URL not in text
    assert FAKE_API_KEY not in text
    assert "sk-SECRET" not in text
    assert scrub_error("no secret here") == "no secret here"


def test_node_exception_is_stored_without_api_key_or_mysql_url_and_within_the_caps(monkeypatch):
    _secret_env(monkeypatch)
    message = f"customer lookup failed; key {FAKE_API_KEY}; url {FAKE_MYSQL_URL}; " + "x" * 500

    def broken(self, state):
        raise RuntimeError(message)

    monkeypatch.setattr(graph_module.CustomerHistoryNode, "__call__", broken)

    state = process_inquiry(EXTRACTION_INQUIRY)

    assert state["status"] == "failed"
    stored = str(state)
    assert FAKE_API_KEY not in stored
    assert FAKE_MYSQL_URL not in stored
    assert "fake_password" not in stored
    failure = next(event for event in kinds(state["trace_events"], "failure") if event["node"] == "customer_query")
    assert failure["error_type"] == "RuntimeError"
    assert "<redacted>" in failure["message"]
    assert len(failure["message"]) <= 300
    assert len(state["failure"]) <= len("RuntimeError: ") + 200
    assert len(state["final_output"]) <= len("系统处理出错: ") + 100
    trace_line = next(line for line in state["execution_trace"] if line.startswith("执行失败: "))
    assert len(trace_line) <= len("执行失败: ") + 50


def test_parameter_extraction_except_path_stores_scrubbed_line_within_its_cap(monkeypatch):
    _secret_env(monkeypatch)
    # The key starts at character 45, so it straddles the 50-character cap. Scrubbing before the cut
    # keeps the first characters of the key out of the stored line.
    message = "a" * 45 + FAKE_API_KEY

    def raising(text):
        raise RuntimeError(message)

    monkeypatch.setattr(graph_module, "extract_engine_text", raising)

    state = process_inquiry(EXTRACTION_INQUIRY)

    line = next(entry for entry in state["execution_trace"] if entry.startswith("参数提取失败"))
    payload = line.split(": ", 1)[1]
    assert len(payload) <= 50
    assert FAKE_API_KEY[:5] not in line
    assert FAKE_API_KEY not in str(state)
    assert FAKE_MYSQL_URL not in str(state)


def test_extraction_outcome_message_removes_mysql_url_as_well_as_the_api_key(monkeypatch):
    service = _unreachable_llm(monkeypatch, f"connection refused to {FAKE_MYSQL_URL}; key {FAKE_API_KEY}")

    outcome = service.extract_with_outcome(EXTRACTION_INQUIRY)

    assert FAKE_MYSQL_URL not in outcome.failure.message
    assert FAKE_API_KEY not in outcome.failure.message
