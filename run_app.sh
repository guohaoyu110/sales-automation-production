#!/bin/bash

# 运行汽车改装零件销售业务自动化Agent系统
# 此脚本确保在虚拟环境中运行Streamlit应用

echo "🚗 启动汽车改装零件销售业务自动化Agent系统"
echo "========================================="

# 检查是否在虚拟环境中
if [ -z "$VIRTUAL_ENV" ]; then
    echo "⚠️  未检测到虚拟环境，尝试激活..."
    
    # 检查虚拟环境是否存在
    if [ -d "venv" ]; then
        echo "✅ 发现虚拟环境: venv/"
        source venv/bin/activate
        echo "✅ 虚拟环境已激活"
    else
        echo "❌ 未找到虚拟环境目录 'venv/'"
        echo "请先创建虚拟环境: python3 -m venv venv"
        echo "并安装依赖: pip install -r requirements.txt"
        exit 1
    fi
else
    echo "✅ 当前已在虚拟环境中"
fi

# 检查依赖
echo "📦 检查依赖..."
python -c "import langgraph" 2>/dev/null
if [ $? -ne 0 ]; then
    echo "⚠️  langgraph未安装，尝试安装..."
    pip install -r requirements.txt
fi

# 检查Python路径和模块
echo "🔍 检查模块导入..."
python -c "
import sys, os
project_root = os.getcwd()
sys.path.insert(0, project_root)
sys.path.insert(0, os.path.join(project_root, 'src'))

try:
    from src.agent.graph import process_inquiry
    print('✅ graph模块导入成功')
except ImportError as e:
    print(f'❌ graph模块导入失败: {e}')
    print('尝试备用导入路径...')
    try:
        from agent.graph import process_inquiry
        print('✅ 备用路径导入成功')
    except ImportError as e2:
        print(f'❌ 备用路径导入失败: {e2}')

try:
    import langgraph
    print(f'✅ langgraph版本: {langgraph.__version__ if hasattr(langgraph, \"__version__\") else \"unknown\"}')
except ImportError as e:
    print(f'❌ langgraph导入失败: {e}')
"

# 启动Streamlit应用
echo "🚀 启动Streamlit应用..."
echo "访问地址: http://localhost:8501"
echo "按 Ctrl+C 停止应用"
echo "========================================="

# 运行Streamlit
streamlit run app.py
