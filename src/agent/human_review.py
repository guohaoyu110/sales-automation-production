"""
人工介入后的闭环处理（Human-in-the-loop）

Agent 在两种情况下会停下来交给人：
- 折扣超过毛利红线 → 销售经理审批
- 知识库置信度过低 → 资深技师复核

本模块接收人的决定，继续执行后续节点，生成最终输出：
- 经理审批：按经理选定的成交价生成正式报价单
- 技师复核：可安装 → 按技师确认的零件走库存/价格/折扣节点，生成报价单；
            需定制 / 不可安装 → 生成给客户的复核结果通知

所有函数都返回新的 state（不修改传入的 state），并在 execution_trace 里记录人工节点，
节点流转图会把人工节点画在实际发生的位置。
"""

import copy
import json
import os
import re
from datetime import datetime
from typing import Any, Dict, List, Optional, Tuple

from src.agent.state import AgentState, RouteDecision
from src.agent.graph import InventoryCheckNode, DiscountCheckNode, FinalOutputNode
from src.agent.professional_output import professional_output

# execution_trace 中人工节点的前缀，visualization 据此识别人工节点
MANAGER_TRACE_PREFIX = "【经理审批】"
TECH_TRACE_PREFIX = "【技师复核】"

MANAGER_DECISIONS = {
    "approve": "批准客户期望价",
    "counter": "按红线价还价",
    "keep": "维持系统建议价（不批准额外折扣）",
}

TECH_CONCLUSIONS = {
    "direct": "可直接安装",
    "with_parts": "需加装配件",
    "custom": "需定制方案",
    "not_fit": "不可安装",
}
QUOTABLE_CONCLUSIONS = ("direct", "with_parts")

_INVENTORY_PATH = os.path.join(
    os.path.dirname(os.path.dirname(os.path.dirname(__file__))), "mock_data", "inventory_pricing.json"
)


def _doc_number(text: str, prefix: str) -> str:
    """从已生成的工单里取出编号，例如 APP-202612131025、TR-20261213-1025"""
    match = re.search(rf"{prefix}-[\d-]+\d", text or "")
    return match.group(0) if match else ""


# ---------------------------------------------------------------- 销售经理审批
def manager_price_options(state: AgentState) -> Dict[str, float]:
    """三个审批选项对应的成交价"""
    price = state.get("price_calculation") or {}
    original = price.get("original_price", 0.0)
    system_price = price.get("system_price", price.get("final_price", 0.0))
    redline = price.get("margin_redline", 0.15)
    expected = price.get("customer_expected_price", system_price)
    return {
        "approve": expected,
        # 红线价不能高于系统建议价（系统折扣已经接近红线时直接用系统价）
        "counter": min(system_price, original * (1 - redline)),
        "keep": system_price,
    }


def apply_manager_decision(state: AgentState, decision: str, approver: str, comment: str = "") -> AgentState:
    if decision not in MANAGER_DECISIONS:
        raise ValueError(f"未知的审批选项: {decision}")
    new_state = copy.deepcopy(state)
    price = dict(new_state.get("price_calculation") or {})
    original = price.get("original_price", 0.0)
    system_price = price.get("system_price", price.get("final_price", 0.0))
    final = manager_price_options(new_state)[decision]

    price["final_price"] = final
    price["total_discount_rate"] = (1 - final / original) if original else 0.0
    price["approved_extra_discount"] = (1 - final / system_price) if system_price else 0.0
    new_state["price_calculation"] = price

    approver = approver.strip() or "销售经理"
    new_state["review_record"] = {
        "type": "manager",
        "decision": decision,
        "decision_text": MANAGER_DECISIONS[decision],
        "reviewer": approver,
        "comment": comment.strip(),
        "time": datetime.now().strftime("%Y-%m-%d %H:%M"),
        "doc_number": _doc_number(state.get("final_output", ""), "APP"),
        "final_price": final,
        "requested_discount": price.get("requested_discount", 0.0),
    }
    new_state["execution_trace"].append(
        f"{MANAGER_TRACE_PREFIX}{approver}：{MANAGER_DECISIONS[decision]}，成交价 ${final:,.2f}"
    )
    new_state["route_decision"] = RouteDecision.NORMAL_QUOTE
    new_state["final_output"] = professional_output.generate_quote(new_state)
    new_state["execution_trace"].append("生成最终输出，路由: normal_quote（审批后正式报价）")
    return new_state


