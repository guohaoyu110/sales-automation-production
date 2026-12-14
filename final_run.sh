#!/bin/bash

echo "🚗 汽车改装零件销售Agent系统 - 最终启动方案"
echo "=========================================="

# 停止之前的进程
echo "🛑 停止之前的进程..."
pkill -f "streamlit run app.py" 2>/dev/null || true

# 1. 激活虚拟环境
if [ -f "venv/bin/activate" ]; then
    source venv/bin/activate
    echo "✅ 虚拟环境已激活"
else
    echo "❌ 虚拟环境不存在"
    echo "创建虚拟环境: python3 -m venv venv"
    python3 -m venv venv
    source venv/bin/activate
fi

# 2. 修复numpy版本问题
echo "🔧 修复依赖版本..."
pip install --upgrade pip
pip install numpy==2.0.0  # 更新numpy到2.0.0

# 3. 检查并安装缺失依赖
echo "📦 检查核心依赖..."
python -c "
import sys
try:
    import numpy
    print(f'✅ numpy: {numpy.__version__}')
except ImportError:
    print('❌ numpy: 缺失')

try:
    import streamlit
    print(f'✅ streamlit: {streamlit.__version__}')
except ImportError:
    print('❌ streamlit: 缺失')

try:
    import langgraph
    print(f'✅ langgraph: {getattr(langgraph, \"__version__\", \"已安装\")}')
except ImportError:
    print('❌ langgraph: 缺失')

try:
    sys.path.insert(0, '.')
    sys.path.insert(0, './src')
    from src.agent.graph import process_inquiry
    print('✅ Agent模块: 正常')
except Exception as e:
    print(f'❌ Agent模块: {e}')
"

# 4. 启动应用
echo ""
echo "🚀 启动应用..."
echo "🌐 请访问: http://localhost:8501"
echo "🛑 按 Ctrl+C 停止"
echo "=" * 50

streamlit run app.py --server.port=8501 --server.address=0.0.0.0
