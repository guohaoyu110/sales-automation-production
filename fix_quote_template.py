#!/usr/bin/env python3
"""
修复报价单模板，添加价格信息显示
"""

import sys
import os

# 添加路径
project_root = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, project_root)
sys.path.insert(0, os.path.join(project_root, 'src'))

# 读取graph.py
graph_path = os.path.join(project_root, 'src/agent/graph.py')
with open(graph_path, 'r', encoding='utf-8') as f:
    content = f.read()

# 查找需要替换的部分
start_marker = 'def _generate_quote(self, state: AgentState) -> str:'
end_marker = 'def _generate_tech_review(self, state: AgentState) -> str:'

start_idx = content.find(start_marker)
end_idx = content.find(end_marker)

if start_idx != -1 and end_idx != -1:
    # 获取原始报价模板
    original_quote = content[start_idx:end_idx]
    
    # 创建新的报价模板
    new_quote = '''    def _generate_quote(self, state: AgentState) -> str:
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
        
        return quote
'''
    
    # 替换内容
    new_content = content[:start_idx] + new_quote + content[end_idx:]
    
    # 备份原文件
    import shutil
    shutil.copy2(graph_path, graph_path + '.backup')
    
    # 写入新文件
    with open(graph_path, 'w', encoding='utf-8') as f:
        f.write(new_content)
    
    print("✅ 报价单模板已更新，添加了价格和库存信息")
    print("📋 更新内容包括:")
    print("  - 价格计算明细（单价、总价、折扣）")
    print("  - 库存状态信息")
    print("  - 客户等级系数")
    print("  - 交货周期")
    
else:
    print("❌ 未找到需要替换的部分")
    print(f"开始标记: {start_marker}")
    print(f"结束标记: {end_marker}")
