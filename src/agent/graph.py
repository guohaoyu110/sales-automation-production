"""
LangGraph状态机定义
包含参数提取节点和其他状态机节点
"""

from typing import Dict, Any, List, TypedDict
from langgraph.graph import StateGraph, END
from src.agent.state import AgentState, VehicleParams, create_initial_state, RouteDecision
from src.agent.llm_service import get_llm_service
from src.agent.professional_output import professional_output
from src.agent import inquiry_rules


TIER_DISPLAY = {"new": "新客户", "regular": "老客户", "vip": "VIP客户"}
STOCK_DISPLAY = {"in_stock": "库存充足", "low_stock": "库存紧张", "out_of_stock": "库存不足"}


class ParameterExtractionNode:
    """参数提取节点 - 从自然语言提取结构化参数"""
    
    def __init__(self):
        self.llm_service = get_llm_service()
    
    def __call__(self, state: AgentState) -> AgentState:
        print(f"🔍 参数提取节点: 处理询盘 '{state['inquiry_text'][:50]}...'")
        inquiry_text = state["inquiry_text"]
        
        # 规则识别：客户编号、复购意图、额外折扣、多个零件类别（不依赖LLM，结果稳定）
        customer_id = inquiry_rules.extract_customer_id(inquiry_text)
        repurchase = inquiry_rules.is_repurchase(inquiry_text) and customer_id is not None
        requested_discount = inquiry_rules.extract_requested_discount(inquiry_text)
        rule_part_types = inquiry_rules.extract_part_types(inquiry_text)
        
        state["customer_id"] = customer_id
        state["is_repurchase"] = repurchase
        state["requested_discount"] = requested_discount
        
        try:
            extracted_data = self.llm_service.extract_vehicle_params(inquiry_text)
            
            # 零件类别以规则识别为准（可识别多个），识别不到再用LLM结果
            if rule_part_types:
                part_types = rule_part_types
                extracted_data["part_type"] = rule_part_types[0]
            elif extracted_data.get("part_type") not in (None, "", "unknown"):
                part_types = [extracted_data["part_type"]]
            else:
                part_types = []
            
            vehicle_params = VehicleParams(
                make=extracted_data["make"],
                model=extracted_data["model"],
                year=extracted_data["year"],
                engine=extracted_data["engine"],
                part_type=extracted_data["part_type"],
                quantity=extracted_data["quantity"],
                requirements=extracted_data["requirements"]
            )
            
            # 老客户复购按历史订单报价，不要求客户重新提供车辆参数
            if repurchase:
                missing_fields = []
            else:
                missing_fields = self.llm_service.check_missing_critical_fields(extracted_data)
            
            state["extracted_params"] = vehicle_params
            state["missing_fields"] = missing_fields
            state["part_types"] = part_types
            
            notes = []
            if customer_id:
                notes.append(f"客户编号{customer_id}")
            if repurchase:
                notes.append("复购")
            if len(part_types) > 1:
                notes.append(f"{len(part_types)}类零件")
            if requested_discount:
                notes.append(f"要求额外{requested_discount:.0%}折扣")
            suffix = f"（{'，'.join(notes)}）" if notes else ""
            vehicle_text = (
                f"{vehicle_params.make} {vehicle_params.model}"
                if vehicle_params.make != "unknown" else "未提供车辆信息"
            )
            state["execution_trace"].append(f"参数提取完成: {vehicle_text}{suffix}")
            
            print(f"✅ 参数提取成功: {vehicle_params.make} {vehicle_params.model} {vehicle_params.year} "
                  f"{part_types} x{vehicle_params.quantity} 缺失={missing_fields} 客户={customer_id} "
                  f"复购={repurchase} 额外折扣={requested_discount}")
            
        except Exception as e:
            print(f"❌ 参数提取失败: {str(e)}")
            state["extracted_params"] = VehicleParams(
                make="unknown", model="unknown", year=2000, part_type="unknown", quantity=1
            )
            state["missing_fields"] = [] if repurchase else ["车辆品牌", "车辆型号", "零件类型"]
            state["part_types"] = rule_part_types
            state["execution_trace"].append(f"参数提取失败，使用默认值: {str(e)[:50]}")
        
        return state


