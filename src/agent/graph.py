"""
LangGraph状态机定义
包含参数提取节点和其他状态机节点

工具调用来源（任务 7.4）：
- inventory_check 通过共享的工具后端调用 inventory_pricing（shared_tool_backend()）。TOOL_BACKEND 选择
  local 或 mcp，DATA_SOURCE 选择数据源（默认 mock，即本地 mock_data JSON）。节点不另设代码路径。
  后端返回失败（ok 为 false）时，该行项目标记为"价格库中未找到该零件"，运行不失败。
- customer_query 与 knowledge_query 仍直接导入第一阶段的 src/tools 模块，不经过工具后端。这是已知缺口，
  未在任务 7.4 中修改，见 tests/test_backend_equivalence.py 的模块说明。
"""

from typing import Dict, Any, List, TypedDict
from langgraph.graph import StateGraph, END
from src.agent.state import AgentState, VehicleParams, create_initial_state, RouteDecision
from src.agent.llm_service import get_llm_service
from src.agent.professional_output import professional_output
from src.agent import inquiry_rules
from src.routing.features import extract_engine_text, extract_features
from src.routing.router import TASK_LABELS, TaskType, classify
from src.runtime.assistants import (
    AgentRuntime,
    agent_output_from_run,
    agent_trace_lines,
    default_agent_runtime,
    run_customer_analysis,
    run_failure_text,
    run_technician_assist,
)
from src.runtime.policy import AgentPolicy
from src.runtime.subgraph import STATUS_COMPLETED
from src.runtime.tool_backend import ToolBackend, check_tool_backend_config, shared_tool_backend
from src.tools.schemas import ToolResult
from src.tracing.redact import scrub_error
from src.tracing.tracer import Tracer


TIER_DISPLAY = {"new": "新客户", "regular": "老客户", "vip": "VIP客户"}
STOCK_DISPLAY = {"in_stock": "库存充足", "low_stock": "库存紧张", "out_of_stock": "库存不足"}

# 路由决策对应的运行状态（只有人工环节会进入 waiting_review）
STATUS_BY_ROUTE = {
    RouteDecision.NORMAL_QUOTE: "completed",
    RouteDecision.ASK_FOLLOWUP: "completed",
    RouteDecision.TECH_REVIEW: "waiting_review",
    RouteDecision.HUMAN_APPROVAL: "waiting_review",
}

# 路由判定后的节点分支（键为 TaskType.value，见 create_agent_graph）
ANALYSIS_AGENT_ENTRY_NODE = "analysis_agent_entry"
FOLLOWUP_NODE = "followup"
TAKEOVER_NODE = "takeover"
TECH_ASSIST_NODE = "technician_assist"
DONE = "done"


def _last_trace_line(state: AgentState) -> str:
    """Reason for leaving a workflow node: the execution_trace line it wrote last."""
    lines = state.get("execution_trace") or []
    return lines[-1] if lines else ""


def _traced(name: str, node):
    """Wrap a workflow node so its entry, exit, transition and failure go to state["trace_events"]."""

    def run(state: AgentState) -> AgentState:
        return Tracer(state["trace_events"]).call_node(name, node, state, reason_of=_last_trace_line)

    return run


class RouterNode:
    """任务路由节点 - 规则提取询盘特征，判定任务类型与执行模式（不调用模型）"""

    def __call__(self, state: AgentState) -> AgentState:
        print("🧭 任务路由节点")
        features = extract_features(state["inquiry_text"])
        decision = classify(features)

        state["task_type"] = decision.task_type.value
        state["mode"] = decision.mode
        state["routing_reasons"] = list(decision.reasons)
        state["missing_fields"] = list(features.missing_fields)

        state["execution_trace"].append(
            f"路由判定: {TASK_LABELS[decision.task_type]}（{decision.mode}模式），"
            f"依据: {'；'.join(decision.reasons)}"
        )
        Tracer(state["trace_events"]).route(
            task_type=decision.task_type.value, mode=decision.mode, reasons=decision.reasons,
        )
        print(f"✅ 路由判定: {decision.task_type.value} ({decision.mode})")
        return state


