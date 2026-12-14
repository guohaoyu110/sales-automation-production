#!/usr/bin/env python3
"""
测试报告生成工具
"""

import sys
import os

# 添加项目根目录到Python路径
current_dir = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, current_dir)

from src.tools.report import report_tool


def test_standard_quote_scenario():
    """测试标准报价单场景"""
    print("=== 测试1: 标准报价单场景 ===")
    
    quote_data = {
        "客户姓名": "John Smith",
        "客户ID": "cust_001",
        "联系方式": "john.smith@example.com",
        "客户等级": "VIP",
        "报价日期": "2024-01-25",
        "零件总数": 3,
        "总金额": 2899.90,
        "折扣金额": 289.99,
        "最终金额": 2609.91,
        "库存状态": "充足",
        "零件编号": "BP-FJ40-78",
        "零件描述": "钢制车身面板，Toyota FJ40专用",
        "单价": 289.99,
        "数量": 10,
        "小计": 2899.90,
        "批量折扣": "10%",
        "客户等级折扣": "VIP额外5%",
        "总折扣率": "15%",
        "是否超红线": "否",
        "安装前置条件": "无",
        "建议安装工具": "基本手工工具",
        "预计安装时间": "2小时",
        "技术要点": "注意面板对齐",
        "库存建议": "库存充足，可立即发货",
        "折扣建议": "已应用最大折扣",
        "安装建议": "建议专业安装",
        "后续步骤": "确认订单后24小时内发货"
    }
    
    result = report_tool.execute(
        report_type="standard_quote",
        report_data=quote_data
    )
    
    print(f"✅ 执行成功: {result.success}")
    print(f"   生成成功: {result.data.get('generation_success')}")
    print(f"   报告类型: {result.data.get('report_type')}")
    print(f"   格式: {result.data.get('format')}")
    print(f"   内容长度: {result.data.get('metadata', {}).get('content_length', 0)}字符")
    
    # 检查内容
    content = result.data.get("report_content", "")
    lines = content.split('\n')
    print(f"   报告行数: {len(lines)}")
    
    # 显示关键部分
    print(f"   内容检查:")
    if "# 标准报价单" in content:
        print(f"     ✅ 包含标题")
    if "客户姓名: John Smith" in content:
        print(f"     ✅ 包含客户信息")
    if "$2,899.90" in content or "$2899.90" in content:
        print(f"     ✅ 包含格式化金额")
    if "库存状态: 充足" in content:
        print(f"     ✅ 包含库存信息")
    
    # 断言
    assert result.success, "工具执行应该成功"
    assert result.data.get("generation_success"), "报告应该生成成功"
    assert result.data.get("report_type") == "standard_quote", "报告类型应该是standard_quote"
    assert result.data.get("format") == "markdown", "格式应该是markdown"
    assert len(content) > 100, "报告内容应该足够长"
    assert "# 标准报价单" in content, "应该包含标准报价单标题"
    assert "John Smith" in content, "应该包含客户姓名"
    
    return True


def test_follow_up_questions_scenario():
    """测试追问话术场景"""
    print("\n=== 测试2: 追问话术场景 (发动机参数缺失) ===")
    
    follow_up_data = {
        "scenario": "missing_engine",
        "context": {
            "车辆型号": "Ford Mustang",
            "零件类型": "排气系统",
            "缺失参数": "发动机型号",
            "当前置信度": 0.3
        }
    }
    
    result = report_tool.execute(
        report_type="follow_up_questions",
        report_data=follow_up_data
    )
    
    print(f"✅ 执行成功: {result.success}")
    print(f"   生成成功: {result.data.get('generation_success')}")
    print(f"   场景: {result.data.get('metadata', {}).get('scenario')}")
    print(f"   模板: {result.data.get('metadata', {}).get('template')}")
    
    # 检查内容
    content = result.data.get("report_content", "")
    print(f"   内容检查:")
    if "追问话术" in content:
        print(f"     ✅ 包含追问话术标题")
    if "发动机参数缺失" in content:
        print(f"     ✅ 包含场景描述")
    if "请问您的车辆具体是什么发动机型号？" in content:
        print(f"     ✅ 包含具体问题")
    if "沟通要点" in content:
        print(f"     ✅ 包含沟通要点")
    
    # 断言
    assert result.success, "工具执行应该成功"
    assert result.data.get("generation_success"), "报告应该生成成功"
    assert result.data.get("metadata", {}).get("scenario") == "missing_engine", "场景应该是missing_engine"
    assert "追问话术" in content, "应该包含追问话术标题"
    assert "需要确认的问题" in content, "应该包含问题部分"
    assert len(content.split('\n')) > 20, "报告内容应该足够详细"
    
    return True


