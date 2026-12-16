"""Output schemas and validators for the agent's final result (Requirements 2.5, 6.5).

A validator takes the model's final text and the tool results of the run. It returns a
dict or raises OutputValidationError. The subgraph treats that error as one model failure.

Two rules keep the agent from creating business results:
- The technician prefill has no field for route, price, discount or inventory. Extra
  fields are rejected, so the model cannot add them.
- A part code in the prefill must appear verbatim in a successful tool result of the same run.
  The prefill's codes are main_part, the accessories, and any code-shaped token in the free text
  (findings, manual_refs, notes). "Verbatim" means a case-sensitive match that is not part of a
  longer code. The match ignores the keys of the output and the echoed manual_search query, because
  the model wrote that query itself. Invented codes are rejected.
- Manual references must name a document the search returned.

An accepted prefill also carries code_sources: each checked code mapped to the names of the
successful tools whose output contains it. Only names are kept, never the tool output.
"""

import json
import re
from typing import Any, Callable

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from src.tools.schemas import ToolResult

ANALYSIS_REPORT_TOOL = "report_generation"


class OutputValidationError(Exception):
    error_type = "OutputValidationError"


class TechnicianPrefill(BaseModel):
    """Suggestions that pre-fill the technician form. The technician confirms them."""

    model_config = ConfigDict(extra="forbid")

    main_part: str | None = Field(default=None, max_length=64)
    accessories: list[str] = Field(default_factory=list, max_length=5)
    findings: list[str] = Field(default_factory=list, max_length=8)
    manual_refs: list[str] = Field(default_factory=list, max_length=5)
    notes: str = Field(default="", max_length=500)


_FENCE = re.compile(r"^```(?:json)?\s*|\s*```$", re.IGNORECASE)

# A code-shaped token: letters and digits joined by hyphens, such as BP-FJ40-78, RAD-LS3-FJ60 or 1UZ-FE.
# Only tokens that contain both a letter and a digit count as codes. Dates (2024-01-25), ranges (2-3)
# and words (Off-Road) do not.
_CODE_TOKEN = re.compile(r"[A-Za-z0-9]+(?:-[A-Za-z0-9]+)+")


def parse_json_object(text: str | None) -> dict[str, Any]:
    if not text or not text.strip():
        raise OutputValidationError("model returned no text")
    try:
        payload = json.loads(_FENCE.sub("", text.strip()))
    except json.JSONDecodeError:
        raise OutputValidationError("model output is not valid JSON") from None
    if not isinstance(payload, dict):
        raise OutputValidationError("model output is not a JSON object")
    return payload


def successful_outputs(tool_results: list[ToolResult], tool_name: str | None = None) -> list[dict[str, Any]]:
    return [
        result.output
        for result in tool_results
        if result.ok and result.output is not None and (tool_name is None or result.tool_name == tool_name)
    ]


def _collect_strings(node: Any, out: list[str]) -> None:
    if isinstance(node, dict):
        for value in node.values():
            _collect_strings(value, out)
    elif isinstance(node, list):
        for item in node:
            _collect_strings(item, out)
    elif isinstance(node, str):
        out.append(node)


def _result_texts(result: ToolResult) -> list[str]:
    """The evidence strings of one successful tool result. A failed result has none."""
    if not result.ok or result.output is None:
        return []
    output = result.output
    if result.tool_name == "manual_search":
        output = {key: value for key, value in output.items() if key != "query"}
    texts: list[str] = []
    _collect_strings(output, texts)
    return texts


def evidence_texts(tool_results: list[ToolResult]) -> list[str]:
    """Every string value in every successful tool output of the run, keys excluded.

    The manual_search "query" is left out. The search echoes the model's own query, so a
    code the model typed there would otherwise count as evidence.
    """
    return [text for result in tool_results for text in _result_texts(result)]


def code_sources_map(codes: list[str], tool_results: list[ToolResult]) -> dict[str, list[str]]:
    """For each code, the names of the successful tools whose output contains it verbatim.

    Names are in call order and each name appears once. Only the names are kept, not the output.
    A failed tool never counts. Every code that passed the validator has at least one name here.
    """
    sources: dict[str, list[str]] = {code: [] for code in codes}
    for result in tool_results:
        texts = _result_texts(result)
        if not texts:
            continue
        for code in codes:
            if is_verbatim_in(code, texts) and result.tool_name not in sources[code]:
                sources[code].append(result.tool_name)
    return sources


