"""Output validators and degrade templates (task 4.4, output part of 4.7).

Validates: Requirements 2.5, 6.2, 6.5
"""

import json

import pytest

from src.runtime.degrade import NEEDS_REVIEW_NOTE, DegradeContext, apply_degrade, customer_report_degraded
from src.runtime.outputs import (
    OutputValidationError,
    validate_analysis_completion,
    validate_technician_prefill,
)
from runtime_support import ToolRecorder
from src.tools.schemas import ToolResult


def _result(tool_name: str, output: dict) -> ToolResult:
    return ToolResult(tool_name=tool_name, ok=True, output=output)


FITMENT_OK = _result("fitment_lookup", {
    "found": True, "part_number": "BP-FJ40-78", "confidence": 0.95, "engine_match": None,
})


MANUAL_RESULT = _result("manual_search", {
    "query": "车身面板",
    "hits": [{"document": "FJ40 车身面板与悬挂安装手册", "section": "车身面板定位与固定",
              "snippet": "…", "score": 0.5, "source_label": "合成内容"}],
})


def _json(**fields) -> str:
    return json.dumps(fields, ensure_ascii=False)


# ---- technician prefill -------------------------------------------------------

def test_grounded_prefill_is_accepted():
    text = _json(main_part="BP-FJ40-78", accessories=[], findings=["置信度 0.95"],
                 manual_refs=["FJ40 车身面板与悬挂安装手册 / 车身面板定位与固定"], notes="")
    output = validate_technician_prefill(text, [FITMENT_OK, MANUAL_RESULT])

    assert output["kind"] == "technician_prefill"
    assert output["main_part"] == "BP-FJ40-78"


def test_fenced_json_is_accepted():
    text = "```json\n" + _json(main_part=None) + "\n```"
    assert validate_technician_prefill(text, [])["main_part"] is None


@pytest.mark.parametrize(
    "text, message",
    [
        (None, "no text"),
        ("", "no text"),
        ("不是 JSON", "not valid JSON"),
        ("[1, 2]", "not a JSON object"),
        (_json(main_part="BP-FJ40-78", final_price=100.0), "schema"),
        (_json(main_part="BP-FJ40-78", discount_rate=0.1), "schema"),
        (_json(main_part="BP-FJ40-78", route="normal_quote"), "schema"),
    ],
)
def test_prefill_rejects_bad_text_and_business_fields(text, message):
    with pytest.raises(OutputValidationError) as info:
        validate_technician_prefill(text, [FITMENT_OK])
    assert message in str(info.value)


def test_part_number_not_seen_in_tool_results_is_rejected():
    text = _json(main_part="XX-999", accessories=[])
    with pytest.raises(OutputValidationError, match="XX-999"):
        validate_technician_prefill(text, [FITMENT_OK])


def test_accessory_not_seen_in_tool_results_is_rejected():
    text = _json(main_part="BP-FJ40-78", accessories=["NOT-IN-TOOLS"])
    with pytest.raises(OutputValidationError, match="NOT-IN-TOOLS"):
        validate_technician_prefill(text, [FITMENT_OK])


def test_manual_reference_must_name_a_returned_document():
    text = _json(main_part="BP-FJ40-78", manual_refs=["随便写的手册"])
    with pytest.raises(OutputValidationError, match="manual_search"):
        validate_technician_prefill(text, [FITMENT_OK, MANUAL_RESULT])


def test_failed_tool_results_do_not_ground_part_numbers():
    failed = ToolResult.failure("fitment_lookup", "ToolTimeout", "slow")
    with pytest.raises(OutputValidationError):
        validate_technician_prefill(_json(main_part="BP-FJ40-78"), [failed])


# A code that a manual snippet carries, without any part_number field. The manual text contains it.
MANUAL_CODE_RESULT = _result("manual_search", {
    "query": "散热器 安装",
    "hits": [{"document": "FJ60 LS3 冷却系统改装手册", "section": "散热器安装",
              "snippet": "LS3 改装使用散热器 RAD-LS3-FJ60，安装前确认水管接口。", "score": 0.7,
              "source_label": "合成内容"}],
})


def test_code_that_appears_only_in_a_successful_manual_search_is_accepted():
    output = validate_technician_prefill(_json(main_part="RAD-LS3-FJ60", accessories=[]), [MANUAL_CODE_RESULT])

    assert output["main_part"] == "RAD-LS3-FJ60"


