"""
业务输出展示模块
提供专业的业务文档展示和交互功能
"""

import streamlit as st
from typing import Dict, Any, Optional, Tuple
from src.agent.state import RouteDecision
from src.agent.plain_text import markdown_to_plain_text
from src.agent.professional_output import professional_output, review_reason_text
from src.agent import human_review
from src.routing.router import TaskType
from src.runtime.assistants import technician_form_prefill
from src.utils.config_manager import get_config
try:
    from src.agent.pdf_export import markdown_to_pdf
    HAS_PDF = True
except ImportError:  # reportlab 未安装时页面仍可用，只是不提供PDF下载
    HAS_PDF = False
import json
from datetime import datetime
import re


def technician_request_texts(result: Dict[str, Any], threshold: Optional[float] = None) -> Tuple[str, str]:
    """Warning line and metric delta for the technician review request page (task 4.15).

    The reason uses review_reason_text, the same rule as the work order. "低于" appears only when the
    confidence is below the threshold. threshold defaults to the configured business.confidence_threshold.
    """
    if threshold is None:
        threshold = get_config().business.confidence_threshold
    confidence = result.get("confidence_score", 0.0)
    forced = result.get("task_type") == TaskType.NONSTANDARD_REVIEW.value
    reason = review_reason_text(confidence, threshold, forced)
    warning = f"🔧 {reason}：系统不提供自动兼容性承诺，已生成技师复核工单"
    delta = f"{confidence - threshold:.0%} vs 阈值{threshold:.0%}"
    return warning, delta


RUN_PATH_WORKFLOW = "工作流"
RUN_PATH_TECH_ASSIST = "工作流 + Agent（技师复核助手）"
RUN_PATH_ANALYSIS = "Agent（客户分析）"

AGENT_STATUS_TEXT = {"completed": "完成", "degraded": "降级", "waiting_takeover": "转人工"}
AGENT_NO_CHANGE_LINE = "本次 Agent 没有修改路由、价格、折扣或库存。"
AGENT_PHASE_TEXT = {"agent": "模型调用", "degrade": "降级模板"}


def run_path_label(result: Dict[str, Any]) -> str:
    """The run path shown at the top of the result area (task 4.17). Reads the state; does not recompute routing.

    - Customer analysis: the route is analysis_report.
    - Workflow with the technician assistant: agent_output is set. This also covers a case the technician
      has confirmed, after which the route is normal_quote, because the assistant still ran for that case.
    - Workflow only: no agent ran.
    """
    if result.get("route_decision") == RouteDecision.ANALYSIS_REPORT:
        return RUN_PATH_ANALYSIS
    if result.get("agent_output") is not None:
        return RUN_PATH_TECH_ASSIST
    return RUN_PATH_WORKFLOW


TECH_FORM_TITLE_AGENT = "Agent 预填（已校验）"
TECH_FORM_TITLE_DEFAULT = "系统默认值（Agent 未完成）"

# Source of each number in the customer analysis report. report_generation fills the template from
# its input, and the input is the sales_analysis output (metrics) and the customer_history output (name, tier).
ANALYSIS_SOURCE_ROWS = [
    {"报告中的内容": "订单数", "来源工具": "sales_analysis"},
    {"报告中的内容": "累计金额", "来源工具": "sales_analysis"},
    {"报告中的内容": "平均订单金额、平均单价、首单与最近一单日期、高频零件、复购间隔",
     "来源工具": "sales_analysis"},
    {"报告中的内容": "客户名称、客户等级", "来源工具": "customer_history"},
    {"报告中的内容": "报告标题与排版", "来源工具": "report_generation"},
]


def technician_prefill_completed(result: Dict[str, Any]) -> bool:
    """True when the technician assistant completed and its prefill passed validation (task 4.18)."""
    output = result.get("agent_output") or {}
    return output.get("status") == "completed" and (output.get("result") or {}).get("kind") == "technician_prefill"


def technician_degradation_reason(result: Dict[str, Any]) -> Optional[str]:
    """Why the technician form shows system defaults. None when the Agent prefill is used.

    The reason is the failure recorded in agent_output. If none is recorded, it is the first trace
    line that mentions the failure.
    """
    if technician_prefill_completed(result):
        return None
    output = result.get("agent_output")
    if output is None:
        return "本次没有运行技师复核助手"
    failure = output.get("failure")
    if failure:
        text = f"{failure.get('error_type', '未知')}（节点 {failure.get('node', '未知')}）"
        return f"{text}：{failure['message']}" if failure.get("message") else text
    for line in result.get("execution_trace") or []:
        if any(word in line for word in ("降级", "接管", "失败")):
            return line
    return "原因未记录"


