"""
销售询盘自动化 Streamlit 界面。

左侧选择业务场景或输入询盘，中间显示节点流转和评测报告，右侧显示业务输出
（报价单、追问单、技师工单、审批单），人工审批和技师复核也在右侧完成。
"""

import json
import os
import sys
import time
from datetime import datetime

import streamlit as st

st.set_page_config(
    page_title="销售自动化Agent演示",
    page_icon="🚗",
    layout="wide",
    initial_sidebar_state="expanded",
)

PROJECT_ROOT = os.path.dirname(os.path.abspath(__file__))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

try:
    from src.agent.graph import process_inquiry
    from src.agent.output_display import get_display, render_agent_panel, render_run_path
    from src.agent.state import RouteDecision
    from src.agent.visualization import get_visualizer
    from src.utils.config_manager import get_config
    from src.utils.key_config import missing_key_message
except ImportError as exc:
    st.error(f"依赖缺失，请先执行 `pip install -r requirements.txt`。详细信息：{exc}")
    st.stop()

# 定义6个核心业务场景的测试用例
SCENARIOS = {
    "场景1: 标准报价": {
        "description": "参数完整、置信度合格、折扣合格的正常报价流程",
        "inquiry": "丰田FJ40的车身面板，1978年的，要2套",
        "expected_result": "生成标准报价单"
    },
    "场景2: 参数缺失": {
        "description": "缺少关键车辆信息，需要追问",
        "inquiry": "我想买车身面板",
        "expected_result": "生成追问话术，询问品牌、型号等信息"
    },
    # 场景3-6与 requirements.md 的验收标准一一对应
    "场景3: 批量采购折扣审批": {
        "description": "超过10套享10%批量价；客户再要额外折扣使总折扣超过15%毛利红线，转销售经理审批",
        "inquiry": "丰田FJ40车身面板，1978年的，要20套。量比较大，能不能在批量价基础上再额外给8%的折扣？",
        "expected_result": "触发毛利红线，已转销售经理审批，并展示系统建议价与客户期望价的差额"
    },
    "场景4: 非标改装兼容性": {
        "description": "LS3 V8换装的Land Cruiser查询标准散热器，知识库置信度低于70%，转资深技师复核",
        "inquiry": "我的丰田Land Cruiser FJ60（1985年）已经换装了LS3 V8发动机，想买一个标准散热器，能直接装上吗？",
        "expected_result": "不做自动兼容性承诺，生成含车辆背景和改装描述的技师复核工单"
    },
    "场景5: 多SKU组合与安装前置条件": {
        "description": "刹车改装套件+4寸升高套件，检索安装规则，推荐必买关联配件并提示前置条件",
        "inquiry": "1995年的Jeep Wrangler YJ，想同时买刹车改装套件和4寸升高套件，各1套",
        "expected_result": "报价单包含必买关联配件（加长刹车油管、传动轴）并醒目提示安装前置条件"
    },
    "场景6: 老客户复购": {
        "description": "按客户编号B204查询历史订单和物流，按老客户专属价生成快速复购报价",
        "inquiry": "我是老客户B204，想按上次的订单再订一批，另外帮我查一下上一单的物流到哪了",
        "expected_result": "历史采购摘要 + 上一单物流单号和运输状态 + VIP价复购报价单"
    }
}

# 演示用的完整询盘（用于参数缺失场景的自动填充）
DEMO_COMPLETE_INQUIRIES = {
    "场景2补全演示": "丰田FJ40的车身面板，1978年的，要2套",
    "场景2补全演示2": "福特Mustang的排气系统，5.0L V8发动机，要1套",
    "场景2补全演示3": "Jeep Wrangler的悬挂套件，2020年的，要升高2寸的套件"
}

# 初始化session state
if 'execution_history' not in st.session_state:
    st.session_state.execution_history = []
if 'current_result' not in st.session_state:
    st.session_state.current_result = None
if 'is_processing' not in st.session_state:
    st.session_state.is_processing = False

def run_scenario(scenario_key, inquiry_text):
    """运行指定场景的测试"""
    st.session_state.is_processing = True
    st.session_state.current_result = None
    
    try:
        start_time = time.time()
        result = process_inquiry(inquiry_text)
        processing_time = time.time() - start_time
        result["processing_time"] = processing_time
        
        st.session_state.current_result = {
            "scenario": scenario_key,
            "inquiry": inquiry_text,
            "result": result,
            "processing_time": processing_time,
            "timestamp": datetime.now().strftime("%H:%M:%S")
        }
        
        st.session_state.execution_history.append(st.session_state.current_result)
        if len(st.session_state.execution_history) > 10:
            st.session_state.execution_history = st.session_state.execution_history[-10:]
            
    except Exception as e:
        st.session_state.current_result = {
            "scenario": scenario_key,
            "inquiry": inquiry_text,
            "error": str(e),
            "timestamp": datetime.now().strftime("%H:%M:%S")
        }
    finally:
        st.session_state.is_processing = False

