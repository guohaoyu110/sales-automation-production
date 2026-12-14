"""
库存与报价工具
查询库存状态、计算阶梯价格、检查折扣红线
"""

import json
import os
from typing import Dict, Any, List, Optional
from src.tools.base import BaseTool, ToolResult, tool_registry


class InventoryPricingTool(BaseTool):
    """库存与报价工具"""
    
    def __init__(self, data_path: str = None):
        super().__init__(
            name="inventory_pricing",
            description="查询库存状态、计算阶梯价格、检查折扣红线"
        )
        self.data_path = data_path or os.path.join(
            os.path.dirname(os.path.dirname(os.path.dirname(__file__))),
            "mock_data",
            "inventory_pricing.json"
        )
        self._data = None
        self._margin_redline = 0.15
    
    def _load_data(self):
        """加载库存与价格数据"""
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
            self._margin_redline = all_data.get("margin_redline", 0.15)
            
        except FileNotFoundError:
            self._data = {}
            print(f"⚠️  库存价格文件未找到: {self.data_path}")
        except json.JSONDecodeError as e:
            self._data = {}
            print(f"⚠️  库存价格文件格式错误: {e}")
    
    def _calculate_price(self, part_data: Dict[str, Any], quantity: int, loyalty_tier: str) -> Dict[str, Any]:
        """计算价格"""
        base_price = part_data.get("base_price", 0.0)
        # 批量阶梯价按业务规则（requirements 3.1）：数量超过 BULK_THRESHOLD(默认10套) 享受 BULK_DISCOUNT(默认10%)
        from src.utils.config_manager import get_config
        business = get_config().business
        bulk_threshold = business.bulk_threshold
        percentage_discount = business.bulk_discount
        
        # 获取客户等级折扣
        loyalty_tiers = self._data.get("loyalty_tiers", {"new": 1.0, "regular": 0.95, "vip": 0.90})
        loyalty_multiplier = loyalty_tiers.get(loyalty_tier, 1.0)
        
        # 计算原始价格
        original_price = base_price * quantity
        
        # 应用批量折扣
        bulk_discount_applied = False
        if quantity > bulk_threshold:
            final_price = original_price * loyalty_multiplier * (1 - percentage_discount)
            bulk_discount_applied = True
        else:
            final_price = original_price * loyalty_multiplier
        
        # 计算折扣率
        discount_rate = 0.0
        if original_price > 0:
            discount_rate = 1 - (final_price / original_price)
        
        # 检查是否超过折扣红线
        exceeds_redline = discount_rate > self._margin_redline
        
        return {
            "base_price": base_price,
            "original_price": original_price,
            "final_price": final_price,
            "loyalty_multiplier": loyalty_multiplier,
            "bulk_discount_applied": bulk_discount_applied,
            "bulk_discount_rate": percentage_discount if bulk_discount_applied else 0.0,
            "total_discount_rate": discount_rate,
            "exceeds_margin_redline": exceeds_redline
        }
    
    def _check_inventory(self, part_data: Dict[str, Any], quantity: int) -> Dict[str, Any]:
        """检查库存状态"""
        inventory_level = part_data.get("inventory_level", 0)
        low_stock_threshold = part_data.get("low_stock_threshold", 10)
        lead_time_days = part_data.get("lead_time_days", self._data.get("default_lead_time", 14))
        
        if inventory_level <= 0:
            status = "out_of_stock"
            suggestion = f"缺货，预计交货期: {lead_time_days}天"
            can_fulfill = False
        elif inventory_level < quantity:
            status = "out_of_stock"
            suggestion = f"库存不足（现有 {inventory_level} 个，需求 {quantity} 个），预计交货期: {lead_time_days}天"
            can_fulfill = False
        elif inventory_level < low_stock_threshold:
            status = "low_stock"
            suggestion = f"库存紧张（仅剩 {inventory_level} 个），建议及时补货"
            can_fulfill = True
        else:
            status = "in_stock"
            suggestion = "库存充足，可立即发货"
            can_fulfill = True
        
        return {
            "status": status,
            "inventory_level": inventory_level,
            "low_stock_threshold": low_stock_threshold,
            "lead_time_days": lead_time_days,
            "suggestion": suggestion,
            "can_fulfill": can_fulfill
        }
    
    def _execute(self, part_number: str, quantity: int, loyalty_tier: str = "new") -> ToolResult:
        """执行库存与报价查询"""
        self._load_data()
        
        # 初始化结果结构
        result_data = {
            "part_number": part_number,
            "quantity": quantity,
            "loyalty_tier": loyalty_tier,
            "part_found": False,
            "price_calculation": {},
            "inventory_check": {},
            "recommendation": "",
            "warnings": []
        }
        
        # 查找零件数据
        parts = self._data.get("parts", {})
        if part_number in parts:
            part_data = parts[part_number]
            result_data["part_found"] = True
            result_data["part_description"] = part_data.get("description", "")
            
            # 检查库存
            inventory_result = self._check_inventory(part_data, quantity)
            result_data["inventory_check"] = inventory_result
            
            # 计算价格
            price_result = self._calculate_price(part_data, quantity, loyalty_tier)
            result_data["price_calculation"] = price_result
            
            # 生成建议
            recommendations = []
            
            if not inventory_result["can_fulfill"]:
                recommendations.append(f"库存状态: {inventory_result['suggestion']}")
            else:
                recommendations.append(f"库存状态: {inventory_result['status']}")
            
            if price_result["bulk_discount_applied"]:
                recommendations.append(f"已应用批量折扣: {price_result['bulk_discount_rate']*100:.1f}%")
            
            if loyalty_tier != "new":
                recommendations.append(f"客户等级折扣: {price_result['loyalty_multiplier']}")
            
            if price_result["exceeds_margin_redline"]:
                result_data["warnings"].append(f"折扣率 {price_result['total_discount_rate']*100:.1f}% 超过业务红线 {self._margin_redline*100:.0f}%，建议人工审核")
                recommendations.append("⚠️ 折扣超限，需人工审批")
            
            result_data["recommendation"] = "; ".join(recommendations)
            
            # 计算单位价格
            if quantity > 0:
                result_data["unit_price"] = price_result["final_price"] / quantity
            else:
                result_data["unit_price"] = 0.0
                
        else:
            result_data["recommendation"] = f"未找到零件编号: {part_number}"
            result_data["warnings"].append("无效的零件编号")
        
        return ToolResult.success_result(result_data)
    
    def validate_input(self, **kwargs) -> bool:
        """验证输入参数"""
        required_params = ["part_number", "quantity"]
        for param in required_params:
            if param not in kwargs:
                return False
        
        part_number = kwargs["part_number"]
        quantity = kwargs["quantity"]
        loyalty_tier = kwargs.get("loyalty_tier", "new")
        
        # 验证零件编号
        if not isinstance(part_number, str) or not part_number.strip():
            return False
        
        # 验证数量
        if not isinstance(quantity, int) or quantity <= 0:
            return False
        
        # 验证客户等级
        if loyalty_tier not in ["new", "regular", "vip"]:
            return False
        
        return True
    
    def get_schema(self) -> Dict[str, Any]:
        """获取工具Schema"""
        base_schema = super().get_schema()
        base_schema["input_schema"] = {
            "type": "object",
            "properties": {
                "part_number": {
                    "type": "string",
                    "description": "零件编号"
                },
                "quantity": {
                    "type": "integer",
                    "description": "购买数量"
                },
                "loyalty_tier": {
                    "type": "string",
                    "description": "客户等级",
                    "enum": ["new", "regular", "vip"],
                    "default": "new"
                }
            },
            "required": ["part_number", "quantity"]
        }
        return base_schema


