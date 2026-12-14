#!/usr/bin/env python3
"""
修复报价单显示，确保语法正确
"""

import re

# 读取原始graph.py
with open('src/agent/graph.py', 'r', encoding='utf-8') as f:
    content = f.read()

# 找到需要替换的_generate_quote方法
pattern = r'(def _generate_quote\(self, state: AgentState\) -> str:\s*""".*?""".*?\n)(.*?)(?=\n    def _generate_tech_review|\n    def _generate_human_approval|\Z)'

match = re.search(pattern, content, re.DOTALL)

if match:
    old_method = match.group(0)
    
    # 创建新的方法
    new_method = '''    def _generate_quote(self, state: AgentState) -> str:
        """生成报价单（包含价格信息）"""
        params = state["extracted_params"]
        matched_parts = state["matched_parts"]
        price_calc = state.get("price_calculation", {})
        inventory_status = state.get("inventory_status", {})
        
        if matched_parts and matched_parts[0].get("found"):
            part_info = matched_parts[0]
            
            # 准备价格信息
            base_price = price_calc.get("base_price", 0.0)
            original_price = price_calc.get("original_price", 0.0)
            final_price = price_calc.get("final_price", 0.0)
            total_discount = price_calc.get("total_discount_rate", 0.0) * 100
            bulk_discount = price_calc.get("bulk_discount_rate", 0.0) * 100
            bulk_applied = price_calc.get("bulk_discount_applied", False)
            loyalty_multiplier = price_calc.get("loyalty_multiplier", 1.0)
            
            # 准备库存信息
            inventory_level = inventory_status.get("inventory_level", 0)
            can_fulfill = inventory_status.get("can_fulfill", False)
            lead_time = inventory_status.get("lead_time_days", 14)
            inventory_suggestion = inventory_status.get("suggestion", "")
            
            quote = f"""# 零件报价单

**车辆信息**: {params.make.upper()} {params.model.upper()} {params.year}
**零件类型**: {params.part_type}
**数量**: {params.quantity}套

**匹配零件**:
- 零件编号: {part_info.get('part_number', '未知')}
- 置信度: {part_info.get('confidence', 0.0)*100:.1f}%
- 建议: {part_info.get('suggestion', '')}

**价格计算**:
- 基准单价: ${base_price:,.2f}
- 原始总价: ${original_price:,.2f}
- 最终报价: ${final_price:,.2f}
- 客户等级系数: {loyalty_multiplier:.2f}
- 批量折扣: {bulk_discount:.1f}%{' (已应用)' if bulk_applied else ' (未达到阈值)'}
- 总折扣率: {total_discount:.1f}%

**库存状态**:
- 当前库存: {inventory_level}套
- 能否满足: {'✅ 可以' if can_fulfill else '⚠️ 库存不足'}
- 交货周期: {lead_time}天
- 建议: {inventory_suggestion}

**下一步**: 如确认无误，可生成正式订单。"""
        else:
            quote = f"""# 查询结果

**车辆信息**: {params.make.upper()} {params.model.upper()} {params.year}
**零件类型**: {params.part_type}

**结果**: 未找到完全匹配的零件，置信度较低。

**建议**:
1. 请提供更详细的车辆配置信息
2. 或联系技术支持进行人工确认
3. 考虑类似兼容零件"""
        
        return quote'''
    
    # 替换内容
    new_content = content.replace(old_method, new_method)
    
    # 写入新文件
    with open('src/agent/graph.py', 'w', encoding='utf-8') as f:
        f.write(new_content)
    
    print("✅ 报价单模板已修复")
    print("📋 现在包含价格和库存信息显示")
    
else:
    print("❌ 未找到_generate_quote方法")
