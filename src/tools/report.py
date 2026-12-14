"""
报告生成工具
生成标准报价单、追问话术、审批工单和技师工单
"""

import json
import os
from typing import Dict, Any, List, Optional
from datetime import datetime
from src.tools.base import BaseTool, ToolResult, tool_registry


class ReportTool(BaseTool):
    """报告生成工具"""
    
    def __init__(self, data_path: str = None):
        super().__init__(
            name="report_generation",
            description="生成标准报价单、追问话术、审批工单和技师工单"
        )
        self.data_path = data_path or os.path.join(
            os.path.dirname(os.path.dirname(os.path.dirname(__file__))),
            "mock_data",
            "installation_rules.json"
        )
        self._data = None
    
    def _load_data(self):
        """加载报告模板数据"""
        # 文件修改后自动重新加载：应用进程长期运行（本地或Streamlit Cloud），
        # 只在首次加载会导致改了 mock_data 也一直显示旧数据
        try:
            mtime = os.path.getmtime(self.data_path)
        except OSError:
            mtime = None
        if self._data is not None and mtime == getattr(self, "_data_mtime", None):
            return
        self._data_mtime = mtime
        
        try:
            with open(self.data_path, 'r', encoding='utf-8') as f:
                all_data = json.load(f)
            
            self._data = all_data
            
        except FileNotFoundError:
            self._data = {}
            print(f"⚠️  报告模板文件未找到: {self.data_path}")
        except json.JSONDecodeError as e:
            self._data = {}
            print(f"⚠️  报告模板文件格式错误: {e}")
    
    def _format_currency(self, amount: float) -> str:
        """格式化货币金额"""
        formatting = self._data.get("formatting_rules", {}).get("currency", {
            "symbol": "$",
            "decimal_places": 2,
            "thousands_separator": ","
        })
        
        symbol = formatting.get("symbol", "$")
        decimal_places = formatting.get("decimal_places", 2)
        
        # 格式化为带千位分隔符的字符串
        format_str = f",.{decimal_places}f"
        formatted = format(amount, format_str)
        
        return f"{symbol}{formatted}"
    
    def _format_date(self, date_str: str = None) -> str:
        """格式化日期"""
        if date_str is None:
            date_str = datetime.now().isoformat()[:10]  # YYYY-MM-DD
        
        # 简单日期格式化，实际应该使用datetime解析
        formatting = self._data.get("formatting_rules", {}).get("date", {
            "format": "YYYY-MM-DD"
        })
        
        date_format = formatting.get("format", "YYYY-MM-DD")
        
        # 简化处理：如果date_str已经是YYYY-MM-DD格式，直接返回
        if len(date_str) >= 10 and date_str[4] == '-' and date_str[7] == '-':
            return date_str[:10]
        
        # 否则返回当前日期
        return datetime.now().strftime("%Y-%m-%d")
    
    def _generate_standard_quote(self, quote_data: Dict[str, Any]) -> str:
        """生成标准报价单"""
        template = self._data.get("templates", {}).get("standard_quote", {})
        sections = template.get("sections", [])
        footer = template.get("footer", "")
        
        report_lines = []
        report_lines.append("# 标准报价单")
        report_lines.append("")
        
        for section in sections:
            section_name = section.get("name", "")
            fields = section.get("fields", [])
            
            report_lines.append(f"## {section_name}")
            
            for field in fields:
                value = quote_data.get(field, "")
                if value is not None and value != "":
                    if field in ["总金额", "折扣金额", "最终金额", "单价", "小计"] and isinstance(value, (int, float)):
                        value = self._format_currency(float(value))
                    report_lines.append(f"- **{field}**: {value}")
            
            report_lines.append("")
        
        if footer:
            report_lines.append(f"*{footer}*")
        
        return "\n".join(report_lines)
    
    def _generate_follow_up_questions(self, scenario: str, context: Dict[str, Any]) -> str:
        """生成追问话术"""
        template = self._data.get("templates", {}).get("follow_up_questions", {})
        scenarios = template.get("scenarios", [])
        
        target_scenario = None
        for s in scenarios:
            if s.get("scenario") == scenario:
                target_scenario = s
                break
        
        if not target_scenario:
            return f"未找到场景 '{scenario}' 的追问话术模板"
        
        description = target_scenario.get("description", "")
        questions = target_scenario.get("questions", [])
        suggestions = target_scenario.get("suggestions", [])
        
        report_lines = []
        report_lines.append(f"# 追问话术 - {description}")
        report_lines.append("")
        
        # 添加上下文信息
        if context:
            report_lines.append("## 当前情况")
            for key, value in context.items():
                report_lines.append(f"- {key}: {value}")
            report_lines.append("")
        
        report_lines.append("## 需要确认的问题")
        for i, question in enumerate(questions, 1):
            report_lines.append(f"{i}. {question}")
        
        report_lines.append("")
        report_lines.append("## 建议话术")
        for i, suggestion in enumerate(suggestions, 1):
            report_lines.append(f"{i}. {suggestion}")
        
        report_lines.append("")
        report_lines.append("## 沟通要点")
        report_lines.append("- 态度友好，表达愿意帮助的态度")
        report_lines.append("- 清晰说明为什么需要这些信息")
        report_lines.append("- 提供多种获取信息的途径")
        report_lines.append("- 承诺信息保密")
        
        return "\n".join(report_lines)
    
    def _generate_approval_work_order(self, approval_data: Dict[str, Any]) -> str:
        """生成审批工单"""
        template = self._data.get("templates", {}).get("approval_work_order", {})
        sections = template.get("sections", [])
        statuses = template.get("statuses", ["pending", "approved", "rejected", "needs_revision"])
        
        report_lines = []
        report_lines.append("# 折扣审批工单")
        report_lines.append("")
        
        # 添加工单状态
        status = approval_data.get("status", "pending")
        status_symbol = "⚠️" if status == "pending" else "✅" if status == "approved" else "❌"
        report_lines.append(f"**状态**: {status_symbol} {status}")
        report_lines.append("")
        
        for section in sections:
            section_name = section.get("name", "")
            fields = section.get("fields", [])
            
            report_lines.append(f"## {section_name}")
            
            for field in fields:
                value = approval_data.get(field, "")
                if value is not None and value != "":
                    # 特殊字段格式化
                    if field in ["订单金额", "红线差值", "最终折扣", "利润率影响"] and isinstance(value, (int, float)):
                        if field == "利润率影响":
                            value = f"{value*100:.1f}%"
                        else:
                            value = self._format_currency(float(value))
                    elif field in ["申请折扣", "当前折扣"] and isinstance(value, (int, float)):
                        value = f"{value*100:.1f}%"
                    
                    report_lines.append(f"- **{field}**: {value}")
            
            report_lines.append("")
        
        # 添加审批历史
        approval_history = approval_data.get("approval_history", [])
        if approval_history:
            report_lines.append("## 审批历史")
            for i, record in enumerate(approval_history, 1):
                approver = record.get("approver", "")
                decision = record.get("decision", "")
                date = record.get("date", "")
                comments = record.get("comments", "")
                
                report_lines.append(f"### 审批记录 #{i}")
                report_lines.append(f"- **审批人**: {approver}")
                report_lines.append(f"- **决定**: {decision}")
                report_lines.append(f"- **日期**: {date}")
                if comments:
                    report_lines.append(f"- **意见**: {comments}")
                report_lines.append("")
        
        return "\n".join(report_lines)
    
    def _generate_technician_work_order(self, work_order_data: Dict[str, Any]) -> str:
        """生成技师工单"""
        template = self._data.get("templates", {}).get("technician_work_order", {})
        sections = template.get("sections", [])
        
        report_lines = []
        report_lines.append("# 技师安装工单")
        report_lines.append("")
        
        # 添加紧急程度指示
        urgency = work_order_data.get("紧急程度", "normal")
        if urgency == "high":
            report_lines.append("⚠️ **紧急工单** - 需要优先处理")
        elif urgency == "low":
            report_lines.append("ℹ️ **普通工单** - 按计划处理")
        report_lines.append("")
        
        for section in sections:
            section_name = section.get("name", "")
            fields = section.get("fields", [])
            
            report_lines.append(f"## {section_name}")
            
            section_data = work_order_data.get(section_name, {})
            
            for field in fields:
                value = section_data.get(field) or work_order_data.get(field, "")
                if value is not None and value != "":
                    # 特殊字段格式化
                    if field in ["检查状态", "检查结果"]:
                        status_symbol = "✅" if value in ["合格", "通过", "完成"] else "❌" if value in ["不合格", "失败"] else "⚠️"
                        report_lines.append(f"- **{field}**: {status_symbol} {value}")
                    elif field in ["预计时间", "安装时间"] and isinstance(value, (int, float)):
                        report_lines.append(f"- **{field}**: {value} 小时")
                    else:
                        report_lines.append(f"- **{field}**: {value}")
            
            report_lines.append("")
        
        # 添加安装提示
        installation_tips = work_order_data.get("installation_tips", [])
        if installation_tips:
            report_lines.append("## 安装提示")
            for tip in installation_tips:
                report_lines.append(f"- {tip}")
            report_lines.append("")
        
        # 添加免责声明
        report_lines.append("## 重要提醒")
        report_lines.append("- 安装前请仔细阅读安全要求")
        report_lines.append("- 使用适当的个人防护装备")
        report_lines.append("- 如遇问题，立即停止并联系技术支持")
        report_lines.append("- 安装完成后进行完整质量检查")
        
        return "\n".join(report_lines)
    
    def _execute(self, report_type: str, report_data: Dict[str, Any]) -> ToolResult:
        """执行报告生成"""
        self._load_data()
        
        # 初始化结果结构
        result_data = {
            "report_type": report_type,
            "generation_success": False,
            "report_content": "",
            "format": "markdown",
            "metadata": {},
            "warnings": []
        }
        
        try:
            report_content = ""
            
            if report_type == "standard_quote":
                report_content = self._generate_standard_quote(report_data)
                result_data["metadata"]["template"] = "标准报价单模板"
                
            elif report_type == "follow_up_questions":
                scenario = report_data.get("scenario", "")
                context = report_data.get("context", {})
                report_content = self._generate_follow_up_questions(scenario, context)
                result_data["metadata"]["scenario"] = scenario
                result_data["metadata"]["template"] = "追问话术模板"
                
            elif report_type == "approval_work_order":
                report_content = self._generate_approval_work_order(report_data)
                result_data["metadata"]["template"] = "审批工单模板"
                result_data["metadata"]["status"] = report_data.get("status", "pending")
                
            elif report_type == "technician_work_order":
                report_content = self._generate_technician_work_order(report_data)
                result_data["metadata"]["template"] = "技师工单模板"
                result_data["metadata"]["urgency"] = report_data.get("紧急程度", "normal")
                
            else:
                result_data["warnings"].append(f"未知的报告类型: {report_type}")
                result_data["report_content"] = f"错误: 不支持的报告类型 '{report_type}'"
                return ToolResult.error_result(f"不支持的报告类型: {report_type}", result_data)
            
            result_data["generation_success"] = True
            result_data["report_content"] = report_content
            result_data["metadata"]["generated_at"] = datetime.now().isoformat()
            result_data["metadata"]["content_length"] = len(report_content)
            
            return ToolResult.success_result(result_data)
            
        except Exception as e:
            result_data["warnings"].append(f"报告生成异常: {str(e)}")
            return ToolResult.error_result(f"报告生成失败: {str(e)}", result_data)
    
    def validate_input(self, **kwargs) -> bool:
        """验证输入参数"""
        required_params = ["report_type", "report_data"]
        for param in required_params:
            if param not in kwargs:
                return False
        
        report_type = kwargs["report_type"]
        report_data = kwargs["report_data"]
        
        # 验证报告类型
        valid_types = ["standard_quote", "follow_up_questions", "approval_work_order", "technician_work_order"]
        if report_type not in valid_types:
            return False
        
        # 验证报告数据
        if not isinstance(report_data, dict):
            return False
        
        # 对于追问话术，需要scenario字段
        if report_type == "follow_up_questions" and "scenario" not in report_data:
            return False
        
        return True
    
    def get_schema(self) -> Dict[str, Any]:
        """获取工具Schema"""
        base_schema = super().get_schema()
        base_schema["input_schema"] = {
            "type": "object",
            "properties": {
                "report_type": {
                    "type": "string",
                    "description": "报告类型",
                    "enum": ["standard_quote", "follow_up_questions", "approval_work_order", "technician_work_order"]
                },
                "report_data": {
                    "type": "object",
                    "description": "报告数据，根据报告类型不同而不同"
                }
            },
            "required": ["report_type", "report_data"]
        }
        return base_schema


