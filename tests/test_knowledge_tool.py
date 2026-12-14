#!/usr/bin/env python3
"""
测试知识库查询工具 - 修复版

测试解释器：项目内 venv/bin/python（Python 3.10+，依赖见 requirements.txt，Pydantic 2.5.0）
运行命令：venv/bin/python test_knowledge_tool_fixed.py（在项目根目录执行）

每个 test_* 函数使用 assert 断言。任一断言失败时 main() 返回 False，进程以非零退出码结束。
"""

import sys
import os

# 添加项目根目录到Python路径
current_dir = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, current_dir)

from src.tools.knowledge import knowledge_tool
from src.agent.state import VehicleParams


def test_standard_scenario():
    """测试标准场景"""
    print("=== 测试1: 标准适配场景（Toyota FJ40 车身面板） ===")
    
    vehicle = VehicleParams(
        make="toyota",
        model="fj40",
        year=1978,
        part_type="body_panels",
        quantity=2
    )
    
    result = knowledge_tool.execute(vehicle=vehicle)
    
    print(f"✅ 执行成功: {result.success}")
    print(f"   是否找到兼容数据: {result.data.get('found', False)}")
    
    confidence = result.data.get('confidence')
    if confidence is not None:
        print(f"   置信度分数: {confidence:.2f}")
    else:
        print(f"   置信度分数: N/A")
    
    print(f"   零件编号: {result.data.get('part_number', 'N/A')}")
    print(f"   车辆名称: {result.data.get('vehicle_name', 'N/A')}")
    print(f"   安装前置条件: {result.data.get('prerequisites_count', 0)}个")
    
    if result.data.get('installation_prerequisites'):
        for i, prereq in enumerate(result.data['installation_prerequisites'], 1):
            print(f"     {i}. {prereq}")
    
    print(f"   建议: {result.data.get('suggestion', 'N/A')}")
    print(f"   执行时间: {result.execution_time_ms:.2f}ms")
    
    assert result.success, f"工具执行失败: {result.error_message}"
    assert result.data.get('found', False), "未找到兼容数据"


def test_part_not_found():
    """测试零件未找到场景"""
    print("\n=== 测试2: 零件未找到场景 ===")
    
    vehicle = VehicleParams(
        make="unknown_brand",
        model="unknown_model",
        year=2020,
        part_type="body_panels",
        quantity=1
    )
    
    result = knowledge_tool.execute(vehicle=vehicle)
    
    print(f"✅ 执行成功: {result.success}")
    print(f"   是否找到兼容数据: {result.data.get('found', False)}")
    
    confidence = result.data.get('confidence')
    if confidence is not None:
        print(f"   置信度分数: {confidence:.2f}")
    else:
        print(f"   置信度分数: N/A")
    
    print(f"   建议: {result.data.get('suggestion', 'N/A')}")
    print(f"   执行时间: {result.execution_time_ms:.2f}ms")
    
    assert result.success, f"工具执行失败: {result.error_message}"
    assert not result.data.get('found', True), "不应找到兼容数据"


def test_confidence_scoring():
    """测试置信度评分场景"""
    print("\n=== 测试3: 置信度评分场景 ===")
    
    vehicle = VehicleParams(
        make="toyota",
        model="fj40",
        year=1975,
        part_type="body_panels",
        quantity=1
    )
    
    result = knowledge_tool.execute(vehicle=vehicle)
    
    print(f"✅ 执行成功: {result.success}")
    print(f"   是否找到兼容数据: {result.data.get('found', False)}")
    
    confidence = result.data.get('confidence')
    if confidence is not None:
        print(f"   置信度分数: {confidence:.2f}")
        if confidence > 0:
            print(f"   ✅ 置信度分数有效")
        else:
            print(f"   ⚠️  置信度分数为0")
    else:
        print(f"   置信度分数: N/A")
    
    print(f"   执行时间: {result.execution_time_ms:.2f}ms")
    
    assert result.success, f"工具执行失败: {result.error_message}"


def test_installation_prerequisites():
    """测试安装前置条件场景"""
    print("\n=== 测试4: 安装前置条件场景 ===")
    
    vehicle = VehicleParams(
        make="toyota",
        model="fj40",
        year=1978,
        part_type="body_panels",
        quantity=1
    )
    
    result = knowledge_tool.execute(vehicle=vehicle)
    
    print(f"✅ 执行成功: {result.success}")
    print(f"   是否找到兼容数据: {result.data.get('found', False)}")
    
    prerequisites = result.data.get('installation_prerequisites', [])
    print(f"   安装前置条件数量: {len(prerequisites)}")
    
    for i, prereq in enumerate(prerequisites, 1):
        print(f"     {i}. {prereq}")
    
    print(f"   执行时间: {result.execution_time_ms:.2f}ms")
    
    assert result.success, f"工具执行失败: {result.error_message}"
    if prerequisites:
        print(f"   ✅ 有安装前置条件")
    else:
        print(f"   ℹ️  无安装前置条件")


