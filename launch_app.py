#!/usr/bin/env python3
"""
汽车改装零件销售业务自动化Agent系统 - 启动器
这个脚本确保在正确的虚拟环境中启动应用
"""

import os
import sys
import subprocess
import platform

def check_virtual_environment():
    """检查虚拟环境状态"""
    print("🔍 检查虚拟环境...")
    
    # 检查是否在虚拟环境中
    if hasattr(sys, 'real_prefix') or (hasattr(sys, 'base_prefix') and sys.base_prefix != sys.prefix):
        print(f"✅ 当前在虚拟环境中: {sys.prefix}")
        return True
    else:
        print("⚠️  未在虚拟环境中运行")
        return False

def activate_venv():
    """激活虚拟环境"""
    venv_path = os.path.join(os.path.dirname(__file__), 'venv')
    
    if not os.path.exists(venv_path):
        print(f"❌ 虚拟环境不存在: {venv_path}")
        print("请先创建虚拟环境: python3 -m venv venv")
        return False
    
    print(f"✅ 发现虚拟环境: {venv_path}")
    
    # 获取当前操作系统的激活脚本路径
    if platform.system() == "Windows":
        activate_script = os.path.join(venv_path, 'Scripts', 'activate')
    else:
        activate_script = os.path.join(venv_path, 'bin', 'activate')
    
    if not os.path.exists(activate_script):
        print(f"❌ 激活脚本不存在: {activate_script}")
        return False
    
    return True

def check_dependencies():
    """检查依赖包"""
    print("📦 检查依赖包...")
    
    try:
        # 尝试导入关键依赖
        import langgraph
        print(f"✅ langgraph: {langgraph.__version__ if hasattr(langgraph, '__version__') else '已安装'}")
        
        import streamlit
        print(f"✅ streamlit: {streamlit.__version__}")
        
        import pydantic
        print(f"✅ pydantic: {pydantic.__version__}")
        
        return True
        
    except ImportError as e:
        print(f"❌ 依赖导入失败: {e}")
        return False

def install_dependencies():
    """安装依赖包"""
    print("📦 安装依赖包...")
    
    requirements_file = os.path.join(os.path.dirname(__file__), 'requirements.txt')
    if not os.path.exists(requirements_file):
        print(f"❌ 依赖文件不存在: {requirements_file}")
        return False
    
    try:
        result = subprocess.run(
            [sys.executable, "-m", "pip", "install", "-r", requirements_file],
            capture_output=True,
            text=True
        )
        
        if result.returncode == 0:
            print("✅ 依赖安装成功")
            return True
        else:
            print(f"❌ 依赖安装失败: {result.stderr}")
            return False
            
    except Exception as e:
        print(f"❌ 安装过程出错: {e}")
        return False

def launch_streamlit():
    """启动Streamlit应用"""
    print("🚀 启动Streamlit应用...")
    
    app_file = os.path.join(os.path.dirname(__file__), 'app.py')
    if not os.path.exists(app_file):
        print(f"❌ 应用文件不存在: {app_file}")
        return False
    
    try:
        # 启动Streamlit
        print("🌐 请访问: http://localhost:8501")
        print("🛑 按 Ctrl+C 停止应用")
        print("=" * 50)
        
        subprocess.run([sys.executable, "-m", "streamlit", "run", app_file])
        return True
        
    except KeyboardInterrupt:
        print("\n👋 应用已停止")
        return True
    except Exception as e:
        print(f"❌ 启动失败: {e}")
        return False

def main():
    """主函数"""
    print("=" * 60)
    print("🚗 汽车改装零件销售业务自动化Agent系统")
    print("=" * 60)
    
    # 检查虚拟环境
    if not check_virtual_environment():
        if not activate_venv():
            print("⚠️  建议在虚拟环境中运行:")
            print(f"   source venv/bin/activate")
            print(f"   或者直接运行: ./run_app.sh")
    
    # 检查依赖
    if not check_dependencies():
        print("⚠️  尝试安装依赖...")
        if not install_dependencies():
            print("❌ 依赖安装失败，请手动运行:")
            print(f"   pip install -r requirements.txt")
            return
    
    # 检查项目模块
    print("🔧 检查项目模块...")
    try:
        # 添加项目路径
        project_root = os.path.dirname(__file__)
        sys.path.insert(0, project_root)
        sys.path.insert(0, os.path.join(project_root, 'src'))
        
        from src.agent.graph import process_inquiry
        print("✅ Agent模块导入成功")
        
    except ImportError as e:
        print(f"⚠️  项目模块导入警告: {e}")
        print("   部分功能可能受限，但界面仍可显示")
    
    # 启动应用
    print("\n🎬 开始演示...")
    launch_streamlit()

if __name__ == "__main__":
    main()
