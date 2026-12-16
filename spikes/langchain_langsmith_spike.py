"""
SPIKE（任务 0.3）：验证 langchain-core 的 convert_to_openai_tool 与 langsmith.traceable 能与当前依赖共存。

这是验证脚本，不是生产代码，pytest 不会收集它。
脚本不会访问网络：追踪相关的检查在 LANGSMITH_TRACING 未设置时运行。

运行：
    venv/bin/python spikes/langchain_langsmith_spike.py
"""

import json
import os
import warnings

import langchain_core
import langsmith
from pydantic import BaseModel as PydanticV2BaseModel, Field as PydanticV2Field

from langchain_core.pydantic_v1 import BaseModel as PydanticV1BaseModel, Field as PydanticV1Field
from langchain_core.utils.function_calling import convert_to_openai_tool
from langsmith import traceable

results = {}


def check(name, cond, detail):
    results[name] = bool(cond)
    print(f"[{'PASS' if cond else 'FAIL'}] {name}: {detail}")


print("langchain-core", langchain_core.__version__, "| langsmith", langsmith.__version__)
print("LANGSMITH_TRACING =", os.getenv("LANGSMITH_TRACING"), "| LANGSMITH_API_KEY set =", bool(os.getenv("LANGSMITH_API_KEY")))


# ---- A. convert_to_openai_tool 与 Pydantic v2 模型（项目 pin pydantic==2.5.0）----
class FitmentInputV2(PydanticV2BaseModel):
    """查询车型与零件的适配关系。"""
    make: str = PydanticV2Field(description="车辆品牌，小写")
    model: str = PydanticV2Field(description="车型，小写下划线")
    year: int = PydanticV2Field(description="年份")


with warnings.catch_warnings(record=True) as caught_a:
    warnings.simplefilter("always")
    try:
        tool_v2 = convert_to_openai_tool(FitmentInputV2)
        v2_out = json.dumps(tool_v2, ensure_ascii=False)
        v2_props = sorted(tool_v2.get("function", {}).get("parameters", {}).get("properties", {}).keys())
        v2_ok = tool_v2.get("type") == "function" and v2_props == ["make", "model", "year"]
        check("A1 convert_to_openai_tool(pydantic v2 model)", v2_ok,
              f"props={v2_props}, name={tool_v2.get('function', {}).get('name')}, out={v2_out[:160]}...")
    except Exception as e:  # noqa: BLE001
        check("A1 convert_to_openai_tool(pydantic v2 model)", False, f"{type(e).__name__}: {e}")
    print("   warnings:", [str(w.message)[:120] for w in caught_a] or "none")


# ---- B. convert_to_openai_tool 与 langchain_core.pydantic_v1 模型 ----
class FitmentInputV1(PydanticV1BaseModel):
    """查询车型与零件的适配关系。"""
    make: str = PydanticV1Field(description="车辆品牌，小写")
    model: str = PydanticV1Field(description="车型，小写下划线")
    year: int = PydanticV1Field(description="年份")


with warnings.catch_warnings(record=True) as caught_b:
    warnings.simplefilter("always")
    try:
        tool_v1 = convert_to_openai_tool(FitmentInputV1)
        v1_props = sorted(tool_v1["function"]["parameters"]["properties"].keys())
        check("B1 convert_to_openai_tool(pydantic v1 shim model)", v1_props == ["make", "model", "year"],
              f"props={v1_props}, name={tool_v1['function']['name']}")
    except Exception as e:  # noqa: BLE001
        check("B1 convert_to_openai_tool(pydantic v1 shim model)", False, f"{type(e).__name__}: {e}")
    print("   warnings:", [str(w.message)[:120] for w in caught_b] or "none")


# ---- C. 直接使用 pydantic v2 的 JSON Schema（备选方案的对照）----
schema_v2 = FitmentInputV2.model_json_schema()
check("C1 pydantic v2 model_json_schema available as fallback", "properties" in schema_v2,
      f"props={sorted(schema_v2['properties'].keys())}")


# ---- D. langsmith.traceable：未启用追踪时不改变函数行为，也不访问网络 ----
@traceable(name="spike_model_call", run_type="llm")
def traced_add(a: int, b: int) -> int:
    return a + b


with warnings.catch_warnings(record=True) as caught_d:
    warnings.simplefilter("always")
    try:
        value = traced_add(2, 3)
        check("D1 traceable without LANGSMITH_TRACING returns result", value == 5, f"result={value}")
    except Exception as e:  # noqa: BLE001
        check("D1 traceable without LANGSMITH_TRACING returns result", False, f"{type(e).__name__}: {e}")
    print("   warnings:", [str(w.message)[:120] for w in caught_d] or "none")


# ---- E. 两者同时使用：traceable 包裹的函数内部调用 convert_to_openai_tool ----
@traceable(name="spike_build_tools", run_type="chain")
def build_tools_traced():
    return [convert_to_openai_tool(FitmentInputV1)]


with warnings.catch_warnings(record=True) as caught_e:
    warnings.simplefilter("always")
    try:
        tools = build_tools_traced()
        check("E1 traceable wrapping convert_to_openai_tool", tools[0]["function"]["name"] == "FitmentInputV1",
              f"name={tools[0]['function']['name']}")
    except Exception as e:  # noqa: BLE001
        check("E1 traceable wrapping convert_to_openai_tool", False, f"{type(e).__name__}: {e}")
    print("   warnings:", [str(w.message)[:120] for w in caught_e] or "none")


ok = all(results.values())
print("\nRESULT:", "ALL PASS" if ok else "FAILURES PRESENT", "|", {k: v for k, v in results.items()})
raise SystemExit(0 if ok else 1)
