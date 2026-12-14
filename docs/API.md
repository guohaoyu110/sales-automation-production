# API接口文档

## LLM服务接口

### 参数提取接口
**功能**: 从自然语言询盘提取结构化参数

**调用方式**:
```python
from src.agent.llm_service import extract_vehicle_params

params = extract_vehicle_params("丰田FJ40的车身面板，1978年的，要2套")
```

**返回结构**:
```python
VehicleParams(
    make="toyota",      # 品牌
    model="fj40",       # 型号
    year=1978,          # 年份
    part_type="body_panels",  # 零件类型
    quantity=2,         # 数量
    engine="",          # 发动机类型（可选）
    requirements=""     # 特殊要求（可选）
)
```

## 业务工具接口

### 知识库查询工具
```python
from src.tools.knowledge import knowledge_tool
from src.agent.state import VehicleParams

vehicle = VehicleParams(make="toyota", model="fj40", year=1978, part_type="body_panels", quantity=2)
result = knowledge_tool.execute(vehicle=vehicle)
```

**返回字段**:
- `success`: 执行是否成功
- `data`: 查询结果数据
  - `found`: 是否找到兼容数据
  - `confidence`: 置信度分数（0.0-1.0）
  - `part_number`: 零件编号
  - `vehicle_name`: 车辆名称
  - `installation_prerequisites`: 安装前置条件列表
  - `suggestion`: 处理建议

### 库存与报价工具
```python
from src.tools.inventory import inventory_tool

result = inventory_tool.execute(
    part_number="BP-FJ40-78",
    quantity=2,
    loyalty_tier="gold"
)
```

**返回字段**:
- `success`: 执行是否成功
- `data`: 价格计算结果
  - `unit_price`: 单价
  - `total_price`: 总价
  - `total_discount_rate`: 总折扣率
  - `final_price`: 最终价格
  - `inventory_status`: 库存状态
  - `price_breakdown`: 价格明细

### 客户历史查询工具
```python
from src.tools.customer import customer_history_tool

result = customer_history_tool.execute(account_id="C001")
```

**返回字段**:
- `success`: 执行是否成功
- `data`: 客户信息
  - `name`: 客户姓名
  - `tier`: 客户等级（vip/gold/silver/bronze/new）
  - `order_count`: 历史订单数
  - `total_spent`: 总消费金额
  - `last_order_date`: 最后订单日期
  - `shipping_status`: 物流状态

### 报告生成工具
```python
from src.tools.report import report_tool
from src.agent.state import RouteDecision

result = report_tool.execute(
    route_decision=RouteDecision.NORMAL_QUOTE,
    inquiry="丰田FJ40的车身面板，1978年的，要2套",
    vehicle_params=vehicle_params,
    agent_state=agent_state
)
```

**支持的报告类型**:
- `NORMAL_QUOTE`: 标准报价单
- `ASK_FOLLOWUP`: 追问话术
- `TECH_REVIEW`: 技师工单
- `HUMAN_APPROVAL`: 审批工单

## 主处理接口

### 完整询盘处理
```python
from src.agent.graph import process_inquiry

result = process_inquiry("丰田FJ40的车身面板，1978年的，要2套")
```

**返回结构**:
```python
{
    "route_decision": "NORMAL_QUOTE",  # 路由决策
    "extracted_params": VehicleParams(...),  # 提取的参数
    "final_output": "报价单内容...",  # 最终输出
    "execution_trace": ["步骤1", "步骤2", ...],  # 执行轨迹
    "confidence_score": 0.95,  # 置信度分数
    "inventory_status": {...},  # 库存状态
    "price_calculation": {...},  # 价格计算
    "customer_history": {...},  # 客户历史
    "processing_time": 0.5  # 处理时间（秒）
}
```

## 前端界面接口

### Streamlit组件
**执行状态可视化**:
```python
from src.agent.visualization import get_visualizer

visualizer = get_visualizer()
visualizer.create_node_flow_chart(execution_trace)
visualizer.create_route_decision_card(route_decision)
visualizer.create_performance_metrics(result)
```

**业务输出展示**:
```python
from src.agent.output_display import get_display

display = get_display()
display.display_business_output(result, inquiry)
```

## 错误处理

### 异常类型
1. **API错误**: DeepSeek API调用失败
2. **数据错误**: Mock数据访问失败
3. **参数错误**: 输入参数验证失败
4. **业务错误**: 业务规则检查失败

### 错误响应格式
```python
{
    "success": False,
    "error_message": "具体的错误信息",
    "error_type": "API_ERROR|DATA_ERROR|PARAM_ERROR|BUSINESS_ERROR",
    "suggestion": "建议的处理方式"
}
```

## 性能指标

### 处理时间基准
- **参数提取**: < 2秒
- **完整流程**: < 10秒
- **API调用**: < 5秒

### 成功率指标
- **路由准确率**: ≥ 90%
- **解析成功率**: 100%
- **系统可用性**: 99.9%
