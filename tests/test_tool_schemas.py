"""Schema validation for the 8 tool input models and the ToolResult envelope."""

import pytest
from pydantic import ValidationError

from src.tools.schemas import (
    CustomerAnalysisReportInput,
    CustomerHistoryInput,
    FollowUpReportInput,
    FitmentLookupInput,
    InstallRulesInput,
    InventoryPricingInput,
    ManualSearchInput,
    ManualSearchOutput,
    ModificationLookupInput,
    ReportRequestAdapter,
    SalesAnalysisInput,
    SalesAnalysisOutput,
    ToolResult,
)

VALID_INPUTS = {
    FitmentLookupInput: {"make": "toyota", "model": "fj40", "year": 1976, "part_type": "body_panels"},
    InstallRulesInput: {"make": "jeep", "model": "wrangler_yj", "part_type": "suspension"},
    ModificationLookupInput: {"make": "toyota", "model": "fj60"},
    ManualSearchInput: {"query": "排气"},
    InventoryPricingInput: {"part_number": "BP-FJ40-78", "quantity": 3, "loyalty_tier": "vip"},
    CustomerHistoryInput: {"customer_id": "cust_001"},
    SalesAnalysisInput: {"customer_id": "cust_001"},
}


@pytest.mark.parametrize("model_cls", list(VALID_INPUTS), ids=lambda cls: cls.__name__)
def test_input_model_accepts_valid_arguments(model_cls):
    model_cls(**VALID_INPUTS[model_cls])


@pytest.mark.parametrize("model_cls", list(VALID_INPUTS), ids=lambda cls: cls.__name__)
def test_input_model_rejects_fields_outside_the_schema(model_cls):
    with pytest.raises(ValidationError):
        model_cls(**VALID_INPUTS[model_cls], unexpected_field="x")


@pytest.mark.parametrize(
    ("model_cls", "arguments"),
    [
        (InventoryPricingInput, {"part_number": "BP-FJ40-78", "quantity": 0}),
        (InventoryPricingInput, {"part_number": "BP-FJ40-78", "quantity": 1, "loyalty_tier": "gold"}),
        (InventoryPricingInput, {"part_number": "   ", "quantity": 1}),
        (FitmentLookupInput, {"make": "toyota", "model": "fj40", "year": 1800, "part_type": "body_panels"}),
        (ManualSearchInput, {"query": "排气", "top_k": 6}),
        (ManualSearchInput, {"query": "   "}),
        (CustomerHistoryInput, {"customer_id": ""}),
    ],
)
def test_input_model_rejects_invalid_values(model_cls, arguments):
    with pytest.raises(ValidationError):
        model_cls(**arguments)


def test_report_request_dispatches_on_report_type():
    parsed = ReportRequestAdapter.validate_python({"report_type": "follow_up", "scenario": "missing_engine"})
    assert isinstance(parsed, FollowUpReportInput)


def test_report_request_rejects_unknown_report_type():
    with pytest.raises(ValidationError):
        ReportRequestAdapter.validate_python({"report_type": "invoice"})


def test_customer_analysis_request_requires_a_found_customer():
    with pytest.raises(ValidationError):
        CustomerAnalysisReportInput(
            report_type="customer_analysis",
            customer_id="x",
            customer_name="Unknown",
            loyalty_tier="new",
            analysis=SalesAnalysisOutput(found=False, customer_id="x"),
        )


def test_tool_result_success_serializes_output():
    result = ToolResult.success("manual_search", ManualSearchOutput(query="q"))
    assert result.ok
    assert result.output == {"query": "q", "hits": []}


def test_tool_result_failure_needs_error_type_and_no_output():
    failure = ToolResult.failure("manual_search", "ValidationError", "bad input")
    assert not failure.ok and failure.error_type == "ValidationError"
    with pytest.raises(ValidationError):
        ToolResult(tool_name="manual_search", ok=True)
    with pytest.raises(ValidationError):
        ToolResult(tool_name="manual_search", ok=False, output={}, error_type="E")


@pytest.mark.parametrize("model_cls", list(VALID_INPUTS), ids=lambda cls: cls.__name__)
def test_input_schema_is_closed_for_tool_descriptions(model_cls):
    schema = model_cls.model_json_schema()
    assert schema["type"] == "object"
    assert schema["additionalProperties"] is False
    assert schema["properties"]