# 注册工具
inventory_pricing_tool = InventoryPricingTool()
tool_registry.register(inventory_pricing_tool)


if __name__ == "__main__":
    # 测试库存与报价工具
    print("=== 库存与报价工具测试 ===")
    
    # 测试用例1：标准报价（无批量折扣）
    print("\n1. 测试标准报价（BP-FJ40-78，数量 3，新客户）:")
    result1 = inventory_pricing_tool.execute(
        part_number="BP-FJ40-78",
        quantity=3,
        loyalty_tier="new"
    )
    
    if result1.success:
        data1 = result1.data
        print(f"   零件找到: {data1.get('part_found')}")
        print(f"   描述: {data1.get('part_description', 'N/A')}")
        print(f"   库存状态: {data1.get('inventory_check', {}).get('status', 'N/A')}")
        print(f"   库存量: {data1.get('inventory_check', {}).get('inventory_level', 0)}")
        print(f"   原始价格: ${data1.get('price_calculation', {}).get('original_price', 0):.2f}")
        print(f"   最终价格: ${data1.get('price_calculation', {}).get('final_price', 0):.2f}")
        print(f"   批量折扣: {data1.get('price_calculation', {}).get('bulk_discount_applied', False)}")
        print(f"   建议: {data1.get('recommendation', 'N/A')}")
    else:
        print(f"   执行失败: {result1.error_message}")
    
    # 测试用例2：批量采购折扣
    print("\n2. 测试批量采购（BP-FJ40-78，数量 10，VIP客户）:")
    result2 = inventory_pricing_tool.execute(
        part_number="BP-FJ40-78",
        quantity=10,
        loyalty_tier="vip"
    )
    
    if result2.success:
        data2 = result2.data
        price_calc = data2.get("price_calculation", {})
        print(f"   原始价格: ${price_calc.get('original_price', 0):.2f}")
        print(f"   最终价格: ${price_calc.get('final_price', 0):.2f}")
        print(f"   批量折扣: {price_calc.get('bulk_discount_applied', False)}")
        print(f"   客户等级折扣: {price_calc.get('loyalty_multiplier', 1.0)}")
        print(f"   总折扣率: {price_calc.get('total_discount_rate', 0)*100:.1f}%")
        print(f"   是否超红线: {price_calc.get('exceeds_margin_redline', False)}")
    
    # 测试用例3：库存紧张
    print("\n3. 测试库存紧张（SUS-FJ40-HD，数量 2）:")
    result3 = inventory_pricing_tool.execute(
        part_number="SUS-FJ40-HD",
        quantity=2
    )
    
    if result3.success:
        data3 = result3.data
        inventory = data3.get("inventory_check", {})
        print(f"   库存状态: {inventory.get('status', 'N/A')}")
        print(f"   库存量: {inventory.get('inventory_level', 0)}")
        print(f"   低库存阈值: {inventory.get('low_stock_threshold', 0)}")
        print(f"   建议: {inventory.get('suggestion', 'N/A')}")
    
    # 测试用例4：缺货
    print("\n4. 测试缺货（BRAKE-K10-FULL，数量 1）:")
    result4 = inventory_pricing_tool.execute(
        part_number="BRAKE-K10-FULL",
        quantity=1
    )
    
    if result4.success:
        data4 = result4.data
        inventory = data4.get("inventory_check", {})
        print(f"   库存状态: {inventory.get('status', 'N/A')}")
        print(f"   库存量: {inventory.get('inventory_level', 0)}")
        print(f"   交货期: {inventory.get('lead_time_days', 0)}天")
        print(f"   建议: {inventory.get('suggestion', 'N/A')}")
    
    # 显示工具指标
    print(f"\n工具指标:")
    metrics = inventory_pricing_tool.get_metrics()
    for key, value in metrics.items():
        if key != "description":
            print(f"   {key}: {value}")