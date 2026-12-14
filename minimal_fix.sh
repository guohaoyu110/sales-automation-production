#!/bin/bash

echo "🔧 最小化修复 - 只解决streamlit缺失问题"

# 1. 确保使用虚拟环境
if [ -f "venv/bin/activate" ]; then
    source venv/bin/activate
    echo "✅ 虚拟环境已激活"
else
    echo "❌ 虚拟环境不存在，请先运行: python3 -m venv venv"
    exit 1
fi

# 2. 检查streamlit是否安装
if python -c "import streamlit" 2>/dev/null; then
    echo "✅ streamlit已安装"
else
    echo "⚠️  streamlit未安装，正在安装..."
    pip install streamlit
fi

# 3. 检查langgraph
if python -c "import langgraph" 2>/dev/null; then
    echo "✅ langgraph已安装"
else
    echo "❌ langgraph未安装，这是必需依赖"
    echo "请运行: pip install langgraph==0.0.38"
    exit 1
fi

# 4. 启动应用
echo ""
echo "🚀 启动汽车改装零件销售Agent系统"
echo "访问: http://localhost:8501"
echo "按 Ctrl+C 停止"
echo "=" * 40

streamlit run app.py
