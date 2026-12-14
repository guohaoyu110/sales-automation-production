"""
客户历史查询工具
查询客户订单摘要、物流状态、应用老客户价格等级
"""

import json
import os
from typing import Dict, Any, List, Optional
from datetime import datetime
from src.tools.base import BaseTool, ToolResult, tool_registry


class CustomerHistoryTool(BaseTool):
    """客户历史查询工具"""
    
    def __init__(self, data_path: str = None):
        super().__init__(
            name="customer_history",
            description="查询客户订单摘要、物流状态、应用老客户价格等级"
        )
        self.data_path = data_path or os.path.join(
            os.path.dirname(os.path.dirname(os.path.dirname(__file__))),
            "mock_data",
            "customer_history.json"
        )
        self._data = None
    
    def _load_data(self):
        """加载客户历史数据"""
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
            print(f"⚠️  客户历史文件未找到: {self.data_path}")
        except json.JSONDecodeError as e:
            self._data = {}
            print(f"⚠️  客户历史文件格式错误: {e}")
    
    def _get_order_summary(self, orders: List[Dict[str, Any]]) -> Dict[str, Any]:
        """生成订单摘要"""
        if not orders:
            return {
                "total_orders": 0,
                "total_spent": 0.0,
                "average_order_value": 0.0,
                "last_order_date": None,
                "order_status_counts": {},
                "recent_orders": []
            }
        
        total_spent = sum(order.get("total_amount", 0.0) for order in orders)
        total_orders = len(orders)
        average_order_value = total_spent / total_orders if total_orders > 0 else 0.0
        
        # 统计订单状态
        status_counts = {}
        for order in orders:
            status = order.get("status", "unknown")
            status_counts[status] = status_counts.get(status, 0) + 1
        
        # 获取最近订单（最多3个）
        recent_orders = sorted(
            orders,
            key=lambda x: x.get("date", ""),
            reverse=True
        )[:3]
        
        # 最近订单日期
        last_order_date = recent_orders[0].get("date") if recent_orders else None
        
        return {
            "total_orders": total_orders,
            "total_spent": total_spent,
            "average_order_value": average_order_value,
            "last_order_date": last_order_date,
            "order_status_counts": status_counts,
            "recent_orders": recent_orders
        }
    
    def _get_shipping_status(self, orders: List[Dict[str, Any]]) -> Dict[str, Any]:
        """获取物流状态"""
        if not orders:
            return {
                "has_active_shipments": False,
                "active_shipments": [],
                "shipping_status_counts": {},
                "delivery_performance": None
            }
        
        # 查找活跃的物流
        active_shipments = []
        for order in orders:
            shipping_status = order.get("shipping_status", "")
            order_status = order.get("status", "")
            
            if shipping_status in ["pending", "in_transit"] and order_status != "cancelled":
                active_shipments.append({
                    "order_id": order.get("order_id"),
                    "order_date": order.get("date"),
                    "shipping_status": shipping_status,
                    "estimated_delivery": order.get("estimated_delivery"),
                    "items_count": len(order.get("items", [])),
                    "total_amount": order.get("total_amount", 0.0)
                })
        
        # 统计物流状态
        shipping_status_counts = {}
        for order in orders:
            status = order.get("shipping_status", "unknown")
            shipping_status_counts[status] = shipping_status_counts.get(status, 0) + 1
        
        # 计算交付性能
        delivered_orders = [o for o in orders if o.get("shipping_status") == "delivered"]
        on_time_deliveries = 0
        
        for order in delivered_orders:
            estimated = order.get("estimated_delivery")
            actual = order.get("actual_delivery")
            
            if estimated and actual:
                # 简单判断是否按时交付（实际日期 <= 预计日期）
                if actual <= estimated:
                    on_time_deliveries += 1
        
        delivery_performance = None
        if delivered_orders:
            delivery_performance = {
                "total_delivered": len(delivered_orders),
                "on_time_deliveries": on_time_deliveries,
                "on_time_rate": on_time_deliveries / len(delivered_orders) if delivered_orders else 0.0
            }
        
        return {
            "has_active_shipments": len(active_shipments) > 0,
            "active_shipments": active_shipments,
            "shipping_status_counts": shipping_status_counts,
            "delivery_performance": delivery_performance
        }
    
    def _check_loyalty_upgrade(self, customer_data: Dict[str, Any]) -> Dict[str, Any]:
        """检查客户等级升级资格"""
        loyalty_tier = customer_data.get("loyalty_tier", "new")
        total_spent = customer_data.get("total_spent", 0.0)
        
        upgrade_thresholds = self._data.get("loyalty_upgrade_thresholds", {
            "new_to_regular": 2000.00,
            "regular_to_vip": 10000.00
        })
        
        eligible_for_upgrade = False
        target_tier = None
        amount_needed = 0.0
        
        if loyalty_tier == "new" and total_spent >= upgrade_thresholds.get("new_to_regular", 2000.00):
            eligible_for_upgrade = True
            target_tier = "regular"
        elif loyalty_tier == "regular" and total_spent >= upgrade_thresholds.get("regular_to_vip", 10000.00):
            eligible_for_upgrade = True
            target_tier = "vip"
        elif loyalty_tier == "new" and total_spent < upgrade_thresholds.get("new_to_regular", 2000.00):
            amount_needed = upgrade_thresholds.get("new_to_regular", 2000.00) - total_spent
        elif loyalty_tier == "regular" and total_spent < upgrade_thresholds.get("regular_to_vip", 10000.00):
            amount_needed = upgrade_thresholds.get("regular_to_vip", 10000.00) - total_spent
        
        return {
            "current_tier": loyalty_tier,
            "total_spent": total_spent,
            "eligible_for_upgrade": eligible_for_upgrade,
            "target_tier": target_tier,
            "amount_needed": amount_needed,
            "upgrade_thresholds": upgrade_thresholds
        }
    
    def _execute(self, customer_id: str) -> ToolResult:
        """执行客户历史查询"""
        self._load_data()
        
        # 初始化结果结构
        result_data = {
            "customer_id": customer_id,
            "customer_found": False,
            "customer_info": {},
            "order_summary": {},
            "shipping_status": {},
            "loyalty_upgrade_check": {},
            "recommendations": [],
            "warnings": []
        }
        
        # 查找客户数据
        customers = self._data.get("customers", {})
        if customer_id in customers:
            customer_data = customers[customer_id]
            result_data["customer_found"] = True
            
            # 基本信息
            result_data["customer_info"] = {
                "name": customer_data.get("name"),
                "email": customer_data.get("email"),
                "phone": customer_data.get("phone"),
                "loyalty_tier": customer_data.get("loyalty_tier"),
                "join_date": customer_data.get("join_date"),
                "total_spent": customer_data.get("total_spent", 0.0),
                "order_count": customer_data.get("order_count", 0),
                "average_order_value": customer_data.get("average_order_value", 0.0),
                "last_order_date": customer_data.get("last_order_date"),
                "preferred_parts": customer_data.get("preferred_parts", []),
                "preferences": customer_data.get("preferences", {})
            }
            
            # 订单数据
            orders = customer_data.get("orders", [])
            
            # 订单摘要
            order_summary = self._get_order_summary(orders)
            result_data["order_summary"] = order_summary
            
            # 物流状态
            shipping_status = self._get_shipping_status(orders)
            result_data["shipping_status"] = shipping_status
            
            # 最近一笔订单（含物流单号和运输状态，供复购报价使用）
            if orders:
                latest = max(orders, key=lambda o: o.get("date", ""))
                result_data["latest_order"] = {
                    "order_id": latest.get("order_id"),
                    "date": latest.get("date"),
                    "status": latest.get("status"),
                    "items": latest.get("items", []),
                    "total_amount": latest.get("total_amount", 0.0),
                    "carrier": latest.get("carrier"),
                    "tracking_number": latest.get("tracking_number"),
                    "shipping_status": latest.get("shipping_status"),
                    "estimated_delivery": latest.get("estimated_delivery"),
                    "actual_delivery": latest.get("actual_delivery"),
                }
            else:
                result_data["latest_order"] = None
            
            # 客户等级升级检查
            loyalty_upgrade = self._check_loyalty_upgrade(customer_data)
            result_data["loyalty_upgrade_check"] = loyalty_upgrade
            
            # 生成建议
            recommendations = []
            
            # 基于客户等级的建议
            loyalty_tier = customer_data.get("loyalty_tier", "new")
            if loyalty_tier == "vip":
                recommendations.append("VIP客户，可享受最高级别折扣")
            elif loyalty_tier == "regular":
                recommendations.append("老客户，享受常规折扣")
            else:
                recommendations.append("新客户，建议关注首单优惠")
            
            # 基于订单历史的建议
            if order_summary["total_orders"] >= 10:
                recommendations.append("高复购率客户，重点维护")
            
            if order_summary["average_order_value"] > 1000:
                recommendations.append("高客单价客户，价值较高")
            
            # 物流建议
            if shipping_status["has_active_shipments"]:
                active_count = len(shipping_status["active_shipments"])
                recommendations.append(f"有 {active_count} 个活跃物流，建议关注交付状态")
            
            # 升级建议
            if loyalty_upgrade["eligible_for_upgrade"]:
                recommendations.append(f"符合升级到 {loyalty_upgrade['target_tier']} 等级条件")
            elif loyalty_upgrade["amount_needed"] > 0:
                recommendations.append(f"再消费 ${loyalty_upgrade['amount_needed']:.2f} 可升级客户等级")
            
            # 基于偏好的建议
            preferences = customer_data.get("preferences", {})
            if preferences.get("contact_method") == "email":
                recommendations.append("偏好邮件联系")
            elif preferences.get("contact_method") == "phone":
                recommendations.append("偏好电话联系")
            
            result_data["recommendations"] = recommendations
            
        else:
            result_data["recommendations"] = [f"未找到客户ID: {customer_id}"]
            result_data["warnings"].append("无效的客户ID")
        
        return ToolResult.success_result(result_data)
    
    def validate_input(self, **kwargs) -> bool:
        """验证输入参数"""
        if "customer_id" not in kwargs:
            return False
        
        customer_id = kwargs["customer_id"]
        
        # 验证客户ID
        if not isinstance(customer_id, str) or not customer_id.strip():
            return False
        
        return True
    
    def get_schema(self) -> Dict[str, Any]:
        """获取工具Schema"""
        base_schema = super().get_schema()
        base_schema["input_schema"] = {
            "type": "object",
            "properties": {
                "customer_id": {
                    "type": "string",
                    "description": "客户ID"
                }
            },
            "required": ["customer_id"]
        }
        return base_schema