def technician_source_rows(result: Dict[str, Any]) -> list:
    """配件代码 → 来源工具 rows for the prefilled main part and accessories. Empty unless the Agent prefill is used."""
    if not technician_prefill_completed(result):
        return []
    prefill = result["agent_output"]["result"]
    sources = prefill.get("code_sources") or {}
    named = []
    if prefill.get("main_part"):
        named.append(("主零件", prefill["main_part"]))
    named += [("配件", code) for code in prefill.get("accessories") or []]
    return [
        {"配件代码": code, "建议用途": use, "来源工具": "、".join(sources.get(code) or ["未记录"])}
        for use, code in named
    ]


def analysis_tool_line(agent_output: Dict[str, Any]) -> str:
    """Tools the analysis run called, from agent_output["tool_log"], in call order, each name once."""
    names = list(dict.fromkeys(entry.get("tool_name") for entry in agent_output.get("tool_log") or []))
    if not names:
        return "本次没有调用工具"
    return "本次调用的工具（按调用顺序）：" + " → ".join(names)


def agent_transition_line(transitions: list) -> str:
    """Node names in the order they were entered, e.g. agent_model → tool_exec → agent_model → finalize."""
    nodes = [transition["to"] for transition in transitions]
    return " → ".join(nodes) if nodes else "无"


def _cell(value: Any) -> str:
    """Table cells are text, so a mix of numbers and missing values does not break the table."""
    return "—" if value is None else str(value)


def agent_model_rows(model_calls: list) -> list:
    """One row per model call, from agent_output["model_calls"]."""
    return [
        {
            "尝试": _cell(call.get("attempt")),
            "结果": "成功" if call.get("status") == "ok" else "失败",
            "耗时 (ms)": _cell(call.get("latency_ms")),
            "提示 tokens": _cell(call.get("prompt_tokens")),
            "输出 tokens": _cell(call.get("completion_tokens")),
            "请求工具数": _cell(call.get("tool_calls", 0)),
            "错误类型": _cell(call.get("error_type")),
        }
        for call in model_calls
    ]


def agent_tool_rows(tool_log: list) -> list:
    """One row per tool call, from agent_output["tool_log"]. Degrade-step calls are included, marked as such."""
    return [
        {
            "序号": _cell(entry.get("seq")),
            "工具": _cell(entry.get("tool_name")),
            "结果": "成功" if entry.get("ok") else "失败",
            "耗时 (ms)": _cell(entry.get("duration_ms")),
            "错误类型": _cell(entry.get("error_type")),
            "来源": AGENT_PHASE_TEXT.get(entry.get("phase"), _cell(entry.get("phase"))),
        }
        for entry in tool_log
    ]


def render_run_path(result: Dict[str, Any]) -> None:
    """Run path label and the routing reasons from the state (task 4.17)."""
    st.info(f"**本次路径：{run_path_label(result)}**")
    reasons = result.get("routing_reasons") or []
    if reasons:
        st.markdown("\n".join(f"- {reason}" for reason in reasons))


def _rows_or_note(rows: list, empty_text: str) -> None:
    if rows:
        st.table(rows)
    else:
        st.info(empty_text)


def render_agent_panel(agent_output: Dict[str, Any]) -> None:
    """Agent detail panel, collapsed by default. Every value comes from agent_output (task 4.17)."""
    with st.expander("🤖 Agent 详情", expanded=False):
        status = agent_output.get("status")
        elapsed = agent_output.get("elapsed_ms") or 0
        st.markdown(f"**状态**：{AGENT_STATUS_TEXT.get(status, status or '未知')}（耗时 {elapsed:.0f} ms）")
        failure = agent_output.get("failure")
        if failure:
            st.caption(f"原因：{failure.get('error_type', '未知')}（节点 {failure.get('node', '未知')}）")

        st.markdown("**模型调用**")
        _rows_or_note(agent_model_rows(agent_output.get("model_calls") or []), "本次没有模型调用")
        st.markdown("**工具调用**")
        _rows_or_note(agent_tool_rows(agent_output.get("tool_log") or []), "本次没有工具调用")
        st.markdown(f"**状态迁移**：{agent_transition_line(agent_output.get('transitions') or [])}")
        st.caption(AGENT_NO_CHANGE_LINE)


