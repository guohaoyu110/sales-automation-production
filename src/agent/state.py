"""
Agent状态管理模块
定义核心数据模型和Agent执行状态
"""

from typing import TypedDict, List, Optional, Dict, Any
from pydantic import BaseModel, ConfigDict, Field
from datetime import datetime

from src.tools.schemas import ToolResult


class VehicleParams(BaseModel):
    """车辆参数提取结果"""
    make: str = Field(..., description="车辆品牌，如：toyota, ford")
    model: str = Field(..., description="车辆型号，如：fj40, mustang")
    year: int = Field(..., ge=1900, le=2024, description="车辆年份")
    engine: Optional[str] = Field(None, description="发动机排量，如：2.3T EcoBoost, 5.0L V8")
    part_type: str = Field(..., description="零件类型，如：body_panels, exhaust, suspension")
    quantity: int = Field(..., ge=1, le=1000, description="购买数量")
    requirements: List[str] = Field(default_factory=list, description="额外需求，如：['brake_conversion', '4_inch_lift']")
    
    # Pydantic v2 配置：示例数据通过 json_schema_extra 输出到 JSON Schema
    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "make": "toyota",
                "model": "fj40",
                "year": 1978,
                "engine": None,
                "part_type": "body_panels",
                "quantity": 2,
                "requirements": []
            }
        }
    )


class PartInfo(BaseModel):
    """零件信息模型"""
    part_number: str = Field(..., description="零件编号")
    description: str = Field(..., description="零件描述")
    unit_price: float = Field(..., ge=0, description="单价")
    stock_quantity: int = Field(..., ge=0, description="库存数量")
    compatibility: List[str] = Field(default_factory=list, description="兼容车型列表")
    
    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "part_number": "BP-FJ40-78",
                "description": "钢制车身面板，1975-1978年丰田FJ40通用",
                "unit_price": 450.00,
                "stock_quantity": 15,
                "compatibility": ["toyota_fj40_1975", "toyota_fj40_1976", "toyota_fj40_1977", "toyota_fj40_1978"]
            }
        }
    )


class CustomerInfo(BaseModel):
    """客户信息模型"""
    account_id: str = Field(..., description="客户账号ID")
    name: str = Field(..., description="客户名称")
    tier: str = Field("bronze", description="客户等级：bronze, silver, gold")
    order_history: List[Dict[str, Any]] = Field(default_factory=list, description="历史订单列表")
    total_spent: float = Field(0.0, ge=0, description="累计消费金额")
    
    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "account_id": "B204",
                "name": "Apex Off-Road",
                "tier": "gold",
                "order_history": [
                    {
                        "date": "2024-09-15",
                        "sku": "BP-FJ40-78",
                        "quantity": 3,
                        "total": 1350.00
                    }
                ],
                "total_spent": 1350.00
            }
        }
    )


# 使用TypedDict定义Agent状态（与LangGraph兼容）
class AgentState(TypedDict):
    """Agent执行状态 - 与LangGraph兼容的类型定义"""
    inquiry_text: str                     # 原始询盘文本
    extracted_params: VehicleParams      # 提取的结构化参数
    missing_fields: List[str]            # 缺失的关键字段
    confidence_score: float              # 知识库匹配置信度 (0.0-1.0)
    matched_parts: List[Dict[str, Any]]  # 匹配的SKU列表
    quote_summary: Dict[str, Any]        # 报价计算结果
    customer_history: Optional[Dict[str, Any]]  # 客户历史数据
    route_decision: str                  # 路由结果: "normal_quote" | "ask_followup" | "human_approval" | "tech_review" | "analysis_report"
    execution_trace: List[str]           # 供前端展示的步骤执行轨迹
    final_output: str                    # 最终生成的报价单/追问话术/转人工摘要
    # 注意：LangGraph只保留这里声明过的字段，节点写入未声明的字段会被丢弃
    part_types: List[str]                # 询盘涉及的零件类别（多SKU场景有多个）
    customer_id: Optional[str]           # 询盘中的客户编号，如 B204
    is_repurchase: bool                  # 是否为老客户复购（按历史订单）
    requested_discount: float            # 客户在系统价基础上额外要求的折扣（0.08 表示 8%）
    knowledge_results: List[Dict[str, Any]]  # 每个零件类别的知识库查询结果
    installation_prerequisites: List[str]    # 安装前置条件（多SKU合并）
    line_items: List[Dict[str, Any]]     # 报价行项目（含推荐配件），库存检查后带价格
    inventory_status: Dict[str, Any]     # 库存汇总
    price_calculation: Dict[str, Any]    # 价格汇总（原价、系统建议价、客户期望价、折扣率）
    review_record: Optional[Dict[str, Any]]  # 人工审批/技师复核的结论（转人工后由人填写）
    # 第二阶段新增
    task_type: Optional[str]             # Router 判定的任务类型（TaskType 的值），如 "standard_quote"
    mode: Optional[str]                  # 执行模式："workflow" 或 "agent"
    routing_reasons: List[str]           # Router 命中的规则说明
    tool_results: List[ToolResult]       # agent 分支的工具调用结果
    agent_output: Optional[Dict[str, Any]]  # agent 通过输出 Schema 校验后的结果
    status: str                          # running | completed | degraded | waiting_review | waiting_takeover | failed
    failure: Optional[str]               # 失败或转接管的原因，无失败时为 None
    trace_events: List[Dict[str, Any]]   # 工作流追踪事件（节点、迁移、路由、失败），见 src/tracing/tracer.py