# 注册工具
customer_history_tool = CustomerHistoryTool()
tool_registry.register(customer_history_tool)


if __name__ == "__main__":
    # 测试客户历史查询工具
    print("=== 客户历史查询工具测试 ===")
    
    # 测试用例1：VIP客户
    print("\n1. 测试VIP客户（cust_001）:")
    result1 = customer_history_tool.execute(customer_id="cust_001")
    
    if result1.success:
        data1 = result1.data
        print(f"   客户找到: {data1.get('customer_found')}")
        print(f"   姓名: {data1.get('customer_info', {}).get('name')}")
        print(f"   客户等级: {data1.get('customer_info', {}).get('loyalty_tier')}")
        print(f"   总消费: ${data1.get('customer_info', {}).get('total_spent', 0):.2f}")
        print(f"   订单数: {data1.get('order_summary', {}).get('total_orders', 0)}")
        print(f"   平均订单额: ${data1.get('order_summary', {}).get('average_order_value', 0):.2f}")
        print(f"   活跃物流: {data1.get('shipping_status', {}).get('has_active_shipments')}")
        print(f"   升级资格: {data1.get('loyalty_upgrade_check', {}).get('eligible_for_upgrade')}")
        print(f"   建议: {data1.get('recommendations', [])}")
    else:
        print(f"   执行失败: {result1.error_message}")
    
    # 测试用例2：常规客户
    print("\n2. 测试常规客户（cust_002）:")
    result2 = customer_history_tool.execute(customer_id="cust_002")
    
    if result2.success:
        data2 = result2.data
        print(f"   客户等级: {data2.get('customer_info', {}).get('loyalty_tier')}")
        print(f"   总消费: ${data2.get('customer_info', {}).get('total_spent', 0):.2f}")
        print(f"   活跃物流: {data2.get('shipping_status', {}).get('has_active_shipments')}")
        if data2.get('shipping_status', {}).get('has_active_shipments'):
            shipments = data2.get('shipping_status', {}).get('active_shipments', [])
            for shipment in shipments:
                print(f"    - 订单 {shipment.get('order_id')}: {shipment.get('shipping_status')}")
        print(f"   升级检查: 需要 ${data2.get('loyalty_upgrade_check', {}).get('amount_needed', 0):.2f} 升级到VIP")
    
    # 测试用例3：新客户
    print("\n3. 测试新客户（cust_003）:")
    result3 = customer_history_tool.execute(customer_id="cust_003")
    
    if result3.success:
        data3 = result3.data
        print(f"   客户等级: {data3.get('customer_info', {}).get('loyalty_tier')}")
        print(f"   总消费: ${data3.get('customer_info', {}).get('total_spent', 0):.2f}")
        print(f"   订单状态: {data3.get('order_summary', {}).get('order_status_counts', {})}")
        print(f"   交付性能: {data3.get('shipping_status', {}).get('delivery_performance', {})}")
    
    # 测试用例4：无效客户
    print("\n4. 测试无效客户（invalid_cust）:")
    result4 = customer_history_tool.execute(customer_id="invalid_cust")
    
    if result4.success:
        data4 = result4.data
        print(f"   客户找到: {data4.get('customer_found')}")
        print(f"   建议: {data4.get('recommendations', [])}")
        print(f"   警告: {data4.get('warnings', [])}")
    
    # 显示工具指标
    print(f"\n工具指标:")
    metrics = customer_history_tool.get_metrics()
    for key, value in metrics.items():
        if key != "description":
            print(f"   {key}: {value}")