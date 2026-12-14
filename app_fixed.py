"""
Streamlit主界面 - 汽车改装零件销售业务自动化Agent系统（修复版）

修复set_page_config()必须是第一个Streamlit命令的问题。
"""

import streamlit as st
import time
from datetime import datetime
import sys
import os

# 设置页面配置 - 必须是第一个Streamlit命令
st.set_page_config(
    page_title="销售自动化Agent演示",
    page_icon="🚗",
    layout="wide",
    initial_sidebar_state="expanded"
)

# --- 路径处理（在set_page_config之后）---
current_dir = os.path.dirname(os.path.abspath(__file__))
project_root = current_dir

# 添加项目路径
paths_to_add = [
    project_root,
    os.path.join(project_root, 'src'),
    os.path.join(project_root, 'src/agent'),
]

for path in paths_to_add:
    if os.path.exists(path) and path not in sys.path:
        sys.path.insert(0, path)

# 现在可以显示信息了
with st.container():
    st.write(f"🌐 **项目根目录**: `{project_root}`")
    st.write(f"📁 **Python路径配置完成**")

# --- 增强的模块导入 ---
AGENT_AVAILABLE = False
import_error_details = []

try:
    # 1. 首先尝试导入langgraph
    import langgraph
    st.success(f"✅ **langgraph导入成功** (版本: {getattr(langgraph, '__version__', 'unknown')})")
except ImportError as e:
    import_error_details.append(f"❌ langgraph导入失败: {str(e)}")
    st.error(f"""
    ### 🚨 关键依赖缺失: langgraph
    
    错误: `{str(e)}`
    
    **解决方案**:
    1. **激活虚拟环境**: `source venv/bin/activate`
    2. **安装依赖**: `pip install -r requirements.txt`
    3. **检查安装**: `pip show langgraph`
    """)
    
    # 显示诊断命令
    with st.expander("🔧 诊断命令", expanded=True):
        st.code(f"""
cd {project_root}
source venv/bin/activate
pip install langgraph==0.0.38
python -c "import langgraph; print('langgraph导入成功')"
""", language="bash")
    
    st.stop()

# 2. 尝试导入项目模块
modules_to_import = [
    ("src.agent.graph", "process_inquiry"),
    ("src.agent.visualization", "get_visualizer"),
    ("src.agent.output_display", "get_display"),
    ("src.agent.state", "RouteDecision"),
]

imported_modules = {}

for module_path, module_name in modules_to_import:
    try:
        # 尝试不同导入方式
        import_stmt = f"from {module_path} import {module_name}"
        exec(import_stmt)
        imported_modules[module_name] = eval(module_name)
        st.success(f"✅ **{module_path}** 导入成功")
    except ImportError as e:
        import_error_details.append(f"❌ {module_path} 导入失败: {str(e)}")
        st.warning(f"⚠️  {module_path} 导入失败: `{str(e)[:100]}`")

# 检查是否所有必需模块都已导入
required_modules = ["process_inquiry"]
missing_modules = [m for m in required_modules if m not in imported_modules]

if not missing_modules:
    AGENT_AVAILABLE = True
    process_inquiry = imported_modules["process_inquiry"]
    get_visualizer = imported_modules.get("get_visualizer", lambda: None)
    get_display = imported_modules.get("get_display", lambda: None)
    RouteDecision = imported_modules.get("RouteDecision", type("RouteDecision", (), {
        "NORMAL_QUOTE": "NORMAL_QUOTE",
        "ASK_FOLLOWUP": "ASK_FOLLOWUP", 
        "TECH_REVIEW": "TECH_REVIEW",
        "HUMAN_APPROVAL": "HUMAN_APPROVAL"
    }))
    
    st.success("🎉 **Agent系统准备就绪**")
