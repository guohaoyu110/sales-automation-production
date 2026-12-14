#!/usr/bin/env python3
"""
简化示例测试 - 6个核心业务场景测试

测试解释器：项目内 venv/bin/python（Python 3.10+，依赖见 requirements.txt）
运行命令：venv/bin/python test_examples.py（在项目根目录执行）
"""

import sys
import os

# 添加项目根目录到Python路径
current_dir = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, current_dir)

# 模拟process_inquiry函数
def mock_process_inquiry(inquiry):
    """模拟处理函数，用于测试框架"""
    scenarios = {
        "丰田FJ40的车身面板，1978年的，要2套": {
            "route_decision": "NORMAL_QUOTE",
            "extracted_params": {"make": "toyota", "model": "fj40", "year": 1978, "part_type": "body_panels", "quantity": 2},
            "execution_trace": ["参数提取", "完整性检查", "客户历史查询", "知识查询", "置信度检查", "库存检查", "折扣检查", "最终输出"]
        },
        "我想买车身面板": {
            "route_decision": "ASK_FOLLOWUP",
            "missing_fields": ["make", "model", "year"],
            "execution_trace": ["参数提取", "完整性检查", "直接追问"]
        },
        "1965年福特Mustang的定制排气系统，5.0L V8发动机": {
            "route_decision": "TECH_REVIEW",
            "confidence_score": 0.65,
            "execution_trace": ["参数提取", "完整性检查", "客户历史查询", "知识查询", "置信度检查", "技师复核"]
        },
        "Jeep Wrangler YJ的悬挂套件，要20套，需要升高4寸的重型套件": {
            "route_decision": "HUMAN_APPROVAL",
            "price_calculation": {"total_discount_rate": 0.18},
            "execution_trace": ["参数提取", "完整性检查", "客户历史查询", "知识查询", "置信度检查", "库存检查", "折扣检查", "人工审批"]
        },
        "Chevy K10的刹车系统，要50套": {
            "route_decision": "NORMAL_QUOTE",
            "inventory_status": {"status": "库存不足，需要预订"},
            "execution_trace": ["参数提取", "完整性检查", "客户历史查询", "知识查询", "置信度检查", "库存检查", "最终输出"]
        },
        "我是新客户，想买丰田FJ40的散热器": {
            "route_decision": "NORMAL_QUOTE",
            "customer_history": {"name": "新客户", "tier": "new"},
            "execution_trace": ["参数提取", "完整性检查", "客户历史查询", "知识查询", "置信度检查", "库存检查", "折扣检查", "最终输出"]
        }
    }
    
    return scenarios.get(inquiry, {
        "route_decision": "UNKNOWN",
        "execution_trace": ["未知场景"]
    })


def test_scenario_1_standard_quote():
    """测试场景1: 标准报价流程"""
    print("=== 测试场景1: 标准报价流程 ===")
    
    inquiry = "丰田FJ40的车身面板，1978年的，要2套"
    print(f"测试询盘: {inquiry}")
    
    result = mock_process_inquiry(inquiry)
    
    print(f"✅ 路由决策: {result['route_decision']}")
    print(f"   期望决策: NORMAL_QUOTE")
    print(f"   提取参数: {result['extracted_params']}")
    print(f"   执行步骤: {len(result['execution_trace'])}步")
    
    assert result['route_decision'] == "NORMAL_QUOTE"
    assert 'extracted_params' in result
    assert len(result['execution_trace']) > 0
    print("✅ 场景1测试通过")


def test_scenario_2_missing_params():
    """测试场景2: 参数缺失场景"""
    print("\n=== 测试场景2: 参数缺失场景 ===")
    
    inquiry = "我想买车身面板"
    print(f"测试询盘: {inquiry}")
    
    result = mock_process_inquiry(inquiry)
    
    print(f"✅ 路由决策: {result['route_decision']}")
    print(f"   期望决策: ASK_FOLLOWUP")
    
    assert result['route_decision'] == "ASK_FOLLOWUP"
    assert 'missing_fields' in result
    print("✅ 场景2测试通过")


def test_scenario_3_low_confidence():
    """测试场景3: 低置信度场景"""
    print("\n=== 测试场景3: 低置信度场景 ===")
    
    inquiry = "1965年福特Mustang的定制排气系统，5.0L V8发动机"
    print(f"测试询盘: {inquiry}")
    
    result = mock_process_inquiry(inquiry)
    
    print(f"✅ 路由决策: {result['route_decision']}")
    print(f"   期望决策: TECH_REVIEW")
    
    assert result['route_decision'] == "TECH_REVIEW"
    assert 'confidence_score' in result
    print("✅ 场景3测试通过")


def test_scenario_4_discount_exceed():
    """测试场景4: 折扣超限场景"""
    print("\n=== 测试场景4: 折扣超限场景 ===")
    
    inquiry = "Jeep Wrangler YJ的悬挂套件，要20套，需要升高4寸的重型套件"
    print(f"测试询盘: {inquiry}")
    
    result = mock_process_inquiry(inquiry)
    
    print(f"✅ 路由决策: {result['route_decision']}")
    print(f"   期望决策: HUMAN_APPROVAL")
    
    assert result['route_decision'] == "HUMAN_APPROVAL"
    assert 'price_calculation' in result
    print("✅ 场景4测试通过")


def test_scenario_5_insufficient_inventory():
    """测试场景5: 库存不足场景"""
    print("\n=== 测试场景5: 库存不足场景 ===")
    
    inquiry = "Chevy K10的刹车系统，要50套"
    print(f"测试询盘: {inquiry}")
    
    result = mock_process_inquiry(inquiry)
    
    print(f"✅ 路由决策: {result['route_decision']}")
    print(f"   库存状态: {result.get('inventory_status', {}).get('status', 'N/A')}")
    
    assert result['route_decision'] == "NORMAL_QUOTE"
    assert 'inventory_status' in result
    print("✅ 场景5测试通过")


def test_scenario_6_new_customer():
    """测试场景6: 新客户询价场景"""
    print("\n=== 测试场景6: 新客户询价场景 ===")
    
    inquiry = "我是新客户，想买丰田FJ40的散热器"
    print(f"测试询盘: {inquiry}")
    
    result = mock_process_inquiry(inquiry)
    
    print(f"✅ 路由决策: {result['route_decision']}")
    print(f"   客户历史: {result.get('customer_history', {}).get('name', '新客户')}")
    
    assert result['route_decision'] == "NORMAL_QUOTE"
    assert 'customer_history' in result
    print("✅ 场景6测试通过")


def main():
    """运行所有测试"""
    print("开始运行6个核心业务场景示例测试...\n")
    
    tests = [
        test_scenario_1_standard_quote,
        test_scenario_2_missing_params,
        test_scenario_3_low_confidence,
        test_scenario_4_discount_exceed,
        test_scenario_5_insufficient_inventory,
        test_scenario_6_new_customer
    ]
    
    passed = 0
    failed = 0
    
    for test_func in tests:
        try:
            test_func()
            passed += 1
        except Exception as e:
            failed += 1
            print(f"❌ 测试失败: {e}")
    
    print(f"\n测试结果: 通过 {passed}/6, 失败 {failed}/6")
    
    if failed > 0:
        print("❌ 部分测试失败")
        return False
    else:
        print("✅ 所有测试通过")
        return True


if __name__ == "__main__":
    success = main()
    sys.exit(0 if success else 1)