class AnalysisAgentEntryNode:
    """客户分析入口（agent 分支，任务 4.6）。

    询盘中没有客户编号时，所有分析工具都无法调用，因此生成追问话术要求提供客户编号。
    否则运行客户分析 Agent：报告由 report_generation 生成；Agent 失败时按 Agent_Subgraph 的
    降级与接管规则处理，不返回没有依据的结论。
    """

    def __init__(self, agent_runtime: AgentRuntime | None = None) -> None:
        self._agent_runtime = agent_runtime

    def __call__(self, state: AgentState) -> AgentState:
        print("🧠 客户分析入口节点")
        customer_id = extract_features(state["inquiry_text"]).customer_id
        state["customer_id"] = customer_id
        state["execution_trace"].append(
            f"客户分析进入 agent 分支（客户编号 {customer_id}）" if customer_id
            else "客户分析进入 agent 分支（询盘中没有客户编号）"
        )
        if not customer_id:
            return self._ask_customer_id(state)

        runtime = self._agent_runtime or default_agent_runtime()
        run = run_customer_analysis(
            customer_id, state["inquiry_text"],
            model=runtime.model, invoke_tool=runtime.invoke_tool,
            policy=runtime.policy, clock=runtime.clock, sleep=runtime.sleep,
        )
        state["route_decision"] = RouteDecision.ANALYSIS_REPORT
        state["tool_results"] = [*state["tool_results"], *run.tool_results]
        state["agent_output"] = agent_output_from_run(run)
        state["execution_trace"].extend(agent_trace_lines(run))
        state["status"] = run.status
        state["final_output"] = (run.result or {}).get("content", "")
        state["failure"] = None if run.status == STATUS_COMPLETED else run_failure_text(run)
        status_text = {STATUS_COMPLETED: "已生成报告", "degraded": "降级为指标报告（需人工确认）",
                       "waiting_takeover": "转人工接管"}[run.status]
        degrade_calls = sum(1 for entry in run.tool_log if entry.get("phase") == "degrade")
        degrade_text = f"，降级步骤工具调用 {degrade_calls} 次" if degrade_calls else ""
        state["execution_trace"].append(
            f"客户分析 Agent（agent）：{status_text}，工具调用 {run.tool_calls_used} 次{degrade_text}，"
            f"{len(run.transitions)} 次状态迁移"
        )
        print(f"✅ 客户分析 Agent: {run.status}，工具调用 {run.tool_calls_used} 次")
        return state

    def _ask_customer_id(self, state: AgentState) -> AgentState:
        state["route_decision"] = RouteDecision.ASK_FOLLOWUP
        state["missing_fields"] = ["客户编号"]
        try:
            output = professional_output.generate_follow_up(["客户编号"], state["extracted_params"])
            error = ""
        except Exception as e:
            output, error = "", f"{type(e).__name__}: {scrub_error(str(e))[:100]}"

        if not output or not output.strip():
            state["status"] = "waiting_takeover"
            state["failure"] = f"追问无法生成: {error or '生成结果为空'}"
            state["final_output"] = ""
            state["execution_trace"].append(f"追问无法生成，转人工接管: {state['failure']}")
            return state

        state["final_output"] = output
        state["status"] = STATUS_COMPLETED
        state["execution_trace"].append("分析需要客户编号，已生成追问话术")
        return state


class TechnicianAssistNode:
    """技师复核助手（任务 4.5）。只在路由到技师复核后运行，输出只用于预填技师表单，
    不改变路由、价格、折扣和库存（Property 5，见 tests/test_workflow_agents.py）。"""

    def __init__(self, agent_runtime: AgentRuntime | None = None) -> None:
        self._agent_runtime = agent_runtime

    def __call__(self, state: AgentState) -> AgentState:
        print("🧑‍🔧 技师复核助手节点")
        runtime = self._agent_runtime or default_agent_runtime()
        return run_technician_assist(
            state, model=runtime.model, invoke_tool=runtime.invoke_tool,
            policy=runtime.policy, clock=runtime.clock, sleep=runtime.sleep,
        )