def run_demo_complete_inquiry(scenario_key):
    """运行演示用的完整询盘"""
    if scenario_key in DEMO_COMPLETE_INQUIRIES:
        inquiry_text = DEMO_COMPLETE_INQUIRIES[scenario_key]
        run_scenario(scenario_key, inquiry_text)
        return True
    return False

EVAL_REPORT_PATH = os.path.join(PROJECT_ROOT, "eval", "eval_report.json")

def show_eval_report():
    """侧边栏：离线评测报告（由 eval_agent.py 真实运行Agent生成）"""
    with st.expander("📊 查看离线评测报告 (Eval Set)", expanded=False):
        if not os.path.exists(EVAL_REPORT_PATH):
            st.info("暂无评测报告。在项目目录运行 `python eval_agent.py` 生成。")
            return
        with open(EVAL_REPORT_PATH, encoding="utf-8") as f:
            report = json.load(f)
        n = report["total"]
        st.markdown(f"**{n} 条典型询盘回归测试**（真实运行Agent，{report['generated_at']}）")
        st.metric("路由准确率", f"{report['route_accuracy']:.1%}", help="目标 ≥90%")
        st.caption(f"{report['route_correct']}/{n} 条路由与需求文档的期望一致")
        st.metric("Schema 解析成功率", f"{report['schema_success_rate']:.1%}", help="目标 100%")
        st.caption(f"{report['schema_ok']}/{n} 条成功提取为结构化参数")
        st.metric("平均处理耗时", f"{report['avg_seconds']:.2f}s", help="目标 <10秒")
        st.caption(f"最长 {report['max_seconds']:.2f}s")
        route_names = {"normal_quote": "报价", "ask_followup": "追问", "tech_review": "技师复核", "human_approval": "经理审批"}
        lines = [
            f"{'✅' if c['route_correct'] else '❌'} #{c['id']} {c['category']}：{route_names.get(c['actual'], c['actual'])}"
            for c in report["cases"]
        ]
        st.markdown("  \n".join(lines))

def clear_history():
    """清除执行历史"""
    st.session_state.execution_history = []
    st.session_state.current_result = None

# 主界面
st.title("🚗 汽车改装零件销售业务自动化Agent系统")
st.markdown("---")

# 未配置 DeepSeek 密钥时在页面顶部提示。流程照常运行：参数提取退回规则，模型不被调用（任务 10.2）
key_message = missing_key_message(get_config().llm.api_key)
if key_message:
    st.warning(key_message)

# 侧边栏
with st.sidebar:
    st.header("📋 业务场景选择")
    
    for scenario_key, scenario_info in SCENARIOS.items():
        if st.button(
            scenario_key,
            key=f"btn_{scenario_key}",
            disabled=st.session_state.is_processing,
            help=scenario_info["description"]
        ):
            run_scenario(scenario_key, scenario_info["inquiry"])
    
    st.markdown("---")
    st.header("🔍 自定义测试")
    custom_inquiry = st.text_area("输入您的询盘:", placeholder="例如：丰田FJ40的车身面板，1978年的，要2套", height=100)
    
    if st.button("运行自定义测试", disabled=st.session_state.is_processing):
        if custom_inquiry.strip():
            run_scenario("自定义测试", custom_inquiry.strip())
        else:
            st.warning("请输入询盘内容")

    show_eval_report()
    
    st.markdown("---")
    st.header("⚙️ 系统控制")
    
    st.button("🔄 清除历史", on_click=clear_history)
    
    # 演示控制
    st.markdown("---")
    st.header("🎮 演示控制")
    
    st.info("**参数缺失场景演示**:")
    demo_col1, demo_col2 = st.columns(2)
    with demo_col1:
        if st.button("🚀 运行参数缺失场景", key="demo_missing_params"):
            run_scenario("场景2: 参数缺失", SCENARIOS["场景2: 参数缺失"]["inquiry"])
            st.rerun()
    with demo_col2:
        if st.button("✨ 自动填充完整询盘", key="demo_auto_fill"):
            if run_demo_complete_inquiry("场景2补全演示"):
                st.rerun()
    
    st.caption("体验从'参数缺失'到'完整报价'的全流程")
    
    if st.session_state.execution_history:
        st.markdown("---")
        st.header("📊 历史摘要")
        for i, history in enumerate(st.session_state.execution_history[-5:]):
            scenario_name = history["scenario"]
            time_str = history["timestamp"]
            if "error" in history:
                st.caption(f"❌ {scenario_name} - {time_str}")
            else:
                route = history["result"]["route_decision"]
                proc_time = f"{history['processing_time']:.2f}s"
                st.caption(f"✅ {scenario_name} - {route} - {proc_time} - {time_str}")