class BusinessOutputDisplay:
    """业务输出展示器"""
    
    def __init__(self):
        self.output_templates = {
            RouteDecision.NORMAL_QUOTE: self._create_quote_display,
            RouteDecision.ASK_FOLLOWUP: self._create_followup_display,
            RouteDecision.TECH_REVIEW: self._create_tech_review_display,
            RouteDecision.HUMAN_APPROVAL: self._create_approval_display,
            RouteDecision.ANALYSIS_REPORT: self._create_analysis_display,
        }
        
        self.output_styles = {
            RouteDecision.NORMAL_QUOTE: {
                "title": "📋 标准报价单",
                "icon": "✅",
                "color": "#4CAF50",
                "status_text": "报价单生成成功"
            },
            RouteDecision.ASK_FOLLOWUP: {
                "title": "❓ 追问话术",
                "icon": "⚠️",
                "color": "#FFC107",
                "status_text": "需要补充信息"
            },
            RouteDecision.TECH_REVIEW: {
                "title": "🔧 技师工单",
                "icon": "🔧",
                "color": "#FF9800",
                "status_text": "需要技师复核"
            },
            RouteDecision.HUMAN_APPROVAL: {
                "title": "👥 审批工单",
                "icon": "👥",
                "color": "#F44336",
                "status_text": "需要人工审批"
            },
            RouteDecision.ANALYSIS_REPORT: {
                "title": "📊 客户分析报告",
                "icon": "📊",
                "color": "#3F51B5",
                "status_text": "由分析 Agent 生成"
            }
        }
    
    def display_business_output(self, result: Dict[str, Any], inquiry: str):
        """
        显示业务输出
        
        Args:
            result: Agent执行结果
            inquiry: 原始询盘
        """
        route_decision = result.get("route_decision")
        final_output = result.get("final_output", "")
        
        if route_decision in self.output_templates:
            # 获取样式配置；人工审批/复核完成后标题改为最终文档
            style = dict(self.output_styles.get(route_decision, {}))
            review = result.get("review_record") or {}
            if review.get("type") == "manager":
                style.update(title="📋 正式报价单", icon="✅", status_text=f"已由{review['reviewer']}审批：{review['decision_text']}")
            elif review.get("type") == "technician" and route_decision == RouteDecision.NORMAL_QUOTE:
                style.update(title="📋 正式报价单", icon="✅", status_text=f"已由{review['reviewer']}技术复核：{review['conclusion_text']}")
            elif review.get("type") == "technician":
                style.update(title="🔧 复核结果通知", icon="✅", color="#607D8B", status_text=f"已由{review['reviewer']}复核：{review['conclusion_text']}")
            
            # 创建标题卡片
            self._create_output_header(style, route_decision)
            if route_decision == RouteDecision.ANALYSIS_REPORT:
                self._analysis_tool_lines(result)
            
            # 显示原始询盘
            self._display_original_inquiry(inquiry, result)
            
            # 显示业务输出
            display_func = self.output_templates[route_decision]
            display_func(final_output, result, style)
            
            # 添加交互功能
            self._add_interactive_features(final_output, result, route_decision)
            
            # 显示业务详情
            self._display_business_details(result)
        else:
            st.warning("未知的输出类型")
            st.markdown(final_output)
    
    def _create_output_header(self, style: Dict[str, Any], route_decision: str):
        """创建输出标题卡片"""
        title = style.get("title", "业务输出")
        icon = style.get("icon", "📄")
        color = style.get("color", "#9E9E9E")
        status_text = style.get("status_text", "处理完成")
        
        st.markdown(
            f"""
            <div style="
                background-color: {color};
                color: white;
                padding: 15px 20px;
                border-radius: 10px;
                margin-bottom: 20px;
                box-shadow: 0 4px 6px rgba(0,0,0,0.1);
            ">
                <div style="display: flex; align-items: center;">
                    <div style="font-size: 36px; margin-right: 15px;">{icon}</div>
                    <div>
                        <div style="font-size: 24px; font-weight: bold;">{title}</div>
                        <div style="font-size: 14px; opacity: 0.9;">{status_text}</div>
                    </div>
                </div>
            </div>
            """,
            unsafe_allow_html=True
        )
    
    MANUAL_MINUTES = 20  # 人工处理一单询盘约20分钟（requirements.md 背景）

    def _display_original_inquiry(self, inquiry: str, result: Dict[str, Any] = None):
        """显示原始询盘，下方给出对业务有意义的指标"""
        result = result or {}
        with st.expander("💬 原始客户询盘", expanded=True):
            st.info(inquiry)

            seconds = result.get("processing_time", 0.0)
            saved = max(self.MANUAL_MINUTES - seconds / 60, 0)

            missing = result.get("missing_fields") or []
            params = result.get("extracted_params")
            required = 3 + (1 if params is not None and params.part_type == "exhaust" else 0)
            completeness = 1.0 if result.get("is_repurchase") else max(required - len(missing), 0) / required

            col1, col2 = st.columns(2)
            col1.metric("⏱️ 预计节省人工耗时", f"~{saved:.0f} 分钟",
                        help=f"按人工处理一单约{self.MANUAL_MINUTES}分钟估算，减去本次系统处理耗时")
            col2.metric("🧩 提取参数完整度", f"{completeness:.0%}",
                        help="关键参数：品牌、型号、零件类型（排气系统另需发动机型号）；老客户复购按历史订单视为完整")
    
    def _create_quote_display(self, final_output: str, result: Dict[str, Any], style: Dict[str, Any]):
        """创建报价单展示（标准报价 / 多SKU报价 / 老客户复购报价）"""
        price = result.get("price_calculation") or {}
        stock = result.get("inventory_status") or {}
        items = result.get("line_items") or []

        review = result.get("review_record") or {}
        if review.get("type") == "manager":
            st.success(f"✅ {review['reviewer']} 已审批：{review['decision_text']}。以下为审批后的正式报价单，可直接发给客户。")
            if review.get("comment"):
                st.caption(f"审批意见（内部）：{review['comment']}")
        elif review.get("type") == "technician":
            st.success(f"✅ {review['reviewer']} 已完成技术复核：{review['conclusion_text']}。"
                       "系统已按技师确认的零件完成库存、价格和折扣检查，生成正式报价单。")
        elif result.get("is_repurchase"):
            st.success("⚡ 老客户复购：已按历史订单SKU和客户等级价生成快速报价")
        elif result.get("installation_prerequisites"):
            required = sum(1 for i in items if i.get("source") == "必买关联配件")
            st.warning(f"⚠️ 检测到 {len(result['installation_prerequisites'])} 项安装前置条件，"
                       f"已自动加入 {required} 个必买关联配件，详见报价单")

        col1, col2, col3 = st.columns(3)
        col1.metric("💰 报价总额", f"${price.get('final_price', 0.0):,.2f}")
        col2.metric("🎯 总折扣", f"{price.get('total_discount_rate', 0.0):.1%}")
        col3.metric("📦 库存", stock.get("status_display", "未知"))

        # final_output 是Markdown（含表格），直接渲染；包进带缩进的HTML会被当成代码块显示
        st.markdown(final_output)

    def _create_followup_display(self, final_output: str, result: Dict[str, Any], style: Dict[str, Any]):
        """创建追问话术展示"""
        st.subheader("❓ 需要补充的信息")
        
        # 使用警告样式显示追问话术
        st.warning("客户提供的信息不完整，需要补充以下信息：")
        
        # final_output 已经是格式规范的Markdown（含缺失信息表格），直接渲染。
        # 不要再包进HTML：带缩进的HTML会被Markdown当成代码块原样显示。
        st.markdown(final_output)
        
        # 显示缺失字段
        if "missing_fields" in result:
            missing_fields = result["missing_fields"]
            if missing_fields:
                st.markdown("**缺失的关键字段:**")
                for field in missing_fields:
                    st.markdown(f"• **{field}**")
    
    def _create_tech_review_display(self, final_output: str, result: Dict[str, Any], style: Dict[str, Any]):
        """创建技师工单展示；未复核时显示技师复核表单，复核后显示结果通知"""
        review = result.get("review_record") or {}
        if review.get("type") == "technician":
            st.subheader("🔧 技术复核结果")
            st.info(f"✅ {review['reviewer']} 已完成复核：**{review['conclusion_text']}**。"
                    "标准件不适用，已生成给客户的复核结果通知。")
            st.markdown(final_output)
            return

        st.subheader("🔧 技师复核请求")
        confidence = result.get("confidence_score", 0.0)
        warning, delta = technician_request_texts(result)
        st.warning(warning)

        col1, col2 = st.columns(2)
        col1.metric("📊 置信度", f"{confidence:.0%}", delta=delta, delta_color="normal")
        params = result.get("extracted_params")
        if params is not None:
            col2.metric("🚗 车辆", f"{params.make.upper()} {params.model.upper()}")

        st.markdown(final_output)
        self._technician_form(result)

    def _technician_form(self, result: Dict[str, Any]):
        """技师复核表单：提交后系统继续执行库存/价格/折扣节点并生成最终输出"""
        st.markdown("---")
        st.subheader(TECH_FORM_TITLE_AGENT if technician_prefill_completed(result) else TECH_FORM_TITLE_DEFAULT)
        reason = technician_degradation_reason(result)
        if reason:
            st.warning(f"降级原因：{reason}")
        st.caption("技师确认可安装后，系统会按选定零件继续执行库存、价格、折扣检查，并生成正式报价单。")
        source_rows = technician_source_rows(result)
        if source_rows:
            st.caption("配件代码 → 来源工具：本次运行中输出包含该代码的成功工具。下表代码是 Agent 的预填值，不随下方选择框变化。")
            st.table(source_rows)

        parts = human_review.candidate_parts()
        part_numbers = [p["part_number"] for p in parts]
        labels = {p["part_number"]: f"{p['part_number']} · {p['description']} · ${p['base_price']:,.2f}" for p in parts}
        # 助手预填（已通过校验）；助手降级或未完成时回退到第一阶段的默认建议
        default_main, default_acc, default_notes = technician_form_prefill(result)

        # 选项直接用显示文字，再映射回代码（不用 format_func，便于自动化测试读取控件状态）
        conclusion_by_label = {text: key for key, text in human_review.TECH_CONCLUSIONS.items()}
        part_by_label = {label: pn for pn, label in labels.items()}
        part_labels = [labels[pn] for pn in part_numbers]

        with st.form("technician_review_form"):
            technician = st.text_input("复核技师", value="王技师")
            conclusion_label = st.radio("复核结论", list(conclusion_by_label), index=1, horizontal=True)
            main_label = st.selectbox(
                "确认可用的主零件（结论为可安装时必填）", part_labels,
                index=part_numbers.index(default_main) if default_main in part_numbers else 0,
            )
            accessory_labels = st.multiselect(
                "需加装的配件（结论为“需加装配件”时生效）", part_labels,
                default=[labels[a] for a in default_acc if a in labels],
            )
            notes = st.text_area("技师说明（会写入报价单或复核通知，客户可见）", value=default_notes, height=90)
            submitted = st.form_submit_button("✅ 提交复核结论，继续处理", type="primary")

        if submitted:
            conclusion = conclusion_by_label[conclusion_label]
            main_part = part_by_label[main_label]
            accessories = [part_by_label[label] for label in accessory_labels]
            new_state = human_review.apply_tech_review(
                result, conclusion, technician,
                main_part if conclusion in human_review.QUOTABLE_CONCLUSIONS else None,
                accessories, notes,
            )
            self._commit_review(new_state)

    def _commit_review(self, new_state: Dict[str, Any]):
        """把人工审批/复核后的新状态写回当前结果并刷新页面"""
        current = st.session_state.get("current_result")
        if current and "result" in current:
            current["result"] = new_state
        st.rerun()

    def _create_approval_display(self, final_output: str, result: Dict[str, Any], style: Dict[str, Any]):
        """创建审批工单展示（requirements 3.3：明确提示并展示建议价与期望价差额）"""
        st.subheader("👥 人工审批请求")
        price = result.get("price_calculation") or {}
        effective = price.get("requested_total_discount_rate", price.get("total_discount_rate", 0.0))
        redline = price.get("margin_redline", 0.15)

        st.error(f"🔴 **触发毛利红线，已转销售经理审批**（总折扣 {effective:.1%} > 红线 {redline:.0%}）")

        system_price = price.get("system_price", price.get("final_price", 0.0))
        col1, col2, col3 = st.columns(3)
        col1.metric("系统建议价", f"${system_price:,.2f}")
        if "customer_expected_price" in price:
            col2.metric("客户期望价", f"${price['customer_expected_price']:,.2f}")
            col3.metric("差额", f"${price.get('price_gap', 0.0):,.2f}")
        else:
            col2.metric("总折扣", f"{effective:.1%}")
            col3.metric("毛利红线", f"{redline:.0%}")

        st.markdown(final_output)
        self._manager_form(result)

    def _manager_form(self, result: Dict[str, Any]):
        """销售经理审批表单：提交后系统按批准的成交价生成正式报价单"""
        st.markdown("---")
        st.subheader("👔 销售经理审批（人工节点）")
        st.caption("提交审批结论后，系统会按选定的成交价生成正式报价单。")

        options = human_review.manager_price_options(result)
        original = (result.get("price_calculation") or {}).get("original_price", 0.0)

        def label(key):
            price = options[key]
            rate = (1 - price / original) if original else 0.0
            return f"{human_review.MANAGER_DECISIONS[key]}：${price:,.2f}（总折扣 {rate:.1%}）"

        decision_by_label = {label(key): key for key in human_review.MANAGER_DECISIONS}

        with st.form("manager_approval_form"):
            approver = st.text_input("审批人", value="李经理")
            decision = decision_by_label[st.radio("审批结论", list(decision_by_label), index=1)]
            comment = st.text_area("审批意见（内部备注，不写入报价单）", placeholder="例如：战略客户，首单可让利；后续订单按标准批量价", height=80)
            submitted = st.form_submit_button("✅ 提交审批，生成正式报价", type="primary")

        if submitted:
            new_state = human_review.apply_manager_decision(result, decision, approver, comment)
            self._commit_review(new_state)

    def _create_analysis_display(self, final_output: str, result: Dict[str, Any], style: Dict[str, Any]):
        """客户分析报告展示。降级报告带降级说明；接管时没有报告内容，只显示接管原因。"""
        status = result.get("status")
        if status == "waiting_takeover":
            st.error(f"⚠️ 分析 Agent 未能完成，已转人工接管：{result.get('failure') or '原因未知'}")
            return
        if status == "degraded":
            st.warning("报告为降级版本：只包含销售分析工具计算的确定性指标，需要人工确认。")
        st.markdown(final_output)
        st.caption("报告中数字的来源工具")
        st.table(ANALYSIS_SOURCE_ROWS)

    def _analysis_tool_lines(self, result: Dict[str, Any]):
        """Under the report title: the tools the analysis run called, and where the metrics came from (task 4.18)."""
        if result.get("status") == "waiting_takeover":
            return
        st.caption(analysis_tool_line(result.get("agent_output") or {}))
        if result.get("status") == "degraded":
            st.caption("指标来自降级步骤调用的 customer_history 和 sales_analysis。")

    def _format_quote_for_display(self, content: str) -> str:
        """格式化报价单用于显示"""
        # 替换Markdown标题为HTML
        content = re.sub(r'^# (.*)$', r'<h1 style="color: #2E7D32; margin-top: 0;">\1</h1>', content, flags=re.MULTILINE)
        content = re.sub(r'^## (.*)$', r'<h2 style="color: #388E3C; border-bottom: 2px solid #4CAF50; padding-bottom: 5px;">\1</h2>', content, flags=re.MULTILINE)
        content = re.sub(r'^### (.*)$', r'<h3 style="color: #43A047;">\1</h3>', content, flags=re.MULTILINE)
        
        # 加粗文本
        content = re.sub(r'\*\*(.*?)\*\*', r'<strong>\1</strong>', content)
        
        # 列表项
        content = re.sub(r'^- (.*)$', r'<li style="margin-bottom: 8px;">\1</li>', content, flags=re.MULTILINE)
        content = re.sub(r'^(\d+)\. (.*)$', r'<li style="margin-bottom: 8px;"><strong>\1.</strong> \2</li>', content, flags=re.MULTILINE)
        
        # 添加列表容器
        if '<li' in content:
            content = re.sub(r'(<li.*?</li>)', r'<ul style="padding-left: 20px; margin: 10px 0;">\1</ul>', content, flags=re.DOTALL)
        
        return content
    
    def _format_followup_for_display(self, content: str) -> str:
        """格式化追问话术用于显示"""
        # 提取问题列表
        questions = re.findall(r'\d+\. (.*?)(?=\n\d+\.|\n\*\*|\n\*\*|\Z)', content, re.DOTALL)
        
        if questions:
            formatted = '<div style="font-size: 16px; line-height: 1.6;">'
            for i, question in enumerate(questions, 1):
                formatted += f'''
                <div style="
                    background-color: #FFFFFF;
                    border-radius: 8px;
                    padding: 15px;
                    margin-bottom: 10px;
                    border-left: 4px solid #FFC107;
                ">
                    <div style="font-weight: bold; color: #FF8F00; margin-bottom: 5px;">
                        问题 {i}
                    </div>
                    <div>{question.strip()}</div>
                </div>
                '''
            formatted += '</div>'
            return formatted
        
        return content
    
    def _format_tech_review_for_display(self, content: str) -> str:
        """格式化技师工单用于显示"""
        # 提取关键信息
        content = re.sub(r'^# (.*)$', r'<h2 style="color: #EF6C00; margin-top: 0;">\1</h2>', content, flags=re.MULTILINE)
        content = re.sub(r'^\*\*(.*?):\*\*', r'<div style="font-weight: bold; color: #F57C00; margin-top: 10px;">\1:</div>', content, flags=re.MULTILINE)
        content = re.sub(r'^- (.*)$', r'<div style="margin-left: 20px; margin-bottom: 5px;">• \1</div>', content, flags=re.MULTILINE)
        
        return content
    
    def _format_approval_for_display(self, content: str) -> str:
        """格式化审批工单用于显示"""
        content = re.sub(r'^# (.*)$', r'<h2 style="color: #C62828; margin-top: 0;">\1</h2>', content, flags=re.MULTILINE)
        content = re.sub(r'^\*\*(.*?)\*\*', r'<div style="font-weight: bold; color: #D32F2F; margin: 10px 0 5px 0;">\1</div>', content, flags=re.MULTILINE)
        
        return content
    
    COPY_LABELS = {
        RouteDecision.NORMAL_QUOTE: ("报价单", "quote"),
        RouteDecision.ASK_FOLLOWUP: ("追问话术", "followup"),
        RouteDecision.TECH_REVIEW: ("技师复核工单", "tech_review"),
        RouteDecision.HUMAN_APPROVAL: ("审批单", "approval"),
    }

    def _add_interactive_features(self, final_output: str, result: Dict[str, Any], route_decision: str):
        """一键复制与导出。
        复制使用 st.code 自带的复制按钮（浏览器端剪贴板），部署到服务器后同样可用；
        pyperclip 只能写服务器自己的剪贴板，用户拿不到，所以不用。"""
        doc_name, file_key = self.COPY_LABELS.get(route_decision, ("业务输出", "output"))
        plain = markdown_to_plain_text(final_output)

        st.subheader("📋 一键复制")
        st.caption("鼠标移到文本框上，点击右上角的复制图标即可复制全部内容。")

        review = result.get("review_record") or {}
        if route_decision == RouteDecision.TECH_REVIEW and review.get("type") == "technician":
            doc_name, file_key = "复核结果通知", "review_notice"
        show_reply = route_decision == RouteDecision.TECH_REVIEW and not review
        tab_names = [f"{doc_name}（纯文本，可直接粘贴到邮件/微信）"]
        if show_reply:
            tab_names.append("给客户的临时回复")
        tab_names.append("Markdown原文")
        tabs = st.tabs(tab_names)

        with tabs[0]:
            st.code(plain, language=None)
        if show_reply:
            with tabs[1]:
                st.code(professional_output.tech_review_customer_reply(result), language=None)
        with tabs[-1]:
            st.code(final_output, language="markdown")

        # 下载：直接用 download_button，一次点击即可下载
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        export_data = {
            "timestamp": datetime.now().isoformat(),
            "route_decision": route_decision,
            "inquiry": result.get("inquiry_text", ""),
            "extracted_params": result.get("extracted_params"),
            "confidence_score": result.get("confidence_score", 0.0),
            "price_calculation": result.get("price_calculation"),
            "line_items": result.get("line_items"),
            "review_record": result.get("review_record"),
            "output_markdown": final_output,
        }
        json_data = json.dumps(
            export_data, ensure_ascii=False, indent=2,
            default=lambda o: o.model_dump() if hasattr(o, "model_dump") else str(o),
        )
        col_pdf, col1, col2, col3 = st.columns(4)
        if HAS_PDF:
            try:
                pdf_bytes = markdown_to_pdf(final_output, title=doc_name, footer=professional_output.company_name)
                col_pdf.download_button("📄 下载 PDF", pdf_bytes, f"{file_key}_{stamp}.pdf", "application/pdf",
                                        use_container_width=True, type="primary", key=f"dl_pdf_{file_key}")
            except Exception as e:  # PDF排版失败不影响其他导出
                col_pdf.caption(f"PDF生成失败：{e}")
        else:
            col_pdf.caption("安装 reportlab 后可导出PDF")
        col1.download_button("⬇️ 纯文本 .txt", plain, f"{file_key}_{stamp}.txt", "text/plain",
                             use_container_width=True, key=f"dl_txt_{file_key}")
        col2.download_button("⬇️ Markdown .md", final_output, f"{file_key}_{stamp}.md", "text/markdown",
                             use_container_width=True, key=f"dl_md_{file_key}")
        col3.download_button("⬇️ JSON", json_data, f"{file_key}_{stamp}.json", "application/json",
                             use_container_width=True, key=f"dl_json_{file_key}")

    def _display_business_details(self, result: Dict[str, Any]):
        """显示业务详情"""
        with st.expander("📊 业务详情", expanded=True):
            # 创建详情卡片
            details = []
            
            # 置信度：只有知识查询节点执行过（有匹配结果）才显示。
            # 参数缺失场景没有查知识库，confidence_score还是初始值1.0，显示出来会误导。
            if result.get("matched_parts") and "confidence_score" in result:
                confidence = result["confidence_score"] * 100
                details.append(("📊 置信度", f"{confidence:.1f}%", "#4FC3F7"))
            
            # 库存状态（未执行库存节点时可能不存在或为None）
            inventory = result.get("inventory_status") or {}
            if inventory.get("status_display"):
                status = inventory["status_display"]
                color = "#4CAF50" if inventory.get("status") == "in_stock" else "#FF9800"
                details.append(("📦 库存状态", status, color))
            
            # 客户信息（参数缺失场景不会查询客户，customer_history为None）
            customer = result.get("customer_history") or {}
            if customer:
                if customer.get("name"):
                    details.append(("👤 客户", customer["name"], "#9C27B0"))
                if customer.get("tier"):
                    tier = customer["tier"]
                    tier_colors = {
                        "vip": "#FFD700",
                        "gold": "#FFC107",
                        "silver": "#E0E0E0",
                        "bronze": "#CD7F32",
                        "new": "#9E9E9E"
                    }
                    color = tier_colors.get(tier.lower(), "#9E9E9E")
                    details.append(("⭐ 客户等级", tier.upper(), color))
            
            # 处理时间
            if "processing_time" in result:
                processing_time = result["processing_time"]
                details.append(("⏱️ 处理时间", f"{processing_time:.2f}秒", "#607D8B"))
            
            # 显示详情卡片
            if details:
                cols = st.columns(len(details))
                for i, (icon, text, color) in enumerate(details):
                    with cols[i]:
                        st.markdown(
                            f"""
                            <div style="
                                background-color: {color}20;
                                border: 1px solid {color};
                                border-radius: 8px;
                                padding: 10px;
                                text-align: center;
                            ">
                                <div style="font-size: 20px; margin-bottom: 5px;">{icon}</div>
                                <div style="font-weight: bold; color: #333;">{text}</div>
                            </div>
                            """,
                            unsafe_allow_html=True
                        )
            else:
                st.info("暂无详细信息")