def test_code_that_appears_in_no_tool_output_is_rejected():
    text = _json(main_part="RAD-LS3-FJ99", accessories=[])
    with pytest.raises(OutputValidationError, match="RAD-LS3-FJ99"):
        validate_technician_prefill(text, [FITMENT_OK, MANUAL_CODE_RESULT])


def test_code_that_appears_only_in_a_failed_tool_output_is_rejected():
    failed = ToolResult.failure("manual_search", "ToolTimeout", "RAD-LS3-FJ60 search timed out")
    with pytest.raises(OutputValidationError, match="RAD-LS3-FJ60"):
        validate_technician_prefill(_json(main_part="RAD-LS3-FJ60"), [failed])


@pytest.mark.parametrize(
    "code, results",
    [
        # The model typed this code as the search query. The search echoes the query back.
        ("XX-404", [_result("manual_search", {"query": "XX-404 散热器", "hits": []})]),
        # A longer code contains the prefix, but the prefix is not a separate code.
        ("BP-FJ40-7", [FITMENT_OK]),
        # Matching is case-sensitive.
        ("bp-fj40-78", [FITMENT_OK]),
        # A hyphenated prefix of a longer code is part of that code.
        ("BP-FJ40", [FITMENT_OK]),
    ],
)
def test_code_match_ignores_echoed_queries_partial_codes_and_case(code, results):
    with pytest.raises(OutputValidationError, match=code):
        validate_technician_prefill(_json(main_part=code), results)


def test_code_only_in_findings_is_rejected_when_no_tool_output_has_it():
    text = _json(main_part="BP-FJ40-78", findings=["备选件 RAD-LS3-FJ99 可能适用"])
    with pytest.raises(OutputValidationError, match="RAD-LS3-FJ99"):
        validate_technician_prefill(text, [FITMENT_OK])


def test_code_only_in_notes_is_rejected_when_no_tool_output_has_it():
    text = _json(main_part="BP-FJ40-78", notes="另需确认 SUS-FJ40-XX 的库存")
    with pytest.raises(OutputValidationError, match="SUS-FJ40-XX"):
        validate_technician_prefill(text, [FITMENT_OK])


def test_code_in_findings_found_in_a_successful_tool_output_is_accepted():
    text = _json(main_part=None, findings=["适配件 BP-FJ40-78 与车型匹配"])
    output = validate_technician_prefill(text, [FITMENT_OK])

    assert output["findings"] == ["适配件 BP-FJ40-78 与车型匹配"]


def test_code_in_findings_found_only_in_a_failed_tool_output_is_rejected():
    failed = ToolResult.failure("manual_search", "ToolTimeout", "RAD-LS3-FJ60 search timed out")
    text = _json(main_part=None, findings=["RAD-LS3-FJ60 可能适用"])
    with pytest.raises(OutputValidationError, match="RAD-LS3-FJ60"):
        validate_technician_prefill(text, [failed])


def test_free_text_tokens_that_are_not_codes_are_not_checked():
    # A date, a range and a word with a hyphen have no letter-and-digit shape, so they are not codes.
    text = _json(main_part="BP-FJ40-78", findings=["交期 2-3 周，车型 1975-1978，Off-Road 套件"])
    output = validate_technician_prefill(text, [FITMENT_OK])

    assert output["main_part"] == "BP-FJ40-78"


# ---- code_sources: the tools that returned each code (task 4.18) ----------------

def test_code_sources_lists_every_successful_tool_that_carries_the_code_once():
    # RAD-LS3-FJ60 is in the fitment output and in the manual snippet. fitment_lookup is called twice.
    fitment = _result("fitment_lookup", {"found": True, "part_number": "RAD-LS3-FJ60"})
    text = _json(main_part="RAD-LS3-FJ60", accessories=[])
    output = validate_technician_prefill(text, [fitment, MANUAL_CODE_RESULT, fitment])

    assert output["code_sources"] == {"RAD-LS3-FJ60": ["fitment_lookup", "manual_search"]}


def test_code_sources_skips_a_failed_tool_that_names_the_code():
    failed = ToolResult.failure("manual_search", "ToolTimeout", "BP-FJ40-78 search timed out")
    text = _json(main_part="BP-FJ40-78", accessories=[])
    output = validate_technician_prefill(text, [failed, FITMENT_OK])

    assert output["code_sources"] == {"BP-FJ40-78": ["fitment_lookup"]}