class ParameterCompletenessCheckNode:
    """参数完整性检查节点 - 检查是否有缺失的关键参数"""
    
    def __call__(self, state: AgentState) -> AgentState:
        print(f"📋 参数完整性检查节点")
        missing_fields = state["missing_fields"]
        
        if missing_fields:
            print(f"⚠️  发现缺失字段: {missing_fields}")
            state["route_decision"] = RouteDecision.ASK_FOLLOWUP
            state["execution_trace"].append(f"参数不完整，需要追问: {', '.join(missing_fields)}")
        elif state.get("is_repurchase"):
            state["route_decision"] = RouteDecision.NORMAL_QUOTE
            state["execution_trace"].append("参数完整（老客户复购，按历史订单报价）")
        else:
            print(f"✅ 所有关键参数完整")
            state["route_decision"] = RouteDecision.NORMAL_QUOTE
            state["execution_trace"].append("参数完整，进入正常报价流程")
        
        return state


class CustomerHistoryNode:
    """客户历史查询节点 - 按询盘中的客户编号查询历史订单、物流和客户等级"""
    
    def __call__(self, state: AgentState) -> AgentState:
        print(f"👤 客户历史查询节点")
        customer_id = state.get("customer_id")
        new_customer = {"found": False, "account_id": customer_id, "tier": "new", "name": "新客户"}
        
        if not customer_id:
            state["customer_history"] = new_customer
            state["execution_trace"].append("客户查询: 未提供客户编号，按新客户标准价")
            return state
        
        try:
            from src.tools.customer import customer_history_tool
            result = customer_history_tool.execute(customer_id=customer_id)
            data = result.data if result.success else {}
        except ImportError as e:
            print(f"❌ 无法导入客户工具: {str(e)}")
            data = {}
        
        if not data.get("customer_found"):
            state["customer_history"] = new_customer
            if state.get("is_repurchase"):
                # 复购必须找到历史订单，否则无法报价，转为追问客户编号
                state["route_decision"] = RouteDecision.ASK_FOLLOWUP
                state["missing_fields"] = ["客户编号"]
                state["execution_trace"].append(f"客户查询: 未找到客户编号 {customer_id}，无法按历史订单报价，需要追问")
            else:
                state["execution_trace"].append(f"客户查询: 未找到客户编号 {customer_id}，按新客户标准价")
            return state
        
        info = data.get("customer_info", {})
        tier = info.get("loyalty_tier", "new")
        latest_order = data.get("latest_order")
        state["customer_history"] = {
            "found": True,
            "account_id": customer_id,
            "name": info.get("name", customer_id),
            "tier": tier,
            "join_date": info.get("join_date"),
            "total_spent": info.get("total_spent", 0.0),
            "order_count": info.get("order_count", 0),
            "order_summary": data.get("order_summary", {}),
            "latest_order": latest_order,
        }
        
        # 复购：报价行项目直接取最近一笔订单的SKU和数量
        if state.get("is_repurchase") and latest_order:
            state["line_items"] = [
                {
                    "part_number": item["part_number"],
                    "quantity": item.get("quantity", 1),
                    "source": "历史订单",
                    "last_unit_price": item.get("unit_price"),
                }
                for item in latest_order.get("items", [])
            ]
        
        state["execution_trace"].append(
            f"客户查询: {state['customer_history']['name']}（{customer_id}，{TIER_DISPLAY.get(tier, tier)}）"
        )
        return state


