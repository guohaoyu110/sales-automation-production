#!/usr/bin/env python3
"""
测试库存与报价工具
"""

import sys
import os

# 添加项目根目录到Python路径
current_dir = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, current_dir)

from src.tools.inventory import inventory_pricing_tool


def test_bulk_purchase_scenario():
    """测试批量采购场景"""
    print("=== 测试1: 批量采购场景（触发批量折扣） ===")
    
    # requirements 3.1：数量"超过10套"才享受批量价，所以用12套（10套不触发）
    result = inventory_pricing_tool.execute(
        part_number="BP-FJ40-78",
        quantity=12,
        loyalty_tier="new"
    )
    
    print(f"✅ 执行成功: {result.success}")
    print(f"   零件找到: {result.data.get('part_found')}")
    print(f"   库存状态: {result.data.get('inventory_check', {}).get('status')}")
    print(f"   原始价格: ${result.data.get('price_calculation', {}).get('original_price', 0):.2f}")
    print(f"   最终价格: ${result.data.get('price_calculation', {}).get('final_price', 0):.2f}")
    print(f"   批量折扣: {result.data.get('price_calculation', {}).get('bulk_discount_applied')}")
    print(f"   折扣率: {result.data.get('price_calculation', {}).get('total_discount_rate', 0)*100:.1f}%")
    print(f"   建议: {result.data.get('recommendation', 'N/A')}")
    
    # 断言
    assert result.success, "工具执行应该成功"
    assert result.data.get("part_found"), "应该找到零件"
    price_calc = result.data.get("price_calculation", {})
    assert price_calc.get("bulk_discount_applied"), "批量采购应该触发折扣"
    assert price_calc.get("total_discount_rate", 0) > 0.09, "批量折扣率应该大于9%"
    assert not price_calc.get("exceeds_margin_redline"), "标准批量折扣不应超过红线"
    
    return True


def test_tiered_pricing_scenario():
    """测试阶梯价格场景（VIP客户额外折扣）"""
    print("\n=== 测试2: 阶梯价格场景（VIP客户额外折扣） ===")
    
    # 测试VIP客户
    result_vip = inventory_pricing_tool.execute(
        part_number="EX-MUSTANG-23",
        quantity=2,
        loyalty_tier="vip"
    )
    
    # 测试新客户作为对比
    result_new = inventory_pricing_tool.execute(
        part_number="EX-MUSTANG-23",
        quantity=2,
        loyalty_tier="new"
    )
    
    print(f"✅ 执行成功（VIP）: {result_vip.success}")
    print(f"   VIP价格: ${result_vip.data.get('price_calculation', {}).get('final_price', 0):.2f}")
    print(f"   新客户价格: ${result_new.data.get('price_calculation', {}).get('final_price', 0):.2f}")
    print(f"   VIP折扣乘数: {result_vip.data.get('price_calculation', {}).get('loyalty_multiplier', 1.0)}")
    
    # 断言
    assert result_vip.success, "VIP客户查询应该成功"
    assert result_new.success, "新客户查询应该成功"
    
    vip_price = result_vip.data.get("price_calculation", {}).get("final_price", 0)
    new_price = result_new.data.get("price_calculation", {}).get("final_price", 0)
    assert vip_price < new_price, "VIP客户价格应该比新客户低"
    
    vip_multiplier = result_vip.data.get("price_calculation", {}).get("loyalty_multiplier", 1.0)
    assert vip_multiplier == 0.9, "VIP客户折扣乘数应该是0.9"
    
    return True


def test_margin_redline_scenario():
    """测试折扣红线场景"""
    print("\n=== 测试3: 折扣红线场景（折扣超限需人工审核） ===")
    
    # 使用一个折扣更大的场景：VIP客户 + 批量折扣
    result = inventory_pricing_tool.execute(
        part_number="BP-FJ40-78",
        quantity=12,  # 超过10套，享10%批量价（requirements 3.1）
        loyalty_tier="vip"  # VIP客户折扣0.9
    )
    
    print(f"✅ 执行成功: {result.success}")
    print(f"   原始价格: ${result.data.get('price_calculation', {}).get('original_price', 0):.2f}")
    print(f"   最终价格: ${result.data.get('price_calculation', {}).get('final_price', 0):.2f}")
    print(f"   总折扣率: {result.data.get('price_calculation', {}).get('total_discount_rate', 0)*100:.1f}%")
    print(f"   是否超红线: {result.data.get('price_calculation', {}).get('exceeds_margin_redline')}")
    print(f"   警告: {result.data.get('warnings', [])}")
    
    # 断言
    assert result.success, "工具执行应该成功"
    price_calc = result.data.get("price_calculation", {})
    # 批量折扣10%（>10套），VIP系数0.9
    # 总折扣 = 1 - 0.9*0.9 = 0.19 = 19%
    assert price_calc.get("total_discount_rate", 0) > 0.15, "VIP+批量折扣应该超过15%红线"
    assert price_calc.get("exceeds_margin_redline"), "折扣应该超过业务红线"
    assert len(result.data.get("warnings", [])) > 0, "应该有超红线警告"
    
    return True