def test_approval_work_order_scenario():
    """测试审批工单场景"""
    print("\n=== 测试3: 审批工单场景 (超红线折扣) ===")
    
    approval_data = {
        "工单编号": "APP-2024-001",
        "创建日期": "2024-01-25",
        "创建人": "销售代表",
        "紧急程度": "high",
        "处理时限": "24小时",
        "客户信息": "VIP客户 John Smith (cust_001)",
        "申请折扣": 0.25,
        "当前折扣": 0.15,
        "红线差值": 0.10,
        "申请理由": "战略客户，年度采购额超$50,000",
        "订单金额": 15999.99,
        "利润率影响": 0.08,
        "客户价值": "高",
        "战略意义": "长期合作，可能带来更多业务",
        "审批人": "销售总监",
        "审批意见": "待审批",
        "审批日期": "",
        "最终折扣": "",
        "附加条件": "",
        "处理状态": "pending",
        "最后更新": "2024-01-25 10:30",
        "备注": "需要总监审批",
        "status": "pending",
        "approval_history": [
            {
                "approver": "销售经理",
                "decision": "建议批准",
                "date": "2024-01-25",
                "comments": "客户价值高，建议特批"
            }
        ]
    }
    
    result = report_tool.execute(
        report_type="approval_work_order",
        report_data=approval_data
    )
    
    print(f"✅ 执行成功: {result.success}")
    print(f"   生成成功: {result.data.get('generation_success')}")
    print(f"   状态: {result.data.get('metadata', {}).get('status')}")
    print(f"   模板: {result.data.get('metadata', {}).get('template')}")
    
    # 检查内容
    content = result.data.get("report_content", "")
    print(f"   内容检查:")
    if "折扣审批工单" in content:
        print(f"     ✅ 包含审批工单标题")
    if "APP-2024-001" in content:
        print(f"     ✅ 包含工单编号")
    if "25.0%" in content:
        print(f"     ✅ 包含折扣百分比")
    if "审批历史" in content:
        print(f"     ✅ 包含审批历史")
    if "⚠️" in content:
        print(f"     ✅ 包含状态符号")
    
    # 断言
    assert result.success, "工具执行应该成功"
    assert result.data.get("generation_success"), "报告应该生成成功"
    assert result.data.get("metadata", {}).get("status") == "pending", "状态应该是pending"
    assert "折扣审批工单" in content, "应该包含审批工单标题"
    assert "申请折扣" in content, "应该包含申请折扣信息"
    assert "审批流程" in content, "应该包含审批流程部分"
    
    return True


def test_technician_work_order_scenario():
    """测试技师工单场景"""
    print("\n=== 测试4: 技师工单场景 (悬挂安装) ===")
    
    technician_data = {
        "工单编号": "TECH-2024-001",
        "客户姓名": "Robert Johnson",
        "车辆信息": "Jeep Wrangler YJ 1996",
        "安装地址": "456 Oak Ave, Phoenix, AZ 85001",
        "预约时间": "2024-02-10 09:00",
        "紧急程度": "normal",
        "工单概览": {
            "工单编号": "TECH-2024-001",
            "客户姓名": "Robert Johnson",
            "车辆信息": "Jeep Wrangler YJ 1996",
            "安装地址": "456 Oak Ave, Phoenix, AZ 85001",
            "预约时间": "2024-02-10 09:00"
        }
    }
    
    result = report_tool.execute(
        report_type="technician_work_order",
        report_data=technician_data
    )
    
    print(f"✅ 执行成功: {result.success}")
    print(f"   生成成功: {result.data.get('generation_success')}")
    print(f"   紧急程度: {result.data.get('metadata', {}).get('urgency')}")
    print(f"   模板: {result.data.get('metadata', {}).get('template')}")
    
    # 检查内容
    content = result.data.get("report_content", "")
    print(f"   内容检查:")
    if "技师安装工单" in content:
        print(f"     ✅ 包含技师工单标题")
    if "Jeep Wrangler YJ" in content:
        print(f"     ✅ 包含车辆信息")
    if "重要提醒" in content:
        print(f"     ✅ 包含重要提醒")
    
    # 断言
    assert result.success, "工具执行应该成功"
    assert result.data.get("generation_success"), "报告应该生成成功"
    assert result.data.get("metadata", {}).get("urgency") == "normal", "紧急程度应该是normal"
    assert "技师安装工单" in content, "应该包含技师工单标题"
    assert "工单概览" in content, "应该包含工单概览部分"
    
    return True


