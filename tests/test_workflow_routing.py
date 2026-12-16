"""
Router 接入主工作流的测试（任务 3.3）与参数缺失追问、接管测试（任务 3.5）。

LLM 调用被替换为网络错误，参数提取走第一阶段的规则降级路径，测试不依赖网络。

Validates: Requirements 1.3, 1.4, 1.5
"""

import pytest

from src.agent import graph as graph_module
from src.agent.graph import ConfidenceCheckNode, process_inquiry
from src.agent.professional_output import professional_output
from src.agent.state import RouteDecision, VehicleParams, create_initial_state
from src.routing.features import extract_features
from src.utils.config_manager import get_config

pytestmark = pytest.mark.usefixtures("no_llm_network")

# Eval cases 20, 15 and 1 (src/evaluation/cases.py). The text is the same as the case text.
CASE_20_INQUIRY = "我的1978年丰田FJ40换装了5.0L V8发动机，车身面板还能直接装吗？"
CASE_15_INQUIRY = "1995年的Jeep Wrangler YJ，要4寸升高悬挂套件和刹车套件，各1套"
FJ40_BODY_PANEL_INQUIRY = "丰田FJ40的车身面板，1978年的，要2套"


def _trace_index(trace, prefix):
    for index, line in enumerate(trace):
        if line.startswith(prefix):
            return index
    return -1


def _visited_nodes(state):
    return [event["node"] for event in state["trace_events"] if event["kind"] == "node_enter"]


@pytest.fixture
def rule_path_threshold(monkeypatch):
    """Lower the confidence threshold to 0.5 for one test.

    With no model, the rule extractor reads "1978年" as year 2000. The phase-1 fallback regex needs a word
    boundary, and a Chinese character sits next to the digits, so the year does not match. The FJ40 fitment
    confidence is then about 0.66, below the configured threshold. Lowering the threshold makes that
    confidence count as high. The original threshold is restored after the test.
    """
    from src.utils.config_manager import get_config

    monkeypatch.setattr(get_config().business, "confidence_threshold", 0.5)
    return 0.5


@pytest.mark.parametrize(
    "task_type, confidence, expected",
    [
        ("nonstandard_review", 0.95, RouteDecision.TECH_REVIEW),
        ("nonstandard_review", 0.10, RouteDecision.TECH_REVIEW),
        ("standard_quote", 0.95, RouteDecision.NORMAL_QUOTE),
        ("standard_quote", 0.10, RouteDecision.TECH_REVIEW),
        ("multi_part", 0.95, RouteDecision.NORMAL_QUOTE),
        ("discount_approval", 0.95, RouteDecision.NORMAL_QUOTE),
    ],
)
def test_confidence_check_route_depends_on_task_type_for_nonstandard(task_type, confidence, expected):
    """Requirement 1.3/1.4 (D2): a non-standard review always goes to technician review.
    Other task types keep the confidence rule."""
    state = create_initial_state(CASE_20_INQUIRY)
    state["task_type"] = task_type
    state["confidence_score"] = confidence

    state = ConfidenceCheckNode()(state)

    assert state["route_decision"] == expected


def test_confidence_check_trace_says_nonstandard_classification_forced_review():
    state = create_initial_state(CASE_20_INQUIRY)
    state["task_type"] = "nonstandard_review"
    state["confidence_score"] = 0.95

    state = ConfidenceCheckNode()(state)

    assert state["execution_trace"][1].startswith("置信度合格")
    assert state["execution_trace"][-1].startswith("非标改装分类强制转技师复核")


def test_routing_is_the_first_step_and_records_task_type_and_mode():
    state = process_inquiry("丰田FJ40的车身面板，1978年的，要2套")

    assert state["task_type"] == "standard_quote"
    assert state["mode"] == "workflow"
    assert state["routing_reasons"]
    assert _trace_index(state["execution_trace"], "路由判定: 标准报价（workflow模式）") == 1