class FollowupNode:
    """参数缺失追问节点 - Router 无法判定任务类型（关键参数缺失）时使用。追问生成失败时记录原因，由接管节点处理"""

    def __call__(self, state: AgentState) -> AgentState:
        print("❓ 参数缺失追问节点")
        state["route_decision"] = RouteDecision.ASK_FOLLOWUP
        try:
            output = professional_output.generate_follow_up(state["missing_fields"], state["extracted_params"])
            error = ""
        except Exception as e:
            output, error = "", f"{type(e).__name__}: {scrub_error(str(e))[:100]}"

        if not output or not output.strip():
            state["failure"] = f"追问无法生成: {error or '生成结果为空'}"
            state["execution_trace"].append(f"追问无法生成，转人工接管: {state['failure']}")
            return state

        state["final_output"] = output
        state["status"] = "completed"
        state["execution_trace"].append(f"追问话术已生成，缺少: {'、'.join(state['missing_fields'])}")
        return state


class TakeoverNode:
    """人工接管节点 - 追问也无法生成时进入。只更新运行状态，不返回任何报价或结论（Requirement 6.5）。接管任务的落库在任务 6 完成"""

    def __call__(self, state: AgentState) -> AgentState:
        print("🙋 人工接管节点")
        state["status"] = "waiting_takeover"
        state["final_output"] = ""
        state["execution_trace"].append("转人工接管，等待人员处理")
        return state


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
            outcome = self.llm_service.extract_with_outcome(inquiry_text)
            extracted_data = outcome.params
            if outcome.failure is not None:
                # LLM 提取失败，params 已由规则降级提取得到。失败原因写入追踪，运行结果不变（任务 4.13）
                Tracer(state["trace_events"]).failure(
                    node="parameter_extraction",
                    error_type=outcome.failure.error_type,
                    message=outcome.failure.message,
                    extraction_mode=outcome.mode,
                )
            for issue in outcome.field_issues:
                # 模型返回了没有字符串内容的字段，该字段按缺失处理，LLM 结果仍然使用（任务 4.15）
                Tracer(state["trace_events"]).failure(
                    node="parameter_extraction",
                    error_type=issue.error_type,
                    message=issue.message,
                    extraction_mode=outcome.mode,
                )
            
            # 发动机以规则为准（与 Router 使用同一规则）：LLM 漏提取或不可用时，用规则识别的发动机补上，
            # 否则排气类询盘会在这里被误判为缺少发动机型号
            engine_text = extract_engine_text(inquiry_text)
            if engine_text and not extracted_data.get("engine"):
                extracted_data["engine"] = engine_text
            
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
            state["execution_trace"].append(f"参数提取失败，使用默认值: {scrub_error(str(e))[:50]}")
        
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
    """置信度检查节点 - 根据置信度决定路由。非标改装复核（nonstandard_review）一律转技师复核，不受置信度影响（D2，Requirement 1.3/1.4）"""
    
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
        
        if state.get("task_type") == TaskType.NONSTANDARD_REVIEW.value:
            state["route_decision"] = RouteDecision.TECH_REVIEW
            state["execution_trace"].append("非标改装分类强制转技师复核（不受置信度影响）")
            print("⚠️  非标改装分类，强制转技师复核")
        
        return state


INVENTORY_TOOL = "inventory_pricing"
PART_NOT_FOUND_TEXT = "价格库中未找到该零件"
# Same per-call limit as the agent's tool calls (requirement 2.3).
INVENTORY_TIMEOUT_S = AgentPolicy().tool_timeout_s