else:
    st.error(f"""
    ### ❌ Agent系统初始化失败
    
    缺失模块: `{missing_modules}`
    
    **请检查**:
    1. 虚拟环境是否激活
    2. 项目文件结构是否正确
    3. Python路径配置
    """)
    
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
    "场景3: 低置信度": {
        "description": "零件匹配置信度低，需要技师复核",
        "inquiry": "1965年福特Mustang的定制排气系统，5.0L V8发动机",
        "expected_result": "转技师复核流程"
    },
    "场景4: 折扣超限": {
        "description": "总折扣超过15%红线，需要人工审批",
        "inquiry": "Jeep Wrangler YJ的悬挂套件，要20套，需要升高4寸的重型套件",
        "expected_result": "转人工审批流程"
    },
    "场景5: 库存不足": {
        "description": "库存检查失败或库存不足",
        "inquiry": "Chevy K10的刹车系统，要50套",
        "expected_result": "库存状态检查，提供替代建议"
    },
    "场景6: 新客户询价": {
        "description": "新客户首次询价，无历史记录",
        "inquiry": "我是新客户，想买丰田FJ40的散热器",
        "expected_result": "按新客户处理，提供标准报价"
    }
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

def clear_history():
    """清除执行历史"""
    st.session_state.execution_history = []
    st.session_state.current_result = None

# 主界面
st.title("🚗 汽车改装零件销售业务自动化Agent系统")
st.markdown("---")

# 侧边栏
with st.sidebar:
    st.header("📋 业务场景选择")
    
    for scenario_key, scenario_info in SCENARIOS.items():
        if st.button(
            scenario_key,
            key=f"btn_{scenario_key}",
            disabled=not AGENT_AVAILABLE or st.session_state.is_processing,
            help=scenario_info["description"]
        ):
            run_scenario(scenario_key, scenario_info["inquiry"])
    
    st.markdown("---")
    st.header("🔍 自定义测试")
    custom_inquiry = st.text_area("输入您的询盘:", placeholder="例如：丰田FJ40的车身面板，1978年的，要2套", height=100)
    
    if st.button("运行自定义测试", disabled=not AGENT_AVAILABLE or st.session_state.is_processing):
        if custom_inquiry.strip():
            run_scenario("自定义测试", custom_inquiry.strip())
        else:
            st.warning("请输入询盘内容")
    
    st.markdown("---")
    st.header("⚙️ 系统控制")
    
    col1, col2 = st.columns(2)
    with col1:
        if st.button("🔄 清除历史", on_click=clear_history):
            pass
    with col2:
        if st.button("ℹ️ 系统信息"):
            st.info(f"Agent状态: {'✅ 可用' if AGENT_AVAILABLE else '❌ 不可用'}")
    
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
                if route == RouteDecision.NORMAL_QUOTE:
                    st.success(f"**路由决策**: ✅ 正常报价")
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
                    # 简化显示
                    st.markdown("### 业务输出")
                    st.markdown(result["result"].get("final_output", "无输出内容"))
            except:
                # 备用显示
                st.markdown("### 业务输出")
                st.markdown(result["result"].get("final_output", "无输出内容"))
        
        else:
            st.info("🎯 业务输出展示区域")
            st.markdown("处理完成后，这里将显示生成的报价单、追问话术或审批工单。")

# 页脚
st.markdown("---")
st.caption(f"🚗 汽车改装零件销售自动化 | 🕐 {datetime.now().strftime('%Y-%m-%d %H:%M:%S')} | Agent状态: {'✅ 正常' if AGENT_AVAILABLE else '❌ 异常'}")

# 如果Agent不可用，显示诊断工具
if not AGENT_AVAILABLE:
    st.markdown("---")
    st.header("🔧 诊断与修复工具")
    
    with st.expander("运行诊断脚本", expanded=True):
        st.code(f"""
cd {project_root}
source venv/bin/activate
python -c "import langgraph; print('langgraph: OK')"
python -c "from src.agent.graph import process_inquiry; print('graph module: OK')"
""", language="bash")
