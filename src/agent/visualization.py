"""
执行状态可视化模块
提供Agent执行过程的可视化展示功能
"""

import html
import re
import streamlit as st
from typing import List, Dict, Any
from src.agent.state import RouteDecision
import time
from datetime import datetime


class ExecutionVisualizer:
    """执行状态可视化器"""
    
    def __init__(self):
        self.node_colors = {
            "parameter_extraction": "#4FC3F7",  # 蓝色
            "completeness_check": "#81C784",    # 绿色
            "customer_history": "#FFB74D",      # 橙色
            "knowledge_query": "#BA68C8",       # 紫色
            "confidence_check": "#FF8A65",      # 红色
            "inventory_check": "#AED581",       # 浅绿
            "discount_check": "#64B5F6",        # 天蓝
            "final_output": "#7986CB",          # 靛蓝
            "manager_approval": "#8D6E63",      # 棕色（人工节点）
            "technician_review": "#EC407A"      # 粉红（人工节点）
        }
        
        self.node_icons = {
            "parameter_extraction": "🔍",
            "completeness_check": "📋",
            "customer_history": "👤",
            "knowledge_query": "🔎",
            "confidence_check": "📊",
            "inventory_check": "📦",
            "discount_check": "💰",
            "final_output": "📝",
            "manager_approval": "👔",
            "technician_review": "🧑‍🔧"
        }
        
        self.node_names = {
            "parameter_extraction": "参数提取",
            "completeness_check": "完整性检查",
            "customer_history": "客户历史查询",
            "knowledge_query": "知识查询",
            "confidence_check": "置信度检查",
            "inventory_check": "库存检查",
            "discount_check": "折扣检查",
            "final_output": "最终输出",
            "manager_approval": "经理审批",
            "technician_review": "技师复核"
        }
        
        self.route_colors = {
            RouteDecision.NORMAL_QUOTE: "#4CAF50",      # 绿色
            RouteDecision.ASK_FOLLOWUP: "#FFC107",      # 黄色
            RouteDecision.TECH_REVIEW: "#FF9800",       # 橙色
            RouteDecision.HUMAN_APPROVAL: "#F44336",    # 红色
            RouteDecision.ANALYSIS_REPORT: "#3F51B5"    # 靛蓝
        }
        
        self.route_icons = {
            RouteDecision.NORMAL_QUOTE: "✅",
            RouteDecision.ASK_FOLLOWUP: "❓",
            RouteDecision.TECH_REVIEW: "🔧",
            RouteDecision.HUMAN_APPROVAL: "👥",
            RouteDecision.ANALYSIS_REPORT: "📊"
        }
    
    # 节点执行顺序（与graph.py中的状态图一致）
    NODE_ORDER = [
        "parameter_extraction",
        "completeness_check",
        "customer_history",
        "knowledge_query",
        "confidence_check",
        "inventory_check",
        "discount_check",
        "final_output"
    ]

    # 每个节点在execution_trace中写入的文字（见graph.py各节点的execution_trace.append）
    # 注意："知识查询完成，置信度: 0.95" 也包含"置信度"，所以置信度检查节点要用更精确的关键词
    NODE_TRACE_KEYWORDS = {
        "parameter_extraction": ["参数提取"],
        "completeness_check": ["参数完整", "参数不完整"],
        "customer_history": ["客户查询", "客户工具"],
        "knowledge_query": ["知识查询", "知识工具"],
        "confidence_check": ["置信度合格", "置信度过低"],
        "inventory_check": ["库存检查", "库存工具"],
        "discount_check": ["折扣合格", "折扣超限"],
        "final_output": ["生成最终输出"]
    }

    # 人工节点的轨迹以固定前缀开头（见 human_review.py），优先识别，
    # 避免 "转销售经理审批" / "转技师复核" 这类Agent节点的文字被误认成人工节点
    HUMAN_NODE_PREFIXES = {
        "【经理审批】": "manager_approval",
        "【技师复核】": "technician_review",
    }

    FINAL_OUTPUT_LABELS = {
        "normal_quote": "报价单",
        "ask_followup": "追问话术",
        "tech_review": "技师工单",
        "human_approval": "审批单",
    }

    def _trace_node(self, trace: str):
        """把一条执行轨迹映射到节点ID；不对应任何节点（如"收到客户询盘"）时返回None"""
        for prefix, node_id in self.HUMAN_NODE_PREFIXES.items():
            if trace.startswith(prefix):
                return node_id
        for node_id in self.NODE_ORDER:
            if any(keyword in trace for keyword in self.NODE_TRACE_KEYWORDS[node_id]):
                return node_id
        return None

    def _final_output_label(self, trace: str) -> str:
        if "复核结果通知" in trace:
            return "复核通知"
        match = re.search(r"路由: (\w+)", trace)
        return self.FINAL_OUTPUT_LABELS.get(match.group(1), "") if match else ""

    def create_node_flow_chart(self, execution_trace: List[str], current_node: str = None):
        """
        创建节点流转图表：只显示实际执行过的节点，箭头放在两个节点之间，
        箭头上标注上一个节点的执行结果（即流转到下一个节点的原因）。
        
        Args:
            execution_trace: 执行轨迹列表
            current_node: 当前正在执行的节点（可选）
        """
        flow_html = self.build_node_flow_html(execution_trace, current_node)
        if flow_html is None:
            st.info("暂无执行记录")
            return
        st.markdown(flow_html, unsafe_allow_html=True)

    def build_node_flow_html(self, execution_trace: List[str], current_node: str = None):
        """
        生成节点流转图的HTML（单行、无缩进，避免被Markdown当成代码块）

        Returns:
            HTML字符串；没有任何已执行节点时返回None
        """
        # 按执行轨迹的实际顺序画节点：人工节点出现在它真正发生的位置，
        # 同一节点执行两次（如人工复核前后各生成一次最终输出）也会画两次
        steps = [(node_id, trace) for trace in execution_trace
                 if (node_id := self._trace_node(trace)) is not None]
        if current_node and all(node_id != current_node for node_id, _ in steps):
            steps.append((current_node, ""))
        if not steps:
            return None

        parts = []
        for i, (node_id, trace) in enumerate(steps):
            sub_label = self._final_output_label(trace) if node_id == "final_output" else ""
            card = self._node_card_html(node_id, is_current=(node_id == current_node and not trace),
                                        sub_label=sub_label)
            if i == 0:
                parts.append(f'<div style="display:flex;align-items:center;">{card}</div>')
            else:
                # 箭头标签 = 上一个节点的执行结果，说明为什么走到当前节点
                reason = steps[i - 1][1]
                # 箭头和后面的节点放在同一个块里，换行时箭头不会单独留在行尾
                parts.append(
                    f'<div style="display:flex;align-items:center;">'
                    f'{self._arrow_html(reason)}{card}</div>'
                )

        return (
            '<div style="display:flex;flex-wrap:wrap;align-items:center;'
            'row-gap:14px;padding:6px 0 12px 0;">'
            + "".join(parts)
            + '</div>'
        )

    def _node_card_html(self, node_id: str, is_current: bool = False, sub_label: str = "") -> str:
        """单个节点卡片；人工节点用虚线边框区分"""
        human = node_id in self.HUMAN_NODE_PREFIXES.values()
        if is_current:
            border = "3px solid #FFD700"
            status = "执行中..."
        else:
            border = "2px dashed #FFFFFF" if human else "2px solid #4CAF50"
            status = "👤 人工完成" if human else (f"✅ {sub_label}" if sub_label else "✅ 完成")
        return (
            f'<div style="background-color:{self.node_colors[node_id]};color:white;'
            f'padding:8px 6px;border-radius:10px;text-align:center;border:{border};'
            f'min-width:84px;flex-shrink:0;box-shadow:0 2px 4px rgba(0,0,0,0.15);">'
            f'<div style="font-size:22px;line-height:1.2;">{self.node_icons[node_id]}</div>'
            f'<div style="font-weight:bold;font-size:13px;white-space:nowrap;">{self.node_names[node_id]}</div>'
            f'<div style="font-size:11px;opacity:0.9;">{status}</div>'
            f'</div>'
        )

    def _arrow_html(self, reason: str) -> str:
        """两个节点之间的箭头，上方标注流转原因"""
        if len(reason) > 26:
            reason = reason[:26] + "…"
        # 轨迹文本可能包含客户输入（如车型），需要转义
        reason = html.escape(reason)
        return (
            '<div style="display:flex;flex-direction:column;align-items:center;'
            'width:88px;margin:0 4px;flex-shrink:0;">'
            f'<div style="font-size:11px;color:#555;text-align:center;line-height:1.3;'
            f'margin-bottom:2px;word-break:break-all;">{reason}</div>'
            '<div style="font-size:24px;color:#666;line-height:1;">→</div>'
            '</div>'
        )

    def _find_node_trace(self, node_id: str, execution_trace: List[str]):
        """返回该节点写入execution_trace的那条记录；节点未执行时返回None"""
        for trace in execution_trace:
            for keyword in self.NODE_TRACE_KEYWORDS.get(node_id, []):
                if keyword in trace:
                    return trace
        return None

    def _is_node_executed(self, node_id: str, execution_trace: List[str]) -> bool:
        """检查节点是否已执行"""
        return self._find_node_trace(node_id, execution_trace) is not None
    
    def create_timeline_view(self, execution_trace: List[str], processing_time: float = None):
        """
        创建时间线视图
        
        Args:
            execution_trace: 执行轨迹列表
            processing_time: 总处理时间（秒）
        """
        st.subheader("⏱️ 执行时间线")
        
        # 创建时间线容器
        timeline_html = """
        <div style="
            border-left: 3px solid #4FC3F7;
            padding-left: 20px;
            margin-left: 10px;
            position: relative;
        ">
        """
        
        for i, step in enumerate(execution_trace):
            # 计算相对时间（模拟）
            time_offset = f"{i * 0.3:.1f}s"
            
            # 确定节点类型和图标
            icon = "⏺️"
            color = "#4FC3F7"
            
            if "参数提取" in step:
                icon = "🔍"
                color = self.node_colors["parameter_extraction"]
            elif "参数完整" in step or "参数不完整" in step:
                icon = "📋"
                color = self.node_colors["completeness_check"]
            elif "客户查询" in step:
                icon = "👤"
                color = self.node_colors["customer_history"]
            elif "知识查询" in step:
                icon = "🔎"
                color = self.node_colors["knowledge_query"]
            elif "置信度" in step:
                icon = "📊"
                color = self.node_colors["confidence_check"]
            elif "库存检查" in step:
                icon = "📦"
                color = self.node_colors["inventory_check"]
            elif "折扣" in step:
                icon = "💰"
                color = self.node_colors["discount_check"]
            elif "生成最终输出" in step:
                icon = "📝"
                color = self.node_colors["final_output"]
            
            timeline_html += f"""
            <div style="
                position: relative;
                margin-bottom: 20px;
            ">
                <div style="
                    position: absolute;
                    left: -28px;
                    top: 0;
                    width: 20px;
                    height: 20px;
                    background-color: {color};
                    border-radius: 50%;
                    border: 2px solid white;
                    display: flex;
                    align-items: center;
                    justify-content: center;
                    color: white;
                    font-size: 12px;
                ">
                    {icon}
                </div>
                <div style="
                    background-color: #F5F5F5;
                    padding: 10px 15px;
                    border-radius: 8px;
                    border-left: 4px solid {color};
                    margin-left: 10px;
                ">
                    <div style="font-weight: bold; color: #333;">{step}</div>
                    <div style="font-size: 12px; color: #666; margin-top: 5px;">
                        <span style="background-color: #E3F2FD; padding: 2px 8px; border-radius: 10px;">
                            +{time_offset}
                        </span>
                    </div>
                </div>
            </div>
            """
        
        timeline_html += "</div>"
        
        # 显示时间线
        st.markdown(timeline_html, unsafe_allow_html=True)
        
        # 显示总处理时间
        if processing_time:
            col1, col2, col3 = st.columns([1, 2, 1])
            with col2:
                st.metric("总处理时间", f"{processing_time:.2f}秒")
    
    def create_route_decision_card(self, route_decision: str, decision_reason: str = None):
        """
        创建路由决策卡片
        
        Args:
            route_decision: 路由决策值
            decision_reason: 决策原因（可选）
        """
        st.subheader("🎯 路由决策分析")
        
        # 路由决策描述
        route_descriptions = {
            RouteDecision.NORMAL_QUOTE: "正常报价流程",
            RouteDecision.ASK_FOLLOWUP: "参数缺失，需要追问",
            RouteDecision.TECH_REVIEW: "置信度过低，转技师复核",
            RouteDecision.HUMAN_APPROVAL: "折扣超限，转人工审批",
            RouteDecision.ANALYSIS_REPORT: "客户分析，由分析 Agent 生成报告"
        }
        
        description = route_descriptions.get(route_decision, "未知决策")
        icon = self.route_icons.get(route_decision, "❔")
        color = self.route_colors.get(route_decision, "#9E9E9E")
        
        # 创建决策卡片
        st.markdown(
            f"""
            <div style="
                background-color: {color};
                color: white;
                padding: 20px;
                border-radius: 10px;
                text-align: center;
                margin-bottom: 20px;
                box-shadow: 0 4px 6px rgba(0,0,0,0.1);
            ">
                <div style="font-size: 48px; margin-bottom: 10px;">{icon}</div>
                <div style="font-size: 24px; font-weight: bold; margin-bottom: 10px;">
                    {route_decision.upper()}
                </div>
                <div style="font-size: 16px; opacity: 0.9;">{description}</div>
            </div>
            """,
            unsafe_allow_html=True
        )
        
        # 显示决策原因
        if decision_reason:
            with st.expander("📋 决策原因分析", expanded=True):
                st.info(decision_reason)
    
    def create_performance_metrics(self, result: Dict[str, Any]):
        """
        创建性能指标卡片
        
        Args:
            result: Agent执行结果
        """
        st.subheader("📊 性能指标")
        
        # 路由决策已在上方的大卡片显示，这里只放3个指标，避免窄列截断文字
        cols = st.columns(3)
        
        with cols[0]:
            # 执行步骤数
            execution_trace = result.get("execution_trace", [])
            step_count = len(execution_trace)
            st.metric("执行步骤", step_count)
        
        with cols[1]:
            # 置信度评分：知识查询没执行时（如参数缺失直接追问）confidence_score 只是初始值，不显示
            if result.get("matched_parts"):
                confidence_score = result.get("confidence_score", 0.0)
                st.metric("匹配置信度", f"{confidence_score*100:.1f}%")
            else:
                st.metric("匹配置信度", "—", help="参数不完整，未进行零件匹配")
        
        with cols[2]:
            # 处理时间（如果有）
            if "processing_time" in result:
                processing_time = result["processing_time"]
                st.metric("处理耗时", f"{processing_time:.2f}s")
            else:
                st.metric("状态", "完成")
        
        # 额外的性能指标
        with st.expander("📈 详细指标", expanded=False):
            col1, col2 = st.columns(2)
            
            with col1:
                # 参数提取质量
                missing_fields = result.get("missing_fields", [])
                param_completeness = 1.0 - (len(missing_fields) / 3)  # 最多3个关键字段
                st.progress(param_completeness, text=f"参数完整性: {param_completeness*100:.0f}%")
                
                # 库存状态
                inventory_status = result.get("inventory_status") or {}
                if inventory_status.get("status_display"):
                    status_text = inventory_status["status_display"]
                    status_color = "#4CAF50" if inventory_status.get("status") == "in_stock" else "#FF9800"
                    st.markdown(f"库存状态: <span style='color:{status_color};font-weight:bold'>{status_text}</span>", unsafe_allow_html=True)
            
            with col2:
                # 折扣情况
                price_calc = result.get("price_calculation") or {}
                # 待审批时显示客户要求的总折扣（触发审批的依据）；审批后显示实际成交折扣
                if result.get("route_decision") == RouteDecision.HUMAN_APPROVAL:
                    total_discount = price_calc.get(
                        "requested_total_discount_rate", price_calc.get("total_discount_rate", 0.0)
                    )
                else:
                    total_discount = price_calc.get("total_discount_rate", 0.0)
                
                # 创建折扣进度条
                discount_percent = min(total_discount * 100, 100)
                discount_color = "#4CAF50" if total_discount <= 0.15 else "#F44336"
                
                st.markdown(f"总折扣率: {discount_percent:.1f}%")
                st.markdown(
                    f"""
                    <div style="
                        width: 100%;
                        background-color: #E0E0E0;
                        border-radius: 10px;
                        height: 20px;
                        margin-top: 5px;
                    ">
                        <div style="
                            width: {discount_percent}%;
                            background-color: {discount_color};
                            height: 100%;
                            border-radius: 10px;
                            text-align: center;
                            color: white;
                            font-size: 12px;
                            line-height: 20px;
                        ">
                            {discount_percent:.1f}%
                        </div>
                    </div>
                    <div style="font-size: 12px; color: #666; margin-top: 5px;">
                        <span style="color:#4CAF50;">安全区</span> | 
                        <span style="color:#F44336;">风险区(>15%)</span>
                    </div>
                    """,
                    unsafe_allow_html=True
                )
    
    def create_realtime_progress(self, current_step: str, total_steps: int, progress_percent: float):
        """
        创建实时进度指示器
        
        Args:
            current_step: 当前步骤描述
            total_steps: 总步骤数
            progress_percent: 进度百分比(0-100)
        """
        st.subheader("🔄 实时执行进度")
        
        # 进度条
        st.progress(progress_percent / 100, text=f"处理中: {progress_percent:.0f}%")
        
        # 当前步骤指示
        st.info(f"**当前步骤**: {current_step}")
        
        # 步骤计数器
        col1, col2, col3 = st.columns([1, 2, 1])
        with col2:
            st.caption(f"步骤 {int(progress_percent/100 * total_steps)} / {total_steps}")


# 全局可视化器实例
_visualizer = None

def get_visualizer() -> ExecutionVisualizer:
    """获取全局可视化器实例"""
    global _visualizer
    if _visualizer is None:
        _visualizer = ExecutionVisualizer()
    return _visualizer


if __name__ == "__main__":
    # 测试可视化功能
    print("=== 执行状态可视化模块测试 ===")
    
    visualizer = ExecutionVisualizer()
    
    # 测试数据
    test_trace = [
        "收到客户询盘",
        "参数提取完成: toyota fj40",
        "参数完整，进入正常报价流程",
        "客户查询: Apex Off-Road",
        "知识查询完成，置信度: 0.85"
    ]
    
    print("✅ 模块初始化成功")
    print(f"节点颜色配置: {len(visualizer.node_colors)} 个节点")
    print(f"路由决策配置: {len(visualizer.route_colors)} 种决策")
    
    # 测试节点执行判断
    test_node = "parameter_extraction"
    is_executed = visualizer._is_node_executed(test_node, test_trace)
    print(f"节点 '{test_node}' 执行状态: {is_executed}")