def _price_line_item(item: dict, backend: ToolBackend, tier: str) -> None:
    """Price one line item through the tool backend. A failed call or an unknown part marks the item as not priced."""
    result: ToolResult = backend.call(
        INVENTORY_TOOL,
        {"part_number": item["part_number"], "quantity": item["quantity"], "loyalty_tier": tier},
        INVENTORY_TIMEOUT_S,
    )
    data = result.output if result.ok else None
    if not data or not data.get("found"):
        item["priced"] = False
        item["description"] = PART_NOT_FOUND_TEXT
        return
    item.update({
        "priced": True,
        "description": data.get("description") or "",
        "base_price": data["base_price"],
        "unit_price": data["unit_price"],
        "original_total": data["original_price"],
        "final_total": data["final_price"],
        "bulk_discount_applied": data["bulk_discount_applied"],
        "bulk_discount_rate": data["bulk_discount_rate"],
        "loyalty_multiplier": data["loyalty_multiplier"],
        "inventory_level": data["inventory_level"],
        "stock_status": data["stock_status"],
        "stock_suggestion": data["stock_suggestion"],
        "can_fulfill": data["can_fulfill"],
        "lead_time_days": data["lead_time_days"],
    })


class InventoryCheckNode:
    """库存与价格检查节点 - 逐个行项目通过共享的工具后端查询库存和阶梯价格，并汇总。

    后端与数据源由配置决定（TOOL_BACKEND、DATA_SOURCE），默认 local + mock。
    行项目查询失败（ok 为 false）时标记为"价格库中未找到该零件"，不使整次运行失败。
    """
    
    def __call__(self, state: AgentState) -> AgentState:
        print(f"📦 库存与价格检查节点")

        
        tier = (state.get("customer_history") or {}).get("tier", "new")
        if tier not in ("new", "regular", "vip"):
            tier = "new"
        
        backend = shared_tool_backend()
        line_items = state.get("line_items", [])
        for item in line_items:
            _price_line_item(item, backend, tier)
        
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
        state["status"] = STATUS_BY_ROUTE.get(route_decision, "failed")
        if route_decision not in STATUS_BY_ROUTE:
            state["failure"] = f"路由决策未知: {route_decision}"
        state["execution_trace"].append(f"生成最终输出，路由: {route_decision}")
        return state


def create_agent_graph(agent_runtime: AgentRuntime | None = None) -> StateGraph:
    """创建完整的Agent状态图。agent_runtime 为 None 时，agent 节点使用配置中的模型与数据源。

    TOOL_BACKEND 在这里校验：无效值会在图创建时直接抛出 ToolBackendConfigError，而不是在节点内部
    被 process_inquiry 捕获后变成 failed 状态。
    """
    check_tool_backend_config()
    print("🔄 创建Agent状态图...")
    workflow = StateGraph(AgentState)
    
    workflow.add_node("router", _traced("router", RouterNode()))
    workflow.add_node(ANALYSIS_AGENT_ENTRY_NODE, _traced(ANALYSIS_AGENT_ENTRY_NODE, AnalysisAgentEntryNode(agent_runtime)))
    workflow.add_node(FOLLOWUP_NODE, _traced(FOLLOWUP_NODE, FollowupNode()))
    workflow.add_node(TAKEOVER_NODE, _traced(TAKEOVER_NODE, TakeoverNode()))
    workflow.add_node(TECH_ASSIST_NODE, _traced(TECH_ASSIST_NODE, TechnicianAssistNode(agent_runtime)))
    workflow.add_node("parameter_extraction", _traced("parameter_extraction", ParameterExtractionNode()))
    workflow.add_node("completeness_check", _traced("completeness_check", ParameterCompletenessCheckNode()))
    workflow.add_node("customer_query", _traced("customer_query", CustomerHistoryNode()))
    workflow.add_node("knowledge_query", _traced("knowledge_query", KnowledgeQueryNode()))
    workflow.add_node("confidence_check", _traced("confidence_check", ConfidenceCheckNode()))
    workflow.add_node("inventory_check", _traced("inventory_check", InventoryCheckNode()))
    workflow.add_node("discount_check", _traced("discount_check", DiscountCheckNode()))
    workflow.add_node("generate_final_output", _traced("generate_final_output", FinalOutputNode()))
    
    workflow.set_entry_point("router")
    
    # 入口分支：客户分析进入 agent 分支；参数缺失直接追问；其余类型保持原有节点路径。
    # 非标改装复核仍走工作流节点，只在转技师复核时进入 agent（D2，任务 4.5 接入）
    workflow.add_conditional_edges(
        "router",
        lambda state: state["task_type"],
        {
            TaskType.ANALYSIS_REPORT.value: ANALYSIS_AGENT_ENTRY_NODE,
            TaskType.FOLLOWUP.value: FOLLOWUP_NODE,
            TaskType.STANDARD_QUOTE.value: "parameter_extraction",
            TaskType.MULTI_PART.value: "parameter_extraction",
            TaskType.DISCOUNT_APPROVAL.value: "parameter_extraction",
            TaskType.NONSTANDARD_REVIEW.value: "parameter_extraction",
        }
    )
    # 分析 Agent 转人工接管 → 接管节点；其余（报告、降级报告、追问）→ 结束
    workflow.add_conditional_edges(
        ANALYSIS_AGENT_ENTRY_NODE,
        lambda state: TAKEOVER_NODE if state.get("status") == "waiting_takeover" else DONE,
        {TAKEOVER_NODE: TAKEOVER_NODE, DONE: END}
    )
    
    # 追问生成成功 → 结束；失败 → 人工接管
    workflow.add_conditional_edges(
        FOLLOWUP_NODE,
        lambda state: TAKEOVER_NODE if state.get("failure") else DONE,
        {TAKEOVER_NODE: TAKEOVER_NODE, DONE: END}
    )
    workflow.add_edge(TAKEOVER_NODE, END)
    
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
    
    # 技师复核 → 技师复核助手（预填表单，不改变结论）；其他路由直接结束
    workflow.add_conditional_edges(
        "generate_final_output",
        lambda state: TECH_ASSIST_NODE if state["route_decision"] == RouteDecision.TECH_REVIEW else DONE,
        {TECH_ASSIST_NODE: TECH_ASSIST_NODE, DONE: END}
    )
    workflow.add_edge(TECH_ASSIST_NODE, END)
    graph = workflow.compile()
    print("✅ Agent状态图创建完成")
    return graph