# 注册工具
report_tool = ReportTool()
tool_registry.register(report_tool)


if __name__ == "__main__":
    # 测试报告生成工具
    print("=== 报告生成工具测试 ===")
    
    # 测试用例1：标准报价单
    print("\n1. 测试标准报价单:")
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
    
    result1 = report_tool.execute(
        report_type="standard_quote",
        report_data=quote_data
    )
    
    if result1.success:
        data1 = result1.data
        print(f"   生成成功: {data1.get('generation_success')}")
        print(f"   报告类型: {data1.get('report_type')}")
        print(f"   格式: {data1.get('format')}")
        print(f"   内容长度: {data1.get('metadata', {}).get('content_length', 0)}字符")
        
        # 显示部分内容
        content = data1.get("report_content", "")
        lines = content.split('\n')[:10]
        print(f"   内容预览 (前10行):")
        for line in lines:
            print(f"     {line}")
    else:
        print(f"   执行失败: {result1.error_message}")
    
    # 测试用例2：追问话术
    print("\n2. 测试追问话术 (发动机参数缺失):")
    follow_up_data = {
        "scenario": "missing_engine",
        "context": {
            "车辆型号": "Ford Mustang",
            "零件类型": "排气系统",
            "缺失参数": "发动机型号",
            "当前置信度": 0.3
        }
    }
    
    result2 = report_tool.execute(
        report_type="follow_up_questions",
        report_data=follow_up_data
    )
    
    if result2.success:
        data2 = result2.data
        print(f"   生成成功: {data2.get('generation_success')}")
        print(f"   场景: {data2.get('metadata', {}).get('scenario')}")
        
        content = data2.get("report_content", "")
        lines = content.split('\n')[:8]
        print(f"   内容预览 (前8行):")
        for line in lines:
            print(f"     {line}")
    
    # 测试用例3：审批工单
    print("\n3. 测试审批工单:")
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
        "approval_history": []
    }
    
    result3 = report_tool.execute(
        report_type="approval_work_order",
        report_data=approval_data
    )
    
    if result3.success:
        data3 = result3.data
        print(f"   生成成功: {data3.get('generation_success')}")
        print(f"   状态: {data3.get('metadata', {}).get('status')}")
    
    # 测试用例4：技师工单
    print("\n4. 测试技师工单:")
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
        },
        "零件清单": {
            "零件编号": "SUS-WRANGLER-HD",
            "零件名称": "4寸升高悬挂套件",
            "数量": 1,
            "检查状态": "合格",
            "备注": "包含所有安装硬件"
        },
        "安装步骤": {
            "步骤序号": 1,
            "步骤描述": "拆卸原厂悬挂",
            "预计时间": 2.5,
            "所需工具": "千斤顶、扳手套装",
            "注意事项": "注意弹簧张力"
        },
        "安全要求": {
            "个人防护装备": "安全眼镜、手套",
            "安全警示": "使用千斤顶支架",
            "应急措施": "附近有急救箱",
            "资质要求": "中级技师以上"
        },
        "质量检查": {
            "检查项目": "悬挂高度对齐",
            "检查标准": "四轮高度差不超过1cm",
            "检查结果": "待检查",
            "检查人": "",
            "检查时间": ""
        },
        "客户确认": {
            "客户签字": "",
            "签字日期": "",
            "满意度": "",
            "反馈意见": ""
        },
        "installation_tips": [
            "先松后紧所有螺栓",
            "检查刹车油管长度",
            "四轮定位必须做",
            "试车检查异响"
        ]
    }
    
    result4 = report_tool.execute(
        report_type="technician_work_order",
        report_data=technician_data
    )
    
    if result4.success:
        data4 = result4.data
        print(f"   生成成功: {data4.get('generation_success')}")
        print(f"   紧急程度: {data4.get('metadata', {}).get('urgency')}")
    
    # 显示工具指标
    print(f"\n工具指标:")
    metrics = report_tool.get_metrics()
    for key, value in metrics.items():
        if key != "description":
            print(f"   {key}: {value}")