class KnowledgeQueryNode:
    """知识查询节点 - 查询每个零件类别的兼容性、置信度、安装前置条件和关联配件"""
    
    def __call__(self, state: AgentState) -> AgentState:
        print(f"🔎 知识查询节点")
        
        # 复购：历史订单SKU已在该客户车辆上验证过，不需要重新做适配查询
        if state.get("is_repurchase") and state.get("line_items"):
            state["confidence_score"] = 1.0
            state["matched_parts"] = [
                {"part_number": item["part_number"], "found": True, "confidence": 1.0,
                 "suggestion": "历史订单SKU，已在该客户车辆上验证"}
                for item in state["line_items"]
            ]
            state["execution_trace"].append("知识查询: 复购沿用历史订单SKU，置信度: 1.00")
            return state
        
        try:
            from src.tools.knowledge import knowledge_tool
        except ImportError as e:
            print(f"❌ 无法导入知识工具: {str(e)}")
            state["confidence_score"] = 0.0
            state["execution_trace"].append("知识工具不可用，置信度: 0.00")
            return state
        
        params = state["extracted_params"]
        part_types = state.get("part_types") or [params.part_type]
        
        knowledge_results, matched_parts, line_items, prerequisites = [], [], [], []
        for part_type in part_types:
            vehicle = params.model_copy(update={"part_type": part_type})
            result = knowledge_tool.execute(vehicle=vehicle)
            data = result.data if result.success else {"found": False, "confidence": 0.0}
            confidence = data.get("confidence", 0.0)
            compat = data.get("compatibility_data", {}) or {}
            
            knowledge_results.append({
                "part_type": part_type,
                "found": data.get("found", False),
                "part_number": data.get("part_number", ""),
                "confidence": confidence,
                "suggestion": data.get("suggestion", ""),
                "vehicle_name": data.get("vehicle_name", ""),
                "engine_note": data.get("engine_note", ""),
                "non_standard_check": data.get("non_standard_check", {}),
                "installation_prerequisites": data.get("installation_prerequisites", []),
            })
            matched_parts.append({
                "part_number": data.get("part_number", ""),
                "found": data.get("found", False),
                "confidence": confidence,
                "suggestion": data.get("suggestion", ""),
                "part_type": part_type,
            })
            
            if data.get("found"):
                line_items.append({
                    "part_number": data["part_number"], "quantity": params.quantity,
                    "part_type": part_type, "source": "询盘需求",
                })
                for prerequisite in data.get("installation_prerequisites", []):
                    if prerequisite not in prerequisites:
                        prerequisites.append(prerequisite)
                # 安装前置条件对应的关联配件（必买/可选）
                for accessory in compat.get("recommended_accessories", []):
                    line_items.append({
                        "part_number": accessory["part_number"], "quantity": params.quantity,
                        "part_type": part_type,
                        "source": "必买关联配件" if accessory.get("required") else "可选推荐",
                        "optional": not accessory.get("required", False),
                        "reason": accessory.get("reason", ""),
                    })
        
        # 多SKU时整体置信度取最低值：任何一个零件不确定都不能自动承诺
        overall = min((r["confidence"] for r in knowledge_results), default=0.0)
        state["confidence_score"] = overall
        state["matched_parts"] = matched_parts
        state["knowledge_results"] = knowledge_results
        state["line_items"] = line_items
        state["installation_prerequisites"] = prerequisites
        
        detail = f"，{len(prerequisites)}项安装前置条件" if prerequisites else ""
        state["execution_trace"].append(f"知识查询完成，置信度: {overall:.2f}{detail}")
        print(f"✅ 知识查询: 置信度={overall:.2f} 行项目={[i['part_number'] for i in line_items]}")
        return state


class ConfidenceCheckNode:
    """置信度检查节点 - 根据置信度决定路由"""
    
    def __call__(self, state: AgentState) -> AgentState:
        print(f"📊 置信度检查节点")
        from src.utils.config_manager import get_config
        threshold = get_config().business.confidence_threshold
        confidence = state["confidence_score"]
        
        if confidence < threshold:
            print(f"⚠️  置信度过低 ({confidence:.2f} < {threshold})，需要技师复核")
            state["route_decision"] = RouteDecision.TECH_REVIEW
            state["execution_trace"].append(f"置信度过低 ({confidence:.2f} < {threshold:.2f})，转技师复核")
        else:
            print(f"✅ 置信度合格 ({confidence:.2f} ≥ {threshold})，继续正常流程")
            state["execution_trace"].append(f"置信度合格 ({confidence:.2f} ≥ {threshold:.2f})")
        
        return state