# ---------------------------------------------------------------- 技师复核
def candidate_parts() -> List[Dict[str, Any]]:
    """技师可选的零件（价格库中的全部零件）"""
    with open(_INVENTORY_PATH, encoding="utf-8") as f:
        parts = json.load(f).get("parts", {})
    return [
        {"part_number": pn, "description": data.get("description", ""), "base_price": data.get("base_price", 0.0)}
        for pn, data in parts.items()
    ]


def suggest_tech_defaults(state: AgentState) -> Tuple[Optional[str], List[str], str]:
    """为技师表单预填建议值（主零件、配件、说明），技师可以修改"""
    params = state["extracted_params"]
    part_types = state.get("part_types") or [params.part_type]
    engine = (params.engine or "").upper()
    if "radiator" in part_types and "LS" in engine:
        return (
            "RAD-LS3-FJ60",
            ["HOSE-LS3-ADPT", "FAN-16-ELEC"],
            "原厂散热器的进出水口位置与LS3不匹配，不能直接安装。建议使用LS换装专用全铝散热器，"
            "配套转接水管；V8散热量大于原厂2F，需加装16寸电子风扇。",
        )
    return None, [], ""


def apply_tech_review(
    state: AgentState,
    conclusion: str,
    technician: str,
    main_part: Optional[str] = None,
    accessories: Optional[List[str]] = None,
    notes: str = "",
) -> AgentState:
    if conclusion not in TECH_CONCLUSIONS:
        raise ValueError(f"未知的复核结论: {conclusion}")
    if conclusion in QUOTABLE_CONCLUSIONS and not main_part:
        raise ValueError("结论为可安装时必须选择主零件")

    new_state = copy.deepcopy(state)
    params = new_state["extracted_params"]
    technician = technician.strip() or "技师"
    accessories = [a for a in (accessories or []) if a and a != main_part] if conclusion == "with_parts" else []
    part_type = (new_state.get("part_types") or [params.part_type])[0]

    new_state["review_record"] = {
        "type": "technician",
        "conclusion": conclusion,
        "conclusion_text": TECH_CONCLUSIONS[conclusion],
        "reviewer": technician,
        "notes": notes.strip(),
        "main_part": main_part if conclusion in QUOTABLE_CONCLUSIONS else None,
        "accessories": accessories,
        "time": datetime.now().strftime("%Y-%m-%d %H:%M"),
        "doc_number": _doc_number(state.get("final_output", ""), "TR"),
    }

    if conclusion in QUOTABLE_CONCLUSIONS:
        detail = f"确认 {main_part}" + (f"，需加装 {len(accessories)} 个配件" if accessories else "")
        new_state["execution_trace"].append(
            f"{TECH_TRACE_PREFIX}{technician}：{TECH_CONCLUSIONS[conclusion]}，{detail}"
        )
        # 技师确认后，按技师选定的零件继续走库存、价格、折扣节点
        new_state["line_items"] = [
            {"part_number": main_part, "quantity": params.quantity, "part_type": part_type, "source": "技师确认"}
        ] + [
            {"part_number": pn, "quantity": params.quantity, "part_type": part_type,
             "source": "必买关联配件", "reason": "技师复核指定配件"}
            for pn in accessories
        ]
        new_state["matched_parts"] = [
            {"part_number": item["part_number"], "found": True, "confidence": 1.0,
             "suggestion": "技师人工确认", "part_type": part_type}
            for item in new_state["line_items"]
        ]
        new_state["confidence_score"] = 1.0  # 人工确认后的适配结论
        new_state["installation_prerequisites"] = []
        new_state["route_decision"] = RouteDecision.NORMAL_QUOTE
        new_state = InventoryCheckNode()(new_state)
        new_state = DiscountCheckNode()(new_state)
        new_state = FinalOutputNode()(new_state)
    else:
        new_state["execution_trace"].append(f"{TECH_TRACE_PREFIX}{technician}：{TECH_CONCLUSIONS[conclusion]}")
        new_state["route_decision"] = RouteDecision.TECH_REVIEW
        new_state["final_output"] = professional_output.generate_review_notice(new_state)
        new_state["execution_trace"].append("生成最终输出，路由: tech_review（复核结果通知）")
    return new_state
