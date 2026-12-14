#!/bin/bash

echo "🔧 修复汽车改装零件销售Agent系统"
echo "================================="

# 1. 确保在项目目录
PROJECT_ROOT=$(pwd)
echo "项目目录: $PROJECT_ROOT"

# 2. 激活虚拟环境
if [ -d "venv" ]; then
    echo "✅ 激活虚拟环境..."
    source venv/bin/activate
else
    echo "❌ 虚拟环境不存在"
    echo "创建虚拟环境..."
    python3 -m venv venv
    source venv/bin/activate
fi

# 3. 安装所有依赖
echo "📦 安装依赖..."
pip install --upgrade pip
pip install -r requirements.txt

# 4. 验证安装
echo "🔍 验证安装..."
python -c "
import sys
import os
sys.path.insert(0, '$PROJECT_ROOT')
sys.path.insert(0, os.path.join('$PROJECT_ROOT', 'src'))

try:
    import langgraph
    print(f'✅ langgraph: 已安装 (版本: {getattr(langgraph, \"__version__\", \"unknown\")})')
except ImportError as e:
    print(f'❌ langgraph: {e}')

try:
    import streamlit
    print(f'✅ streamlit: 已安装 (版本: {streamlit.__version__})')
except ImportError as e:
    print(f'❌ streamlit: {e}')

try:
    from src.agent.graph import process_inquiry
    print('✅ Agent模块: 导入成功')
except ImportError as e:
    print(f'❌ Agent模块: {e}')
"

# 5. 启动应用
echo ""
echo "🚀 启动应用..."
echo "访问: http://localhost:8501"
echo "按 Ctrl+C 停止"
echo "================================="

streamlit run app.py