class InventoryCheckNode:
    """库存与价格检查节点 - 逐个行项目查询库存和阶梯价格，并汇总"""
    
    def __call__(self, state: AgentState) -> AgentState:
        print(f"📦 库存与价格检查节点")
        try:
            from src.tools.inventory import inventory_pricing_tool
        except ImportError as e:
            print(f"❌ 无法导入库存工具: {str(e)}")
            state["inventory_status"] = {"status": "unknown", "status_display": "库存工具不可用"}
            state["execution_trace"].append("库存检查: 工具不可用")
            return state
        
        tier = (state.get("customer_history") or {}).get("tier", "new")
        if tier not in ("new", "regular", "vip"):
            tier = "new"
        
        line_items = state.get("line_items", [])
        for item in line_items:
            result = inventory_pricing_tool.execute(
                part_number=item["part_number"], quantity=item["quantity"], loyalty_tier=tier
            )
            data = result.data if result.success else {}
            if not data.get("part_found"):
                item["priced"] = False
                item["description"] = "价格库中未找到该零件"
                continue
            price = data["price_calculation"]
            stock = data["inventory_check"]
            item.update({
                "priced": True,
                "description": data.get("part_description", ""),
                "base_price": price["base_price"],
                "unit_price": data["unit_price"],
                "original_total": price["original_price"],
                "final_total": price["final_price"],
                "bulk_discount_applied": price["bulk_discount_applied"],
                "bulk_discount_rate": price["bulk_discount_rate"],
                "loyalty_multiplier": price["loyalty_multiplier"],
                "inventory_level": stock["inventory_level"],
                "stock_status": stock["status"],
                "stock_suggestion": stock["suggestion"],
                "can_fulfill": stock["can_fulfill"],
                "lead_time_days": stock["lead_time_days"],
            })
        
        # 汇总（可选推荐配件不计入报价总额）
        billable = [i for i in line_items if i.get("priced") and not i.get("optional")]
        original = sum(i["original_total"] for i in billable)
        final = sum(i["final_total"] for i in billable)
        
        state["price_calculation"] = {
            "original_price": original,
            "final_price": final,
            "system_price": final,
            "total_discount_rate": (1 - final / original) if original > 0 else 0.0,
            "bulk_discount_applied": any(i["bulk_discount_applied"] for i in billable),
            "bulk_discount_rate": max((i["bulk_discount_rate"] for i in billable), default=0.0),
            "loyalty_tier": tier,
            "loyalty_multiplier": billable[0]["loyalty_multiplier"] if billable else 1.0,
        }
        
        if not billable:
            status = "unknown"
        elif any(i["stock_status"] == "out_of_stock" for i in billable):
            status = "out_of_stock"
        elif any(i["stock_status"] == "low_stock" for i in billable):
            status = "low_stock"
        else:
            status = "in_stock"
        state["inventory_status"] = {
            "status": status,
            "status_display": STOCK_DISPLAY.get(status, "未知"),
            "can_fulfill": bool(billable) and all(i["can_fulfill"] for i in billable),
            "lead_time_days": max((i["lead_time_days"] for i in billable), default=0),
        }
        
        state["execution_trace"].append(
            f"库存检查: {state['inventory_status']['status_display']}，系统建议价 ${final:,.2f}"
        )
        return state


class DiscountCheckNode:
    """折扣红线检查节点 - 系统折扣加上客户额外要求的折扣，超过毛利红线转销售经理审批"""
    
    def __call__(self, state: AgentState) -> AgentState:
        print(f"💰 折扣红线检查节点")
        from src.utils.config_manager import get_config
        redline = get_config().business.margin_redline
        
        price = dict(state.get("price_calculation", {}))
        original = price.get("original_price", 0.0)
        system_price = price.get("final_price", 0.0)
        requested = state.get("requested_discount", 0.0) or 0.0
        price["margin_redline"] = redline
        
        effective_rate = price.get("total_discount_rate", 0.0)
        if requested > 0 and original > 0:
            expected_price = system_price * (1 - requested)
            effective_rate = 1 - expected_price / original
            price.update({
                "requested_discount": requested,
                "customer_expected_price": expected_price,
                "requested_total_discount_rate": effective_rate,
                "price_gap": system_price - expected_price,
            })
        
        if effective_rate > redline:
            state["route_decision"] = RouteDecision.HUMAN_APPROVAL
            state["execution_trace"].append(
                f"折扣超限 ({effective_rate:.1%} > {redline:.0%})，触发毛利红线，转销售经理审批"
            )
        else:
            if requested > 0 and original > 0:
                # 额外折扣在权限内，直接按客户期望价报价
                price["final_price"] = price["customer_expected_price"]
                price["total_discount_rate"] = effective_rate
            state["execution_trace"].append(f"折扣合格 ({effective_rate:.1%} ≤ {redline:.0%})")
        
        state["price_calculation"] = price
        return state


class FinalOutputNode:
    """最终输出节点 - 按路由生成报价单/追问话术/技师工单/审批工单"""
    
    def __call__(self, state: AgentState) -> AgentState:
        print(f"📝 最终输出节点")
        route_decision = state["route_decision"]
        
        if route_decision == RouteDecision.NORMAL_QUOTE:
            output = professional_output.generate_quote(state)
        elif route_decision == RouteDecision.ASK_FOLLOWUP:
            output = professional_output.generate_follow_up(state["missing_fields"], state["extracted_params"])
        elif route_decision == RouteDecision.TECH_REVIEW:
            output = professional_output.generate_tech_review(state)
        elif route_decision == RouteDecision.HUMAN_APPROVAL:
            output = professional_output.generate_human_approval(state)
        else:
            output = "处理完成，但路由决策未知。"
        
        state["final_output"] = output
        state["execution_trace"].append(f"生成最终输出，路由: {route_decision}")
        return state