def test_multiple_vehicles():
    """测试多车辆匹配场景"""
    print("\n=== 测试5: 多车辆匹配场景 ===")
    
    test_cases = [
        {
            "make": "toyota",
            "model": "fj40",
            "year": 1978,
            "part_type": "body_panels"
        },
        {
            "make": "ford",
            "model": "mustang",
            "year": 2020,
            "part_type": "exhaust"
        },
        {
            "make": "jeep",
            "model": "wrangler",
            "year": 2018,
            "part_type": "suspension"
        }
    ]
    
    for i, test_case in enumerate(test_cases, 1):
        vehicle = VehicleParams(
            make=test_case["make"],
            model=test_case["model"],
            year=test_case["year"],
            part_type=test_case["part_type"],
            quantity=1
        )
        
        result = knowledge_tool.execute(vehicle=vehicle)
        
        print(f"\n   子测试 {i}: {test_case['make'].upper()} {test_case['model'].upper()} {test_case['year']}")
        print(f"     执行成功: {result.success}")
        print(f"     是否找到: {result.data.get('found', False)}")
        
        confidence = result.data.get('confidence')
        if confidence is not None:
            print(f"     置信度: {confidence:.2f}")
        
        assert result.success, f"子测试{i}失败: {result.error_message}"
    
    print(f"\n✅ 所有子测试完成")


def test_performance():
    """测试性能"""
    print("\n=== 测试6: 性能测试 ===")
    
    import time
    
    test_cases = [
        VehicleParams(make="toyota", model="fj40", year=1978, part_type="body_panels", quantity=1),
        VehicleParams(make="ford", model="mustang", year=2020, part_type="exhaust", quantity=1),
        VehicleParams(make="jeep", model="wrangler", year=2018, part_type="suspension", quantity=1),
        VehicleParams(make="chevrolet", model="k10", year=1975, part_type="brakes", quantity=1),
        VehicleParams(make="dodge", model="charger", year=1972, part_type="body_kit", quantity=1)
    ]
    
    total_time = 0
    min_time = float('inf')
    max_time = 0
    
    for i, vehicle in enumerate(test_cases, 1):
        start_time = time.time()
        result = knowledge_tool.execute(vehicle=vehicle)
        end_time = time.time()
        
        execution_time = end_time - start_time
        total_time += execution_time
        
        if execution_time < min_time:
            min_time = execution_time
        if execution_time > max_time:
            max_time = execution_time
        
        print(f"   测试{i}: {vehicle.make.upper()} {vehicle.model.upper()} - {execution_time:.3f}秒")
        
        assert result.success, f"性能测试{i}失败: {result.error_message}"
    
    avg_time = total_time / len(test_cases)
    
    print(f"\n   ⏱️  性能统计:")
    print(f"     平均执行时间: {avg_time:.3f}秒")
    print(f"     最短执行时间: {min_time:.3f}秒")
    print(f"     最长执行时间: {max_time:.3f}秒")
    print(f"     总执行时间: {total_time:.3f}秒")
    
    assert avg_time < 0.5, f"平均执行时间过长: {avg_time:.3f}秒 > 0.5秒"
    print(f"   ✅ 性能测试通过")


def main():
    """主函数"""
    print("🧪 知识库查询工具测试")
    print("="*60)
    
    test_functions = [
        test_standard_scenario,
        test_part_not_found,
        test_confidence_scoring,
        test_installation_prerequisites,
        test_multiple_vehicles,
        test_performance
    ]
    
    passed = 0
    failed = 0
    
    for test_func in test_functions:
        try:
            test_func()
            passed += 1
        except AssertionError as e:
            failed += 1
            print(f"\n❌ 测试失败: {e}")
        except Exception as e:
            failed += 1
            print(f"\n💥 测试异常: {type(e).__name__}: {e}")
    
    print("\n" + "="*60)
    print("📊 测试总结:")
    print(f"   通过测试: {passed}")
    print(f"   失败测试: {failed}")
    print(f"   总测试数: {passed + failed}")
    print(f"   通过率: {passed/(passed+failed)*100:.1f}%")
    
    if failed == 0:
        print("\n✅ 所有测试通过")
        return True
    else:
        print("\n❌ 部分测试失败")
        return False


if __name__ == "__main__":
    success = main()
    sys.exit(0 if success else 1)
