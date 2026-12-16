"""
SPIKE（任务 0.3）：工具描述生成方式（设计决策 D5，方案 B）。

目标：
1. 用 Pydantic v2 的 model_json_schema() 加一个小的辅助函数生成 OpenAI tools 格式，
   确认包含全部字段、可选字段、字段描述，并且不产生任何警告。
2. 对照 langchain-core 的 convert_to_openai_tool，记录它在当前依赖下的警告与字段损失，
   作为修改 D5 的依据。

这是验证脚本，不是生产代码，pytest 不会收集它（testpaths = tests）。
运行：
    venv/bin/python -W error spikes/schema_helper_spike.py
"""

import json
import warnings
from typing import Optional, Type

from langchain_core.utils.function_calling import convert_to_openai_tool
from pydantic import BaseModel, Field


def openai_tool_from_model(model: Type[BaseModel], name: str, description: str) -> dict:
    """把 Pydantic v2 模型转换为 OpenAI tools 格式。只使用 model_json_schema()，不调用 .schema()。"""
    parameters = model.model_json_schema()
    parameters.pop("title", None)
    return {
        "type": "function",
        "function": {"name": name, "description": description, "parameters": parameters},
    }


class FitmentLookupInput(BaseModel):
    make: str = Field(description="汽车品牌，例如 toyota")
    model: str = Field(description="车型，例如 fj40")
    year: int = Field(description="生产年份")
    engine_code: Optional[str] = Field(default=None, description="发动机代码，可选")
    part_type: Optional[str] = Field(default=None, description="零件类别，可选")


DESCRIPTION = "查询车型、年份与发动机对应的零件适配及置信度"

results = {}


def check(name: str, cond: bool, detail: str):
    results[name] = bool(cond)
    print(f"[{'PASS' if cond else 'FAIL'}] {name}: {detail}")


def main():
    # 1. 辅助函数：无警告、字段完整、描述保留、可选字段正确
    with warnings.catch_warnings(record=True) as w:
        warnings.simplefilter("always")
        tool = openai_tool_from_model(FitmentLookupInput, "fitment_lookup", DESCRIPTION)
        json.dumps(tool, ensure_ascii=False)
    check("H1 helper-no-warnings", len(w) == 0, f"warnings={[x.category.__name__ for x in w]}")

    params = tool["function"]["parameters"]
    props = params["properties"]
    check("H2 helper-all-fields", set(props) == {"make", "model", "year", "engine_code", "part_type"},
          f"fields={sorted(props)}")
    check("H3 helper-required-only-mandatory", params.get("required") == ["make", "model", "year"],
          f"required={params.get('required')}")
    descs_ok = all(isinstance(props[f].get("description"), str) and props[f]["description"] for f in props)
    check("H4 helper-field-descriptions", descs_ok,
          f"descriptions={ {f: props[f].get('description') for f in props} }")
    opt = props["engine_code"]
    check("H5 helper-optional-nullable", "anyOf" in opt and {"type": "null"} in opt["anyOf"] and opt.get("default") is None,
          f"engine_code={opt}")
    check("H6 helper-function-name", tool["function"]["name"] == "fitment_lookup" and tool["type"] == "function",
          f"name={tool['function']['name']}")

    # 2. 对照：convert_to_openai_tool 在当前依赖下的行为（仅记录，不作为通过条件）
    with warnings.catch_warnings(record=True) as w2:
        warnings.simplefilter("always")
        conv = convert_to_openai_tool(FitmentLookupInput)
    cats = sorted({x.category.__name__ for x in w2})
    conv_params = conv["function"]["parameters"]
    conv_props = conv_params.get("properties", {})
    conv_desc = {f: conv_props.get(f, {}).get("description") for f in props}
    print("[INFO] convert_to_openai_tool warnings:", cats or "none", f"count={len(w2)}")
    print("[INFO] convert_to_openai_tool fields:", sorted(conv_props))
    print("[INFO] convert_to_openai_tool descriptions:", conv_desc)
    print("[INFO] convert_to_openai_tool required:", conv_params.get("required"))
    print("[INFO] convert_to_openai_tool top-level keys:", sorted(conv["function"]))
    print("[INFO] convert_to_openai_tool engine_code schema:", conv_props.get("engine_code"))

    ok = all(results.values())
    print("\nRESULT:", "ALL PASS" if ok else "FAILURES PRESENT")
    raise SystemExit(0 if ok else 1)


if __name__ == "__main__":
    main()