def create_agent_graph() -> StateGraph:
    """创建完整的Agent状态图"""
    print("🔄 创建Agent状态图...")
    workflow = StateGraph(AgentState)
    
    workflow.add_node("parameter_extraction", ParameterExtractionNode())
    workflow.add_node("completeness_check", ParameterCompletenessCheckNode())
    workflow.add_node("customer_query", CustomerHistoryNode())
    workflow.add_node("knowledge_query", KnowledgeQueryNode())
    workflow.add_node("confidence_check", ConfidenceCheckNode())
    workflow.add_node("inventory_check", InventoryCheckNode())
    workflow.add_node("discount_check", DiscountCheckNode())
    workflow.add_node("generate_final_output", FinalOutputNode())
    
    workflow.set_entry_point("parameter_extraction")
    workflow.add_edge("parameter_extraction", "completeness_check")
    
    # 参数缺失 → 追问；参数完整 → 查客户历史
    workflow.add_conditional_edges(
        "completeness_check",
        lambda state: state["route_decision"],
        {
            RouteDecision.ASK_FOLLOWUP: "generate_final_output",
            RouteDecision.NORMAL_QUOTE: "customer_query"
        }
    )
    
    # 复购但找不到客户 → 追问客户编号；其他 → 知识查询
    workflow.add_conditional_edges(
        "customer_query",
        lambda state: state["route_decision"],
        {
            RouteDecision.ASK_FOLLOWUP: "generate_final_output",
            RouteDecision.NORMAL_QUOTE: "knowledge_query"
        }
    )
    
    workflow.add_edge("knowledge_query", "confidence_check")
    
    # 置信度过低 → 技师复核；合格 → 库存与价格
    workflow.add_conditional_edges(
        "confidence_check",
        lambda state: state["route_decision"],
        {
            RouteDecision.TECH_REVIEW: "generate_final_output",
            RouteDecision.NORMAL_QUOTE: "inventory_check"
        }
    )
    
    workflow.add_edge("inventory_check", "discount_check")
    
    # 折扣超限 → 销售经理审批；合格 → 报价单
    workflow.add_conditional_edges(
        "discount_check",
        lambda state: state["route_decision"],
        {
            RouteDecision.HUMAN_APPROVAL: "generate_final_output",
            RouteDecision.NORMAL_QUOTE: "generate_final_output"
        }
    )
    
    workflow.add_edge("generate_final_output", END)
    graph = workflow.compile()
    print("✅ Agent状态图创建完成")
    return graph


def process_inquiry(inquiry_text: str) -> AgentState:
    """
    处理客户询盘
    
    Args:
        inquiry_text: 客户询盘文本
        
    Returns:
        完整的Agent执行状态
    """
    print(f"\n🚀 开始处理询盘: '{inquiry_text[:50]}...'")
    
    # 创建初始状态
    initial_state = create_initial_state(inquiry_text)
    
    # 获取状态图
    graph = create_agent_graph()
    
    try:
        # 执行状态图
        final_state = graph.invoke(initial_state)
        
        print(f"\n🎉 询盘处理完成")
        print(f"路由决策: {final_state['route_decision']}")
        print(f"执行步骤: {len(final_state['execution_trace'])}个")
        
        return final_state
        
    except Exception as e:
        print(f"❌ 状态图执行失败: {str(e)}")
        
        # 返回错误状态
        error_state = initial_state.copy()
        error_state["final_output"] = f"系统处理出错: {str(e)[:100]}"
        error_state["execution_trace"].append(f"执行失败: {str(e)[:50]}")
        
        return error_state


if __name__ == "__main__":
    # 测试状态图
    print("=== Agent状态图测试 ===")
    
    # 测试用例
    test_cases = [
        "丰田FJ40的车身面板，1978年的，要2套",
        "福特Mustang的排气系统",
        "Jeep Wrangler的悬挂套件",
        "测试用例，信息不全"
    ]
    
    for i, inquiry in enumerate(test_cases, 1):
        print(f"\n{'='*60}")
        print(f"测试用例 {i}: {inquiry}")
        print(f"{'='*60}")
        
        result = process_inquiry(inquiry)
        
        print(f"\n📋 结果摘要:")
        print(f"路由决策: {result['route_decision']}")
        print(f"最终输出长度: {len(result['final_output'])}字符")
        print(f"执行轨迹: {', '.join(result['execution_trace'][-3:])}")
        
        # 显示部分输出
        if result['final_output']:
            lines = result['final_output'].split('\n')[:8]
            print(f"\n📄 输出预览:")
            for line in lines:
                print(f"  {line}")
    
    print(f"\n{'='*60}")
    print("测试完成")
