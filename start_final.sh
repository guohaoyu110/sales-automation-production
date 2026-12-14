#!/bin/bash

echo "🚗 汽车改装零件销售Agent系统 - 最终启动"
echo "======================================"

# 停止之前的streamlit进程
echo "🛑 清理之前的进程..."
pkill -f "streamlit run app.py" 2>/dev/null || true

# 1. 激活虚拟环境
if [ -f "venv/bin/activate" ]; then
    source venv/bin/activate
    echo "✅ 虚拟环境已激活"
else
    echo "❌ 虚拟环境不存在"
    echo "创建虚拟环境..."
    python3 -m venv venv
    source venv/bin/activate
fi

# 2. 检查关键依赖
echo "🔍 检查关键依赖..."
python -c "
import sys
try:
    import langgraph
    print(f'✅ langgraph: {langgraph.__version__ if hasattr(langgraph, \"__version__\") else \"已安装\"}')
except ImportError as e:
    print(f'❌ langgraph: 未安装 ({e})')
    print('安装命令: pip install langgraph==0.0.38')

try:
    import streamlit
    print(f'✅ streamlit: {streamlit.__version__}')
except ImportError as e:
    print(f'❌ streamlit: 未安装 ({e})')
    print('安装命令: pip install streamlit==1.28.0')

# 检查项目模块
sys.path.insert(0, '.')
sys.path.insert(0, './src')
try:
    from src.agent.graph import process_inquiry
    print('✅ Agent核心模块: 可导入')
except ImportError as e:
    print(f'❌ Agent核心模块: 导入失败 ({e})')
"

# 3. 启动应用
echo ""
echo "🚀 启动应用..."
echo "🌐 请访问: http://localhost:8501"
echo "🛑 按 Ctrl+C 停止应用"
echo "======================================"

streamlit run app.py --server.port=8501
