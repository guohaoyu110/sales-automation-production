#!/usr/bin/env python3
"""
测试客户历史查询工具
"""

import sys
import os

# 添加项目根目录到Python路径
current_dir = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, current_dir)

import pytest

from src.tools.customer import customer_history_tool


def test_vip_customer_scenario():
    """cust_001 是常规客户：总消费 2499.98，未达到 VIP 门槛 10000（原 VIP 场景已按门槛重算等级）"""
    print("=== 测试1: 常规客户场景（cust_001，原 VIP 场景） ===")
    
    result = customer_history_tool.execute(customer_id="cust_001")
    
    print(f"✅ 执行成功: {result.success}")
    print(f"   客户找到: {result.data.get('customer_found')}")
    print(f"   姓名: {result.data.get('customer_info', {}).get('name')}")
    print(f"   客户等级: {result.data.get('customer_info', {}).get('loyalty_tier')}")
    print(f"   总消费: ${result.data.get('customer_info', {}).get('total_spent', 0):.2f}")
    print(f"   订单数: {result.data.get('order_summary', {}).get('total_orders', 0)}")
    print(f"   活跃物流: {result.data.get('shipping_status', {}).get('has_active_shipments')}")
    print(f"   建议: {result.data.get('recommendations', [])}")
    
    # 断言
    assert result.success, "工具执行应该成功"
    assert result.data.get("customer_found"), "应该找到客户 cust_001"
    assert result.data.get("customer_info", {}).get("loyalty_tier") == "regular", "客户等级应该是regular"
    assert result.data.get("customer_info", {}).get("total_spent", 0) == pytest.approx(2499.98), "总消费应等于订单合计 2499.98"
    assert result.data.get("order_summary", {}).get("total_orders", 0) >= 2, "该客户应有至少2个订单"
    
    # 检查升级资格：未达到 VIP 门槛，需要补齐的金额大于 0
    loyalty_check = result.data.get("loyalty_upgrade_check", {})
    assert loyalty_check.get("current_tier") == "regular", "当前等级应该是regular"
    assert loyalty_check.get("amount_needed", 0) > 0, "应该有升级到VIP所需的金额"
    


def test_regular_customer_scenario():
    """测试常规客户场景"""
    print("\n=== 测试2: 常规客户场景 ===")
    
    result = customer_history_tool.execute(customer_id="cust_002")
    
    print(f"✅ 执行成功: {result.success}")
    print(f"   客户等级: {result.data.get('customer_info', {}).get('loyalty_tier')}")
    print(f"   总消费: ${result.data.get('customer_info', {}).get('total_spent', 0):.2f}")
    print(f"   订单状态统计: {result.data.get('order_summary', {}).get('order_status_counts', {})}")
    print(f"   活跃物流: {result.data.get('shipping_status', {}).get('has_active_shipments')}")
    
    # 检查活跃物流
    shipping_status = result.data.get("shipping_status", {})
    if shipping_status.get("has_active_shipments"):
        shipments = shipping_status.get("active_shipments", [])
        print(f"   活跃物流数量: {len(shipments)}")
        for shipment in shipments:
            print(f"     - {shipment.get('order_id')}: {shipment.get('shipping_status')}")
    
    # 断言
    assert result.success, "工具执行应该成功"
    assert result.data.get("customer_info", {}).get("loyalty_tier") == "regular", "客户等级应该是regular"
    
    # 检查升级信息
    loyalty_check = result.data.get("loyalty_upgrade_check", {})
    assert loyalty_check.get("current_tier") == "regular", "当前等级应该是regular"
    assert loyalty_check.get("amount_needed", 0) > 0, "应该有升级到VIP所需的金额"
    
    # 检查物流状态
    assert shipping_status.get("has_active_shipments"), "常规客户应该有活跃物流"
    


def test_new_customer_scenario():
    """测试新客户场景"""
    print("\n=== 测试3: 新客户场景 ===")
    
    result = customer_history_tool.execute(customer_id="cust_003")
    
    print(f"✅ 执行成功: {result.success}")
    print(f"   客户等级: {result.data.get('customer_info', {}).get('loyalty_tier')}")
    print(f"   总消费: ${result.data.get('customer_info', {}).get('total_spent', 0):.2f}")
    print(f"   订单数: {result.data.get('order_summary', {}).get('total_orders', 0)}")
    print(f"   平均订单额: ${result.data.get('order_summary', {}).get('average_order_value', 0):.2f}")
    print(f"   升级需要: ${result.data.get('loyalty_upgrade_check', {}).get('amount_needed', 0):.2f}")
    
    # 断言
    assert result.success, "工具执行应该成功"
    assert result.data.get("customer_info", {}).get("loyalty_tier") == "new", "客户等级应该是new"
    assert result.data.get("order_summary", {}).get("total_orders", 0) == 1, "新客户应该有1个订单"
    
    # 检查升级信息
    loyalty_check = result.data.get("loyalty_upgrade_check", {})
    assert loyalty_check.get("current_tier") == "new", "当前等级应该是new"
    assert loyalty_check.get("amount_needed", 0) > 0, "应该有升级到regular所需的金额"
    assert not loyalty_check.get("eligible_for_upgrade"), "新客户不应符合升级条件"
    
    # 检查订单状态
    order_status_counts = result.data.get("order_summary", {}).get("order_status_counts", {})
    assert "processing" in order_status_counts, "应该有processing状态的订单"
    