def test_inventory_check_scenario():
    """测试库存查询场景"""
    print("\n=== 测试4: 库存查询场景（不同库存状态） ===")
    
    # 测试充足库存
    result1 = inventory_pricing_tool.execute(
        part_number="BP-FJ40-78",
        quantity=5
    )
    
    # 测试紧张库存 - 数量改为1（库存为1，需求为1）
    result2 = inventory_pricing_tool.execute(
        part_number="SUS-FJ40-HD",
        quantity=1
    )
    
    # 测试缺货
    result3 = inventory_pricing_tool.execute(
        part_number="BRAKE-K10-FULL",
        quantity=1
    )
    
    print(f"✅ 充足库存: {result1.data.get('inventory_check', {}).get('status')}")
    print(f"   库存量: {result1.data.get('inventory_check', {}).get('inventory_level')}")
    print(f"   建议: {result1.data.get('inventory_check', {}).get('suggestion')}")
    
    print(f"✅ 紧张库存: {result2.data.get('inventory_check', {}).get('status')}")
    print(f"   库存量: {result2.data.get('inventory_check', {}).get('inventory_level')}")
    print(f"   低库存阈值: {result2.data.get('inventory_check', {}).get('low_stock_threshold')}")
    
    print(f"✅ 缺货: {result3.data.get('inventory_check', {}).get('status')}")
    print(f"   库存量: {result3.data.get('inventory_check', {}).get('inventory_level')}")
    print(f"   交货期: {result3.data.get('inventory_check', {}).get('lead_time_days')}天")
    
    # 断言
    assert result1.data.get("inventory_check", {}).get("status") == "in_stock", "充足库存应该是in_stock"
    assert result2.data.get("inventory_check", {}).get("status") == "low_stock", "紧张库存应该是low_stock"
    assert result3.data.get("inventory_check", {}).get("status") == "out_of_stock", "缺货应该是out_of_stock"
    
    assert result2.data.get("inventory_check", {}).get("can_fulfill"), "低库存仍可满足需求"
    assert not result3.data.get("inventory_check", {}).get("can_fulfill"), "缺货无法满足需求"
    
    return True


def test_invalid_input_scenario():
    """测试无效输入场景"""
    print("\n=== 测试5: 无效输入场景 ===")
    
    # 测试无效零件编号 - 工具会成功执行，但part_found为false
    result1 = inventory_pricing_tool.execute(
        part_number="INVALID-PART",
        quantity=1
    )
    
    # 测试无效数量
    result2 = inventory_pricing_tool.execute(
        part_number="BP-FJ40-78",
        quantity=0
    )
    
    # 测试无效客户等级
    result3 = inventory_pricing_tool.execute(
        part_number="BP-FJ40-78",
        quantity=1,
        loyalty_tier="invalid_tier"
    )
    
    print(f"✅ 无效零件（工具执行成功，但未找到）: {result1.success}")
    print(f"   是否找到零件: {result1.data.get('part_found')}")
    print(f"   建议: {result1.data.get('recommendation', 'N/A')}")
    print(f"✅ 无效数量: {result2.success if result2 else 'N/A'}")
    print(f"   错误信息: {result2.error_message if result2 else 'N/A'}")
    print(f"✅ 无效客户等级: {result3.success if result3 else 'N/A'}")
    print(f"   错误信息: {result3.error_message if result3 else 'N/A'}")
    
    # 断言
    assert result1.success, "无效零件编号查询应该成功执行"
    assert not result1.data.get("part_found"), "不应该找到无效零件编号"
    assert not result2.success, "无效数量应该失败"
    assert not result3.success, "无效客户等级应该失败"
    
    return True


def test_tool_metrics():
    """测试工具指标"""
    print("\n=== 测试工具性能指标 ===")
    
    metrics = inventory_pricing_tool.get_metrics()
    
    print("📊 工具性能指标:")
    print(f"   名称: {metrics.get('name')}")
    print(f"   描述: {metrics.get('description', 'N/A')}")
    print(f"   调用次数: {metrics.get('call_count', 0)}")
    print(f"   成功率: {metrics.get('success_rate', 0):.1%}")
    print(f"   平均执行时间: {metrics.get('avg_execution_time_ms', 0):.2f}ms")
    print(f"   错误次数: {metrics.get('error_count', 0)}")
    
    return metrics.get('call_count', 0) > 0


def main():
    """主测试函数"""
    print("🧪 库存与报价工具测试")
    print("=" * 60)
    
    test_results = []
    all_passed = True
    
    try:
        # 运行测试
        test_results.append(("批量采购", test_bulk_purchase_scenario()))
        test_results.append(("阶梯价格", test_tiered_pricing_scenario()))
        test_results.append(("折扣红线", test_margin_redline_scenario()))
        test_results.append(("库存查询", test_inventory_check_scenario()))
        test_results.append(("无效输入", test_invalid_input_scenario()))
        test_results.append(("工具指标", test_tool_metrics()))
        
        # 汇总结果
        print("\n" + "=" * 60)
        print("📋 测试结果汇总:")
        
        for test_name, passed in test_results:
            status = "✅ 通过" if passed else "❌ 失败"
            print(f"   {test_name}: {status}")
            if not passed:
                all_passed = False
        
        print("\n" + "=" * 60)
        if all_passed:
            print("🎉 所有测试通过！")
            print("\n报告要点收集:")
            print("- ✅ 库存工具: 成功实现库存状态查询")
            print("- ✅ 阶梯价格: 实现批量折扣+客户等级折扣计算")
            print("- ✅ 红线检查: 自动检测折扣超限并警告")
            print("- ✅ 库存管理: 区分in_stock/low_stock/out_of_stock三种状态")
            print("- ✅ 输入验证: 完整验证零件编号、数量、客户等级")
            print("- ✅ 业务逻辑: 覆盖6个核心场景的库存与报价需求")
            print("- ✅ 数据驱动: 基于JSON配置，易于调整价格策略")
        else:
            print("⚠️  部分测试失败，请检查")
        
        return all_passed
        
    except AssertionError as e:
        print(f"\n❌ 测试断言失败: {str(e)}")
        import traceback
        traceback.print_exc()
        return False
    except Exception as e:
        print(f"\n❌ 测试执行异常: {type(e).__name__}: {str(e)}")
        import traceback
        traceback.print_exc()
        return False


if __name__ == "__main__":
    success = main()
    sys.exit(0 if success else 1)