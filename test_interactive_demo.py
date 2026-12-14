#!/usr/bin/env python3
"""
测试参数缺失场景的交互演示功能
"""

import sys
import os

# 添加路径
project_root = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, project_root)
sys.path.insert(0, os.path.join(project_root, 'src'))

print("🔍 测试参数缺失场景交互演示功能")
print("=" * 60)

try:
    from src.agent.graph import process_inquiry
    
    # 1. 测试参数缺失场景
    print("📋 测试1: 参数缺失场景")
    print("询盘: '我想买车身面板'")
    
    result1 = process_inquiry("我想买车身面板")
    print(f"✅ 处理完成")
    print(f"路由决策: {result1['route_decision']}")
    print(f"输出内容前100字符: {result1['final_output'][:100]}...")
    
    # 检查是否是ASK_FOLLOWUP
    if result1['route_decision'] == 'ask_followup':
        print("✅ 正确触发了追问逻辑")
    else:
        print("⚠️  路由决策不是ASK_FOLLOWUP")
    
    print()
    
    # 2. 测试自动填充后的完整场景
    print("📋 测试2: 自动填充后的完整场景")
    print("询盘: '丰田FJ40的车身面板，1978年的，要2套'")
    
    result2 = process_inquiry("丰田FJ40的车身面板，1978年的，要2套")
    print(f"✅ 处理完成")
    print(f"路由决策: {result2['route_decision']}")
    
    # 检查价格信息是否显示
    output2 = result2['final_output']
    if '价格计算' in output2 or '￥' in output2 or '$' in output2 or '单价' in output2:
        print("✅ 报价单包含价格信息")
    else:
        print("⚠️  报价单可能缺少价格信息")
        
    # 检查库存信息
    if '库存状态' in output2 or '库存' in output2:
        print("✅ 报价单包含库存信息")
    else:
        print("⚠️  报价单可能缺少库存信息")
    
    print()
    print("🎉 交互演示功能测试完成")
    print()
    print("💡 演示流程:")
    print("  1. 访问 http://localhost:8502")
    print("  2. 点击'场景2: 参数缺失'")
    print("  3. 查看追问话术")
    print("  4. 点击'自动填充并继续处理'按钮")
    print("  5. 查看完整报价单（包含价格信息）")
    
except ImportError as e:
    print(f"❌ 导入失败: {e}")
    print("请确保已安装所有依赖: pip install -r requirements.txt")
except Exception as e:
    print(f"❌ 测试失败: {e}")