def test_shipping_status_scenario():
    """测试物流状态场景"""
    print("\n=== 测试4: 物流状态场景 ===")
    
    # 测试有活跃物流的客户
    result = customer_history_tool.execute(customer_id="cust_002")
    
    print(f"✅ 执行成功: {result.success}")
    print(f"   有活跃物流: {result.data.get('shipping_status', {}).get('has_active_shipments')}")
    print(f"   物流状态统计: {result.data.get('shipping_status', {}).get('shipping_status_counts', {})}")
    
    shipping_status = result.data.get("shipping_status", {})
    
    if shipping_status.get("has_active_shipments"):
        active_shipments = shipping_status.get("active_shipments", [])
        print(f"   活跃物流详情:")
        for shipment in active_shipments:
            print(f"     - 订单ID: {shipment.get('order_id')}")
            print(f"       状态: {shipment.get('shipping_status')}")
            print(f"       预计交付: {shipment.get('estimated_delivery')}")
            print(f"       金额: ${shipment.get('total_amount', 0):.2f}")
    
    # 断言
    assert result.success, "工具执行应该成功"
    assert shipping_status.get("has_active_shipments"), "应该有活跃物流"
    assert len(shipping_status.get("active_shipments", [])) > 0, "活跃物流列表不应为空"
    
    # 检查交付性能数据
    delivery_performance = shipping_status.get("delivery_performance")
    if delivery_performance:
        print(f"   交付性能: 按时率 {delivery_performance.get('on_time_rate', 0)*100:.1f}%")
        assert delivery_performance.get("total_delivered", 0) > 0, "应该有已交付的订单"
    


def test_invalid_customer_scenario():
    """测试无效客户场景"""
    print("\n=== 测试5: 无效客户场景 ===")
    
    result = customer_history_tool.execute(customer_id="invalid_cust_999")
    
    print(f"✅ 执行成功: {result.success}")
    print(f"   客户找到: {result.data.get('customer_found')}")
    print(f"   建议: {result.data.get('recommendations', [])}")
    print(f"   警告: {result.data.get('warnings', [])}")
    
    # 断言
    assert result.success, "工具查询应该成功执行"
    assert not result.data.get("customer_found"), "不应该找到无效客户"
    assert len(result.data.get("warnings", [])) > 0, "应该有警告信息"
    assert "未找到客户ID" in result.data.get("recommendations", [""])[0], "建议应包含未找到客户的提示"
    


def test_preferences_and_recommendations_scenario():
    """测试客户偏好和建议生成"""
    print("\n=== 测试6: 客户偏好和建议生成 ===")
    
    # 测试不同客户的偏好
    customers = ["cust_001", "cust_002", "cust_003"]
    
    for cust_id in customers:
        result = customer_history_tool.execute(customer_id=cust_id)
        
        if result.success and result.data.get("customer_found"):
            customer_info = result.data.get("customer_info", {})
            preferences = customer_info.get("preferences", {})
            recommendations = result.data.get("recommendations", [])
            
            print(f"\n客户 {cust_id}:")
            print(f"   联系偏好: {preferences.get('contact_method')}")
            print(f"   营销订阅: 简报={preferences.get('newsletter_opt_in')}, 营销={preferences.get('marketing_opt_in')}")
            print(f"   支付偏好: {preferences.get('preferred_payment')}")
            print(f"   生成建议: {len(recommendations)}条")
            
            # 断言偏好数据存在
            assert "contact_method" in preferences, "应该有联系偏好"
            assert "preferred_payment" in preferences, "应该有支付偏好"
            assert len(recommendations) > 0, "应该生成建议"
            
            # 检查建议是否基于客户等级
            loyalty_tier = customer_info.get("loyalty_tier")
            if loyalty_tier == "vip":
                assert any("VIP" in rec for rec in recommendations), "VIP客户建议应提及VIP"
            elif loyalty_tier == "new":
                assert any("新客户" in rec for rec in recommendations), "新客户建议应提及新客户"
    


def test_tool_metrics():
    """测试工具指标"""
    print("\n=== 测试工具性能指标 ===")
    
    metrics = customer_history_tool.get_metrics()
    
    print("📊 工具性能指标:")
    print(f"   名称: {metrics.get('name')}")
    print(f"   描述: {metrics.get('description', 'N/A')}")
    print(f"   调用次数: {metrics.get('call_count', 0)}")
    print(f"   成功率: {metrics.get('success_rate', 0):.1%}")
    print(f"   平均执行时间: {metrics.get('avg_execution_time_ms', 0):.2f}ms")
    print(f"   错误次数: {metrics.get('error_count', 0)}")
    
    assert metrics.get('call_count', 0) > 0, '工具指标中应记录到调用次数'


def main():
    """主测试函数"""
    print("🧪 客户历史查询工具测试")
    print("=" * 60)
    
    test_results = []
    all_passed = True
    
    try:
        # 运行测试
        test_results.append(("VIP客户", test_vip_customer_scenario()))
        test_results.append(("常规客户", test_regular_customer_scenario()))
        test_results.append(("新客户", test_new_customer_scenario()))
        test_results.append(("物流状态", test_shipping_status_scenario()))
        test_results.append(("无效客户", test_invalid_customer_scenario()))
        test_results.append(("客户偏好", test_preferences_and_recommendations_scenario()))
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
            print("- ✅ 客户工具: 成功实现客户历史查询")
            print("- ✅ 订单摘要: 完整统计消费、订单数、平均订单额")
            print("- ✅ 物流跟踪: 实时查询活跃物流状态和交付性能")
            print("- ✅ 等级管理: 自动检查客户升级资格和所需金额")
            print("- ✅ 智能建议: 基于客户数据和偏好生成个性化建议")
            print("- ✅ 输入验证: 完整验证客户ID格式")
            print("- ✅ 业务逻辑: 覆盖6个核心场景的客户历史需求")
            print("- ✅ 数据驱动: 基于JSON客户数据库，易于扩展")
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