def test_code_sources_holds_only_tool_names_and_codes():
    text = _json(main_part="BP-FJ40-78", accessories=["RAD-LS3-FJ60"], findings=["参考 RAD-LS3-FJ60"])
    output = validate_technician_prefill(text, [FITMENT_OK, MANUAL_CODE_RESULT])

    assert output["code_sources"] == {"BP-FJ40-78": ["fitment_lookup"], "RAD-LS3-FJ60": ["manual_search"]}
    assert json.loads(json.dumps(output)) == output
    # The manual snippet text is not stored, only the tool name.
    assert "散热器" not in json.dumps(output["code_sources"], ensure_ascii=False)


# ---- analysis completion ------------------------------------------------------

def test_analysis_completion_uses_the_report_generation_result():
    report = _result("report_generation", {"report_type": "customer_analysis", "title": "T", "content": "C"})
    output = validate_analysis_completion("完成", [report])

    assert output == {"kind": "customer_report", "report_type": "customer_analysis", "title": "T", "content": "C"}


def test_analysis_completion_without_a_report_is_rejected():
    with pytest.raises(OutputValidationError, match="report_generation"):
        validate_analysis_completion("完成", [_result("sales_analysis", {"found": True})])


# ---- degrade templates (4.4) ----------------------------------------------------

def test_technician_work_order_carries_review_note_and_only_tool_material():
    ctx = DegradeContext(
        task_type="nonstandard_review", inquiry_text="丰田FJ40的车身面板，改装 LS3",
        vehicle_text="toyota fj40 1978", tool_results=(FITMENT_OK, MANUAL_RESULT),
        failure="ModelTimeout: no response",
    )
    output = apply_degrade(ctx)

    assert output["kind"] == "technician_work_order"
    assert output["needs_manual_review"] is True
    assert NEEDS_REVIEW_NOTE in output["content"]
    assert "BP-FJ40-78" in output["content"]
    assert "FJ40 车身面板与悬挂安装手册 / 车身面板定位与固定" in output["content"]
    for forbidden in ("价格", "折扣", "$"):
        assert forbidden not in output["content"]


def test_technician_work_order_without_tool_material_says_so():
    ctx = DegradeContext("nonstandard_review", "丰田FJ40", "toyota", (), "ModelTimeout: x")
    assert "没有可用资料" in apply_degrade(ctx)["content"]


def _calls_with_failure(recorder: ToolRecorder, failing: str):
    """Tool calls for customer_report_degraded: real tools, except that `failing` returns a failed result."""

    def call(name, args):
        if name == failing:
            return ToolResult.failure(name, "ToolTimeout", "no result")
        return recorder(name, args)

    return call


def test_customer_report_degrade_prints_the_metrics_from_its_own_calls():
    recorder = ToolRecorder()  # real tool functions over MockDataSource

    outcome = customer_report_degraded("B204", recorder)

    assert outcome.result["kind"] == "customer_report_degraded"
    assert "$3,393.47" in outcome.result["content"]  # cumulative amount from sales_analysis
    assert "降级说明" in outcome.result["content"]
    assert recorder.calls == ["customer_history", "sales_analysis", "report_generation"]


@pytest.mark.parametrize("failing, reason", [
    ("customer_history", "customer_history_failed"),
    ("sales_analysis", "sales_analysis_failed"),
    ("report_generation", "report_generation_failed"),
])
def test_customer_report_degrade_gives_no_report_when_a_call_fails(failing, reason):
    outcome = customer_report_degraded("B204", _calls_with_failure(ToolRecorder(), failing))

    assert outcome.result is None
    assert outcome.reason == reason


def test_customer_report_degrade_stops_at_an_unknown_customer():
    recorder = ToolRecorder()

    outcome = customer_report_degraded("NO-SUCH", recorder)

    assert outcome.result is None
    assert outcome.reason == "customer_not_found"
    assert recorder.calls == ["customer_history"]


def test_customer_report_degrade_without_a_customer_id_makes_no_call():
    recorder = ToolRecorder()

    outcome = customer_report_degraded(None, recorder)

    assert outcome.result is None
    assert outcome.reason == "customer_id_missing"
    assert recorder.calls == []


def test_no_template_for_standard_quote():
    ctx = DegradeContext("standard_quote", "x", "y", (), "z")
    assert apply_degrade(ctx) is None