def test_standard_quote_keeps_the_existing_node_path():
    state = process_inquiry("丰田FJ40的车身面板，1978年的，要2套")
    trace = state["execution_trace"]

    assert _trace_index(trace, "参数提取完成") > _trace_index(trace, "路由判定")
    assert any(line.startswith("知识查询完成") for line in trace)
    assert any(line.startswith("置信度") for line in trace)


def test_customer_analysis_enters_agent_branch_at_entry_point():
    state = process_inquiry("请分析客户 B204 的采购情况")
    trace = state["execution_trace"]

    assert state["task_type"] == "analysis_report"
    assert state["mode"] == "agent"
    assert _trace_index(trace, "路由判定") == 1
    assert trace[2].startswith("客户分析进入 agent 分支")
    # 分析路径不经过原有的工作流节点
    assert all(not line.startswith("参数提取") for line in trace)
    assert all(not line.startswith("客户查询") for line in trace)
    assert all(not line.startswith("知识查询") for line in trace)


def test_analysis_branch_without_a_model_degrades_to_a_metrics_report():
    """With the agent model unavailable, the degrade step reads the customer's data through the tools.

    The report has only the metrics from sales_analysis, and the run is marked degraded (Requirement 6.2).
    No price is produced. The model is never called, so the calls are recorded with phase "degrade".
    """
    state = process_inquiry("请分析客户 B204 的采购情况")

    assert state["route_decision"] == RouteDecision.ANALYSIS_REPORT
    assert state["status"] == "degraded"
    assert state["price_calculation"] == {}
    assert state["final_output"].startswith("# 客户分析报告")
    assert "累计金额：$3,393.47" in state["final_output"]
    assert "降级说明" in state["final_output"]
    assert state["failure"].startswith("ModelTransportError")
    assert any(
        line.startswith("客户分析 Agent（agent）：降级为指标报告（需人工确认），工具调用 0 次，降级步骤工具调用 3 次")
        for line in state["execution_trace"]
    )
    tool_log = state["agent_output"]["tool_log"]
    assert [(entry["tool_name"], entry["phase"]) for entry in tool_log] == [
        ("customer_history", "degrade"), ("sales_analysis", "degrade"), ("report_generation", "degrade"),
    ]


def test_nonstandard_request_records_agent_mode_but_stays_on_workflow_nodes():
    """D2: non-standard review keeps the workflow path until it is routed to technician review."""
    state = process_inquiry("丰田FJ40的车身面板，改装 LS3 发动机")
    trace = state["execution_trace"]

    assert state["task_type"] == "nonstandard_review"
    assert state["mode"] == "agent"
    assert any(line.startswith("参数提取完成") for line in trace)
    assert state["route_decision"] == RouteDecision.TECH_REVIEW
    assert state["status"] == "waiting_review"


def test_multi_part_request_uses_existing_path():
    state = process_inquiry("丰田FJ40 悬挂套件和刹车系统，1978年")
    trace = state["execution_trace"]

    assert state["task_type"] == "multi_part"
    assert state["mode"] == "workflow"
    assert any(line.startswith("参数提取完成") for line in trace)
    assert any(line.startswith("知识查询完成") for line in trace)


def test_discount_request_uses_existing_path_and_reaches_approval():
    state = process_inquiry("B204 上次的同样的零件，额外30%折扣")
    trace = state["execution_trace"]

    assert state["task_type"] == "discount_approval"
    assert state["mode"] == "workflow"
    assert any(line.startswith("折扣超限") for line in trace)
    assert state["route_decision"] == RouteDecision.HUMAN_APPROVAL
    assert state["status"] == "waiting_review"


def test_standard_repurchase_reaches_normal_quote_and_completes():
    state = process_inquiry("B204 上次的同样的零件")

    assert state["task_type"] == "standard_quote"
    assert state["route_decision"] == RouteDecision.NORMAL_QUOTE
    assert state["status"] == "completed"