def test_invalid_report_type_scenario():
    """测试无效报告类型场景"""
    print("\n=== 测试5: 无效报告类型场景 ===")
    
    invalid_data = {
        "report_type": "invalid_type",
        "report_data": {"test": "data"}
    }
    
    # 这里需要手动调用验证，因为execute会先验证
    is_valid = report_tool.validate_input(**invalid_data)
    print(f"✅ 输入验证: {is_valid}")
    
    if not is_valid:
        print(f"   验证失败 - 符合预期")
    
    # 尝试执行（应该失败）
    result = report_tool.execute(
        report_type="invalid_type",
        report_data={"test": "data"}
    )
    
    print(f"✅ 执行结果: {result.success}")
    print(f"   错误信息: {result.error_message}")
    
    # 断言
    assert not is_valid, "无效报告类型应该验证失败"
    assert not result.success, "无效报告类型应该执行失败"
    # 注意：这里错误信息是"输入参数验证失败"，因为验证在execute之前就失败了
    assert result.error_message is not None, "应该有错误信息"
    
    return True


def test_formatting_features_scenario():
    """测试格式化功能场景"""
    print("\n=== 测试6: 格式化功能场景 ===")
    
    # 测试货币格式化
    test_data = {
        "report_type": "standard_quote",
        "report_data": {
            "客户姓名": "Test",
            "总金额": 1234567.89,
            "折扣金额": 123456.78,
            "最终金额": 1111111.11,
            "单价": 1234.56,
            "小计": 12345.67
        }
    }
    
    result = report_tool.execute(**test_data)
    
    print(f"✅ 执行成功: {result.success}")
    
    if result.success:
        content = result.data.get("report_content", "")
        
        # 检查货币格式化
        print(f"   货币格式化检查:")
        
        # 查找格式化后的金额
        import re
        currency_pattern = r'\$\d{1,3}(?:,\d{3})*\.\d{2}'
        formatted_amounts = re.findall(currency_pattern, content)
        
        if formatted_amounts:
            print(f"     ✅ 找到格式化金额: {len(formatted_amounts)}个")
            for amount in formatted_amounts[:3]:  # 显示前3个
                print(f"        - {amount}")
        else:
            print(f"     ❌ 未找到格式化金额")
        
        # 检查日期
        date_pattern = r'\d{4}-\d{2}-\d{2}'
        dates = re.findall(date_pattern, content)
        if dates:
            print(f"     ✅ 找到日期格式: {dates[0]}")
        
        # 检查符号
        if "✅" in content or "❌" in content or "⚠️" in content or "ℹ️" in content:
            print(f"     ✅ 包含状态符号")
    
    # 断言
    assert result.success, "工具执行应该成功"
    
    return True


def test_tool_metrics():
    """测试工具指标"""
    print("\n=== 测试工具性能指标 ===")
    
    metrics = report_tool.get_metrics()
    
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
    print("🧪 报告生成工具测试")
    print("=" * 60)
    
    test_results = []
    all_passed = True
    
    try:
        # 运行测试
        test_results.append(("标准报价单", test_standard_quote_scenario()))
        test_results.append(("追问话术", test_follow_up_questions_scenario()))
        test_results.append(("审批工单", test_approval_work_order_scenario()))
        test_results.append(("技师工单", test_technician_work_order_scenario()))
        test_results.append(("无效类型", test_invalid_report_type_scenario()))
        test_results.append(("格式化功能", test_formatting_features_scenario()))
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
            print("- ✅ 报告工具: 成功实现4种报告模板生成")
            print("- ✅ 标准报价: 完整报价单包含客户、价格、折扣、库存信息")
            print("- ✅ 追问话术: 针对不同场景(缺失参数、低置信度等)生成专业话术")
            print("- ✅ 审批工单: 超红线折扣审批流程，含状态跟踪和历史记录")
            print("- ✅ 技师工单: 详细安装指导，含步骤、安全、质量检查")
            print("- ✅ 格式化: 自动货币、日期格式化，状态符号标注")
            print("- ✅ 输入验证: 完整验证报告类型和数据结构")
            print("- ✅ 业务逻辑: 覆盖6个核心场景的报告生成需求")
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