"""Model replies whose text fields are lists (task 4.15).

make, model, part_type and engine get string methods downstream. A list used to raise AttributeError and
send the inquiry to the rule fallback (eval case 14). Normalization now takes the first non-empty string
from a list, treats a list with no string as missing (and records it in the trace), and leaves a plain
string unchanged. No model is called: the request method returns a fixed reply.

Validates: Requirements 6.2, 8.3
"""

import json

import pytest

from src.agent.graph import process_inquiry
from src.agent.llm_service import LLMService, _text_field

pytestmark = pytest.mark.usefixtures("no_llm_network")

# Eval case 14 (src/evaluation/cases.py). The text is the same as the case text.
CASE_14_INQUIRY = "1978年丰田FJ40，车身面板和悬挂套件各2套"


def _reply(**fields) -> str:
    """A JSON model reply for case 14, with some fields replaced."""
    payload = {
        "make": "toyota", "model": "fj40", "year": 1978, "engine": None,
        "part_type": "body_panels", "quantity": 2, "requirements": [],
    }
    payload.update(fields)
    return json.dumps(payload, ensure_ascii=False)


def _answer(monkeypatch, reply: str) -> None:
    """Make the model request return this reply. The fixture still blocks the network for everything else."""
    monkeypatch.setattr(LLMService, "_call_deepseek", lambda self, prompt: reply)


def _failures(state):
    return [event for event in state["trace_events"] if event["kind"] == "failure"]


@pytest.mark.parametrize("value", ["Toyota", "", "unknown"])
def test_string_and_null_values_are_returned_unchanged(value):
    assert _text_field("make", value) == (value, None)
    assert _text_field("engine", None) == (None, None)


@pytest.mark.parametrize(
    "value, expected",
    [
        (["toyota"], "toyota"),
        (["", "  ", "ford"], "ford"),
        (["Toyota", "丰田"], "Toyota"),
        ([" exhaust ", "brake"], "exhaust"),
    ],
)
def test_list_of_strings_takes_the_first_non_empty_string(value, expected):
    assert _text_field("part_type", value) == (expected, None)


@pytest.mark.parametrize("value", [[1, 2], [None], [{"name": "toyota"}], [["toyota"]], [True]])
def test_list_with_no_string_is_missing_and_reported(value):
    text, issue = _text_field("part_type", value)

    assert text is None
    assert issue.error_type == "FieldTypeError"
    assert "part_type" in issue.message


def test_empty_list_is_missing_without_a_recorded_issue():
    assert _text_field("engine", []) == (None, None)


@pytest.mark.parametrize("value", [5, 2.0, {"a": 1}, True])
def test_other_non_string_types_are_unusable(value):
    with pytest.raises(ValueError, match="应为字符串"):
        _text_field("model", value)


def test_plain_string_reply_is_unchanged(monkeypatch):
    _answer(monkeypatch, _reply(engine="5.0L V8", part_type="exhaust"))

    outcome = LLMService().extract_with_outcome(CASE_14_INQUIRY)

    assert outcome.mode == "llm"
    assert outcome.failure is None
    assert outcome.field_issues == ()
    assert outcome.params == {
        "make": "toyota", "model": "fj40", "year": 1978, "engine": "5.0L V8",
        "part_type": "exhaust", "quantity": 2, "requirements": [],
    }


def test_list_fields_use_the_first_string_and_do_not_fall_back(monkeypatch):
    _answer(monkeypatch, _reply(make=["Toyota"], model=["FJ40"], part_type=["body_panels", "suspension"],
                                engine=["5.0L V8"]))

    outcome = LLMService().extract_with_outcome(CASE_14_INQUIRY)

    assert outcome.mode == "llm"
    assert outcome.failure is None
    assert outcome.field_issues == ()
    assert outcome.params["make"] == "toyota"
    assert outcome.params["model"] == "fj40"
    assert outcome.params["part_type"] == "body_panels"
    assert outcome.params["engine"] == "5.0L V8"


def test_list_of_non_strings_is_missing_for_the_completeness_check_and_is_reported(monkeypatch):
    _answer(monkeypatch, _reply(make=[1, 2], part_type=[{"name": "body"}]))
    service = LLMService()

    outcome = service.extract_with_outcome(CASE_14_INQUIRY)

    assert outcome.mode == "llm"  # the model's params are kept; no fallback
    assert outcome.failure is None
    assert outcome.params["make"] == "unknown"
    assert outcome.params["part_type"] == "unknown"
    assert [issue.error_type for issue in outcome.field_issues] == ["FieldTypeError", "FieldTypeError"]
    assert "make" in outcome.field_issues[0].message
    assert service.check_missing_critical_fields(outcome.params) == ["车辆品牌", "零件类型"]


def test_empty_engine_list_makes_exhaust_missing_the_engine_without_a_recorded_issue(monkeypatch):
    _answer(monkeypatch, _reply(part_type="exhaust", engine=[]))
    service = LLMService()

    outcome = service.extract_with_outcome(CASE_14_INQUIRY)

    assert outcome.field_issues == ()
    assert outcome.params["engine"] is None
    assert "发动机型号" in service.check_missing_critical_fields(outcome.params)


def test_other_non_string_type_still_falls_back_with_the_failure_recorded(monkeypatch):
    _answer(monkeypatch, _reply(model=5))

    outcome = LLMService().extract_with_outcome(CASE_14_INQUIRY)

    assert outcome.mode == "rule"
    assert outcome.failure.error_type == "ValueError"
    assert "model" in outcome.failure.message


def test_case_14_list_reply_runs_extraction_without_a_failure_or_fallback(monkeypatch):
    _answer(monkeypatch, _reply(make=["Toyota"], part_type=["body_panels", "suspension"]))

    def no_fallback(self, inquiry_text):
        raise AssertionError("the rule fallback must not run for a list reply")

    monkeypatch.setattr(LLMService, "_fallback_extraction", no_fallback)

    state = process_inquiry(CASE_14_INQUIRY)

    assert _failures(state) == []
    assert any(line.startswith("参数提取完成") for line in state["execution_trace"])
    params = state["extracted_params"]
    assert (params.make, params.model, params.year, params.quantity) == ("toyota", "fj40", 1978, 2)


def test_list_of_non_strings_in_a_real_run_is_traced_and_the_field_is_missing(monkeypatch):
    _answer(monkeypatch, _reply(make=[1]))

    state = process_inquiry(CASE_14_INQUIRY)

    failures = _failures(state)
    assert [(f["node"], f["error_type"], f["extraction_mode"]) for f in failures] == [
        ("parameter_extraction", "FieldTypeError", "llm"),
    ]
    assert "车辆品牌" in state["missing_fields"]