# 路由决策常量
class RouteDecision:
    """路由决策常量"""
    NORMAL_QUOTE = "normal_quote"      # 正常报价
    ASK_FOLLOWUP = "ask_followup"      # 参数缺失追问
    HUMAN_APPROVAL = "human_approval"  # 人工审批
    TECH_REVIEW = "tech_review"        # 技师复核
    ANALYSIS_REPORT = "analysis_report"  # 客户分析报告（agent 分支，任务 4.6）


# 业务常量（后续可移到配置）
class BusinessConstants:
    """业务常量定义"""
    BULK_THRESHOLD = 10                # 批量阈值（>10套享受折扣）
    BULK_DISCOUNT = 0.10               # 批量折扣率（10%）
    MARGIN_REDLINE = 0.15              # 毛利红线（15%总折扣）
    CONFIDENCE_THRESHOLD = 0.7         # 置信度阈值（<70%转技师）
    
    # 关键适配字段
    CRITICAL_FIELDS = ["engine", "model_year", "trim"]


def create_initial_state(inquiry_text: str) -> AgentState:
    """创建初始Agent状态"""
    return {
        "inquiry_text": inquiry_text,
        "extracted_params": VehicleParams(
            make="unknown",
            model="unknown", 
            year=2000,  # 使用有效年份
            part_type="unknown",
            quantity=1
        ),
        "missing_fields": [],
        "confidence_score": 1.0,
        "matched_parts": [],
        "quote_summary": {},
        "customer_history": None,
        "route_decision": RouteDecision.NORMAL_QUOTE,
        "execution_trace": ["收到客户询盘"],
        "final_output": "",
        "part_types": [],
        "customer_id": None,
        "is_repurchase": False,
        "requested_discount": 0.0,
        "knowledge_results": [],
        "installation_prerequisites": [],
        "line_items": [],
        "inventory_status": {},
        "price_calculation": {},
        "review_record": None,
        "task_type": None,
        "mode": None,
        "routing_reasons": [],
        "tool_results": [],
        "agent_output": None,
        "status": "running",
        "failure": None,
        "trace_events": [],
    }


def serialize_state(state: AgentState) -> Dict[str, Any]:
    """
    把工作流状态转换为 JSON 兼容的字典。
    VehicleParams 与 ToolResult 转为 dict；其余字段直接保存（它们已是 JSON 类型）。
    """
    data: Dict[str, Any] = {}
    for key, value in state.items():
        if key == "extracted_params":
            data[key] = value.model_dump(mode="json")
        elif key == "tool_results":
            data[key] = [result.model_dump(mode="json") for result in value]
        else:
            data[key] = value
    return data


def deserialize_state(data: Dict[str, Any]) -> AgentState:
    """serialize_state 的逆操作：把 VehicleParams 与 ToolResult 还原为 Pydantic 对象。"""
    state = dict(data)
    state["extracted_params"] = VehicleParams.model_validate(data["extracted_params"])
    state["tool_results"] = [ToolResult.model_validate(item) for item in data.get("tool_results", [])]
    return state  # type: ignore[return-value]


if __name__ == "__main__":
    # 测试数据模型
    print("=== 数据模型测试 ===")
    
    # 测试VehicleParams
    vehicle = VehicleParams(
        make="toyota",
        model="fj40",
        year=1978,
        part_type="body_panels",
        quantity=2
    )
    print(f"VehicleParams: {vehicle.model_dump_json(indent=2)}")
    
    # 测试PartInfo
    part = PartInfo(
        part_number="BP-FJ40-78",
        description="钢制车身面板",
        unit_price=450.00,
        stock_quantity=15,
        compatibility=["toyota_fj40_1975", "toyota_fj40_1978"]
    )
    print(f"\nPartInfo: {part.model_dump_json(indent=2)}")
    
    # 测试初始状态
    state = create_initial_state("测试询盘")
    print(f"\n初始状态创建成功: {len(state)}个字段")