# 主内容
if st.session_state.is_processing:
    col1, col2, col3 = st.columns([1,2,1])
    with col2:
        st.info("⏳ 正在处理中...")
        st.progress(0.5)
else:
    col1, col2 = st.columns([1, 1], gap="large")
    
    # 左侧栏
    with col1:
        st.header("📈 执行状态可视化")
        
        if st.session_state.current_result:
            result = st.session_state.current_result
            
            if "error" in result:
                st.error(f"❌ 处理失败: {result['error']}")
            else:
                render_run_path(result["result"])
                if result["result"].get("agent_output") is not None:
                    render_agent_panel(result["result"]["agent_output"])
                try:
                    visualizer = get_visualizer()
                    if visualizer:
                        with st.expander("🔄 节点流转图", expanded=True):
                            execution_trace = result["result"]["execution_trace"]
                            visualizer.create_node_flow_chart(execution_trace)
                        
                        route_decision = result["result"]["route_decision"]
                        visualizer.create_route_decision_card(route_decision)
                        
                        visualizer.create_performance_metrics(result["result"])
                except:
                    pass
                
                # 总是显示基本结果
                route = result["result"]["route_decision"]
                review = result["result"].get("review_record") or {}
                if review:
                    who = "销售经理审批" if review.get("type") == "manager" else "技师复核"
                    st.info(f"**人工节点**: 👤 {review.get('reviewer', '')}已完成{who}，系统已继续处理并生成最终输出")
                if route == RouteDecision.NORMAL_QUOTE:
                    st.success(f"**路由决策**: ✅ 正常报价{'（人工审批/复核后）' if review else ''}")
                elif route == RouteDecision.ASK_FOLLOWUP:
                    st.warning(f"**路由决策**: ❓ 需要追问")
                elif route == RouteDecision.TECH_REVIEW:
                    st.warning(f"**路由决策**: 🔧 需要技师复核")
                elif route == RouteDecision.HUMAN_APPROVAL:
                    st.error(f"**路由决策**: 👥 需要人工审批")
                
                st.info(f"**处理时间**: {result.get('processing_time', 0):.2f}秒")
                
                with st.expander("📋 执行轨迹", expanded=False):
                    for i, step in enumerate(result["result"]["execution_trace"], 1):
                        st.markdown(f"{i}. {step}")
        
        else:
            st.info("👈 请从左侧选择业务场景开始测试")
    
    # 右侧栏
    with col2:
        st.header("📄 专业业务输出展示")
        
        if st.session_state.current_result and "error" not in st.session_state.current_result:
            result = st.session_state.current_result
            
            try:
                display = get_display()
                if display:
                    display.display_business_output(result["result"], result["inquiry"])
                else:
                    st.markdown("### 业务输出")
                    st.markdown(result["result"].get("final_output", "无输出内容"))
            except Exception as e:
                # 不在这里再显示一遍 final_output：上面可能已经显示过，重复显示就会出现两份一样的内容
                st.warning(f"⚠️ 部分输出展示失败: {e}")

            # 参数缺失场景的演示交互功能（放在try外面，无论上面是否出错都显示且只显示一次）
            if (result["result"].get("route_decision") == RouteDecision.ASK_FOLLOWUP
                    and result["scenario"] == "场景2: 参数缺失"):
                st.markdown("---")
                st.markdown("### 🎮 演示交互功能")
                st.warning("⚠️ **演示说明**: 这是演示版，为了让您体验完整流程，可以自动填充缺失信息。")

                col_a, col_b = st.columns(2)
                with col_a:
                    if st.button("🚀 自动填充并继续处理", key="auto_fill_btn"):
                        if run_demo_complete_inquiry("场景2补全演示"):
                            st.rerun()
                with col_b:
                    st.info(f"**将填充为**: `{DEMO_COMPLETE_INQUIRIES['场景2补全演示']}`")

                st.markdown(
                    "**演示流程**:\n"
                    "1. 点击上方按钮自动填充缺失信息\n"
                    "2. 系统将重新处理完整的询盘\n"
                    "3. 显示完整的报价单和价格计算\n"
                    "4. 体验从\"参数缺失\"到\"完整报价\"的全流程"
                )

        else:
            st.info("🎯 业务输出展示区域")
            st.markdown("处理完成后，这里将显示生成的报价单、追问话术或审批工单。")

# 页脚
st.markdown("---")
st.caption(f"🚗 汽车改装零件销售自动化 | 🕐 {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