def is_verbatim_in(code: str, texts: list[str]) -> bool:
    """True when `code` occurs in one of `texts` as a whole code.

    It must not be part of a longer code. A letter or digit next to it, or a hyphen followed
    or preceded by a letter or digit, means the match sits inside a longer code (BP-FJ40 inside
    BP-FJ40-78 does not count).
    """
    pattern = re.compile(
        rf"(?<![A-Za-z0-9])(?<![A-Za-z0-9]-){re.escape(code)}(?![A-Za-z0-9])(?!-[A-Za-z0-9])"
    )
    return any(pattern.search(text) for text in texts)


def code_sources(prefill: dict[str, Any]) -> list[tuple[str, str]]:
    """(field, code) for every part code the technician prefill names, in field order.

    main_part and each accessory are whole codes. In findings, manual_refs and notes, each
    code-shaped token counts as a code, so an invented code in free text is checked too.
    """
    pairs: list[tuple[str, str]] = []
    if prefill.get("main_part"):
        pairs.append(("main_part", prefill["main_part"]))
    pairs.extend(("accessories", code) for code in prefill.get("accessories") or [])
    for field in ("findings", "manual_refs"):
        for text in prefill.get(field) or []:
            pairs.extend((field, token) for token in _code_tokens(text))
    pairs.extend(("notes", token) for token in _code_tokens(prefill.get("notes") or ""))
    return pairs


def _code_tokens(text: str) -> list[str]:
    return [
        token for token in _CODE_TOKEN.findall(text)
        if re.search(r"[A-Za-z]", token) and re.search(r"[0-9]", token)
    ]


def collect_manual_documents(tool_results: list[ToolResult]) -> set[str]:
    return {
        hit["document"]
        for output in successful_outputs(tool_results, "manual_search")
        for hit in output.get("hits", [])
        if isinstance(hit, dict) and isinstance(hit.get("document"), str)
    }


def _format_location(loc: tuple[Any, ...]) -> str:
    """('findings', 3) -> 'findings[3]'; ('main_part',) -> 'main_part'."""
    text = ""
    for part in loc:
        if isinstance(part, int):
            text += f"[{part}]"
        else:
            text = f"{text}.{part}" if text else str(part)
    return text or "output"


def _type_name(value: Any) -> str:
    return "null" if value is None else type(value).__name__


def _describe_schema_error(error: dict[str, Any]) -> str:
    """One line per error: the field path and the reason. Values are not echoed, only their types and sizes."""
    value = error.get("input")
    kind = error["type"]
    if kind == "string_type":
        reason = f"expected str, got {_type_name(value)}"
    elif kind == "list_type":
        reason = f"expected list, got {_type_name(value)}"
    elif kind == "too_long":
        reason = f"list has {len(value)} items, max {(error.get('ctx') or {}).get('max_length')}"
    elif kind == "string_too_long":
        reason = f"string has {len(value)} characters, max {(error.get('ctx') or {}).get('max_length')}"
    elif kind == "extra_forbidden":
        reason = "field is not allowed"
    else:
        reason = error["msg"]
    return f"{_format_location(error['loc'])}: {reason}"


def validate_technician_prefill(text: str | None, tool_results: list[ToolResult]) -> dict[str, Any]:
    payload = parse_json_object(text)
    try:
        prefill = TechnicianPrefill.model_validate(payload)
    except ValidationError as exc:
        problems = list(dict.fromkeys(_describe_schema_error(error) for error in exc.errors()))
        raise OutputValidationError(f"prefill does not match the schema: {'; '.join(problems)}") from None

    texts = evidence_texts(tool_results)
    codes = list(dict.fromkeys(code for _, code in code_sources(prefill.model_dump())))
    ungrounded = [code for code in codes if not is_verbatim_in(code, texts)]
    if ungrounded:
        raise OutputValidationError(f"part codes not found verbatim in any tool result: {', '.join(ungrounded)}")

    documents = collect_manual_documents(tool_results)
    for ref in prefill.manual_refs:
        if not any(document in ref for document in documents):
            raise OutputValidationError("manual reference does not name a document returned by manual_search")

    return {
        "kind": "technician_prefill",
        **prefill.model_dump(),
        "code_sources": code_sources_map(codes, tool_results),
    }


def validate_analysis_completion(text: str | None, tool_results: list[ToolResult]) -> dict[str, Any]:
    """The report comes from report_generation. The model's closing text is not used."""
    reports = successful_outputs(tool_results, ANALYSIS_REPORT_TOOL)
    if not reports:
        raise OutputValidationError("the run finished without a report_generation result")
    report = reports[-1]
    return {"kind": "customer_report", **report}


OutputValidator = Callable[[str | None, list[ToolResult]], dict[str, Any]]

VALIDATORS: dict[str, OutputValidator] = {
    "nonstandard_review": validate_technician_prefill,
    "analysis_report": validate_analysis_completion,
}