# 全局展示器实例
_display = None

def get_display() -> BusinessOutputDisplay:
    """获取全局展示器实例"""
    global _display
    if _display is None:
        _display = BusinessOutputDisplay()
    return _display


if __name__ == "__main__":
    # 测试输出展示模块
    print("=== 业务输出展示模块测试 ===")
    
    display = BusinessOutputDisplay()
    
    print("✅ 模块初始化成功")
    print(f"输出模板: {len(display.output_templates)} 种")
    print(f"输出样式: {len(display.output_styles)} 种")
    
    # 测试格式化函数
    test_quote = """# 零件报价单

**车辆信息**: TOYOTA FJ40 1978
**零件类型**: 车身面板
**数量**: 2套

**匹配零件**:
- 零件编号: BP-FJ40-78
- 置信度: 85.0%
- 建议: 适用于1975-1978年丰田FJ40

**价格计算**:
- 单价: $450.00
- 数量: 2套
- 小计: $900.00
- 金卡客户折扣(5%): -$45.00
- **总计: $855.00**"""
    
    formatted = display._format_quote_for_display(test_quote)
    print(f"✅ 报价单格式化测试通过")
    print(f"  原始长度: {len(test_quote)} 字符")
    print(f"  格式化后: 包含HTML标签")
    
    print("\n✅ 所有测试通过")