def process_inquiry(inquiry_text: str, agent_runtime: AgentRuntime | None = None) -> AgentState:
    """
    处理客户询盘
    
    Args:
        inquiry_text: 客户询盘文本
        agent_runtime: agent 节点使用的模型、工具与限制。None 时使用配置中的 DeepSeek 与数据源
        
    Returns:
        完整的Agent执行状态
    """
    print(f"\n🚀 开始处理询盘: '{inquiry_text[:50]}...'")
    
    # 创建初始状态
    initial_state = create_initial_state(inquiry_text)
    
    # 获取状态图
    graph = create_agent_graph(agent_runtime)
    
    try:
        # 执行状态图
        final_state = graph.invoke(initial_state)
        Tracer(final_state["trace_events"]).run_end(final_state["status"])
        
        print(f"\n🎉 询盘处理完成")
        print(f"路由决策: {final_state['route_decision']}")
        print(f"执行步骤: {len(final_state['execution_trace'])}个")
        
        return final_state
        
    except Exception as e:
        print(f"❌ 状态图执行失败: {str(e)}")
        
        # 返回错误状态
        # Stored text is scrubbed before it is cut to the cap, so a secret cut at the boundary cannot leak in part.
        stored_text = scrub_error(str(e))
        error_state = initial_state.copy()
        error_state["final_output"] = f"系统处理出错: {stored_text[:100]}"
        error_state["execution_trace"].append(f"执行失败: {stored_text[:50]}")
        error_state["status"] = "failed"
        error_state["failure"] = f"{type(e).__name__}: {stored_text[:200]}"
        
        # A node that raised has already recorded its own failure, and its exit is marked failed. Record one here
        # only when the error came outside any node. A failure earlier in the run (e.g. a parameter extraction
        # fallback) does not count, because the node that raised here did not record this error.
        tracer = Tracer(error_state["trace_events"])
        last_exit = next((event for event in reversed(tracer.events) if event["kind"] == "node_exit"), None)
        if last_exit is None or last_exit["status"] != "failed":
            tracer.failure(node=tracer.current_node() or "graph", error_type=type(e).__name__, message=str(e))
        tracer.run_end("failed")
        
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