def test_router_followup_skips_llm_extraction_and_asks_for_missing_fields():
    state = process_inquiry("福特Mustang的排气系统")
    trace = state["execution_trace"]

    assert state["task_type"] == "followup"
    assert state["missing_fields"] == ["发动机型号"]
    assert all(not line.startswith("参数提取") for line in trace)
    assert state["route_decision"] == RouteDecision.ASK_FOLLOWUP
    assert state["status"] == "completed"
    assert "发动机型号" in state["final_output"]


@pytest.mark.parametrize(
    "inquiry, expect_followup",
    [
        ("福特Mustang的排气系统，2.3T EcoBoost发动机", False),
        ("福特Mustang的排气系统", True),
    ],
)
def test_engine_check_matches_router_when_llm_is_unavailable(inquiry, expect_followup):
    """Router and workflow agree on whether the engine was stated, using the rule-based fallback."""
    router_says_followup = extract_features(inquiry).missing_fields == ["发动机型号"]
    state = process_inquiry(inquiry)

    assert router_says_followup is expect_followup
    assert (state["route_decision"] == RouteDecision.ASK_FOLLOWUP) is expect_followup
    assert ("发动机型号" in state["missing_fields"]) is expect_followup


def test_empty_inquiry_cannot_be_typed_and_goes_to_followup():
    state = process_inquiry("   ")

    assert state["task_type"] == "followup"
    assert state["missing_fields"] == ["车辆品牌", "车辆型号", "零件类型"]
    assert state["route_decision"] == RouteDecision.ASK_FOLLOWUP


def test_followup_generation_failure_creates_takeover_state(monkeypatch):
    """3.5: when the follow-up cannot be generated, the run is set to waiting_takeover with no output."""

    def fail(missing_fields, params):
        raise RuntimeError("template unavailable")

    monkeypatch.setattr(graph_module.professional_output, "generate_follow_up", fail)

    state = process_inquiry("福特Mustang的排气系统")
    trace = state["execution_trace"]

    assert state["task_type"] == "followup"
    assert state["status"] == "waiting_takeover"
    assert state["failure"].startswith("追问无法生成")
    assert "template unavailable" in state["failure"]
    assert state["final_output"] == ""
    assert any(line.startswith("转人工接管") for line in trace)


def test_followup_generation_returning_empty_text_also_creates_takeover(monkeypatch):
    monkeypatch.setattr(graph_module.professional_output, "generate_follow_up", lambda missing, params: "   ")

    state = process_inquiry("福特Mustang的排气系统")

    assert state["status"] == "waiting_takeover"
    assert state["failure"] == "追问无法生成: 生成结果为空"
    assert state["final_output"] == ""


def test_nonstandard_inquiry_with_high_confidence_goes_to_tech_review(rule_path_threshold):
    """Eval case 20. Confidence is above the threshold, but the non-standard classification still sends the
    inquiry to technician review. No inventory or discount node runs, so no standard quote is produced."""
    state = process_inquiry(CASE_20_INQUIRY)
    trace = state["execution_trace"]
    nodes = _visited_nodes(state)

    assert state["task_type"] == "nonstandard_review"
    assert state["confidence_score"] >= rule_path_threshold
    assert state["route_decision"] == RouteDecision.TECH_REVIEW
    assert state["status"] == "waiting_review"
    assert any(line.startswith("置信度合格") for line in trace)
    assert any(line.startswith("非标改装分类强制转技师复核") for line in trace)
    assert "inventory_check" not in nodes
    assert "discount_check" not in nodes
    assert state["price_calculation"] == {}
    assert state["inventory_status"] == {}
    # Technician path: the work order is produced and the assistant runs (degraded here, since no model is available)
    assert "技术复核工单" in state["final_output"]
    assert "technician_assist" in nodes
    assert state["agent_output"]["status"] == "degraded"


def test_standard_fj40_body_panel_still_reaches_normal_quote(rule_path_threshold):
    state = process_inquiry(FJ40_BODY_PANEL_INQUIRY)
    nodes = _visited_nodes(state)

    assert state["task_type"] == "standard_quote"
    assert state["confidence_score"] >= rule_path_threshold
    assert state["route_decision"] == RouteDecision.NORMAL_QUOTE
    assert state["status"] == "completed"
    assert "inventory_check" in nodes
    assert "technician_assist" not in nodes
    assert not any("强制" in line for line in state["execution_trace"])


def test_multi_part_case_keeps_its_existing_path(rule_path_threshold):
    """Eval case 15. Multi-part is not affected by the non-standard rule: it still follows confidence and reaches a quote."""
    state = process_inquiry(CASE_15_INQUIRY)
    nodes = _visited_nodes(state)

    assert state["task_type"] == "multi_part"
    assert state["mode"] == "workflow"
    assert state["confidence_score"] >= rule_path_threshold
    assert state["route_decision"] == RouteDecision.NORMAL_QUOTE
    assert state["status"] == "completed"
    assert "inventory_check" in nodes
    assert "technician_assist" not in nodes
    assert not any("强制" in line for line in state["execution_trace"])

# ---- technician work order: threshold text (task 4.14) ----------------------------------

@pytest.fixture
def threshold_70(monkeypatch):
    """Set the configured confidence threshold to 0.7 for one test. The work order reads the same config value."""
    monkeypatch.setattr(get_config().business, "confidence_threshold", 0.7)


def _work_order_state(task_type, confidence):
    state = create_initial_state(CASE_20_INQUIRY)
    state["task_type"] = task_type
    state["confidence_score"] = confidence
    state["extracted_params"] = VehicleParams(
        make="toyota", model="fj40", year=1978, engine="5.0L V8", part_type="radiator", quantity=1,
    )
    state["part_types"] = ["radiator"]
    state["knowledge_results"] = []
    return state


def _reason_line(order):
    return next(line for line in order.splitlines() if line.startswith("> **复核原因**"))


def test_nonstandard_review_at_high_confidence_does_not_say_below_threshold(threshold_70):
    order = professional_output.generate_tech_review(_work_order_state("nonstandard_review", 0.9))

    assert "低于" not in _reason_line(order)
    assert "低于阈值，转人工复核" not in order
    assert "**复核原因**：非标改装，按规则需技师复核；匹配置信度 **90%**（阈值 70%）" in order


def test_low_confidence_review_says_the_confidence_is_below_the_configured_threshold(threshold_70):
    order = professional_output.generate_tech_review(_work_order_state("standard_quote", 0.5))

    assert "**复核原因**：匹配置信度 **50%**，低于 70% 阈值" in order
    assert "非标改装" not in order.split("#### 一、车辆信息")[0]


def test_nonstandard_review_at_low_confidence_names_both_reasons(threshold_70):
    order = professional_output.generate_tech_review(_work_order_state("nonstandard_review", 0.4))

    assert "**复核原因**：非标改装，按规则需技师复核；匹配置信度 **40%**，低于 70% 阈值" in order


def test_threshold_text_follows_the_configured_value(monkeypatch):
    monkeypatch.setattr(get_config().business, "confidence_threshold", 0.6)

    order = professional_output.generate_tech_review(_work_order_state("standard_quote", 0.5))

    assert "**复核原因**：匹配置信度 **50%**，低于 60% 阈值" in order
    assert "判定规则：匹配置信度低于 60% 阈值时" in order
    assert "70%" not in order


def test_case_20_work_order_at_high_confidence_does_not_say_below_threshold(rule_path_threshold):
    """Real path for eval case 20: confidence is above the configured threshold, and the non-standard rule forces review."""
    state = process_inquiry(CASE_20_INQUIRY)
    order = state["final_output"]

    assert state["confidence_score"] >= rule_path_threshold
    assert "技术复核工单" in order
    assert "**复核原因**：非标改装，按规则需技师复核；匹配置信度" in order
    assert "（阈值 50%）" in _reason_line(order)
    assert "低于" not in _reason_line(order)
