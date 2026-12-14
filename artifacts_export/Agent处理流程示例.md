# Agent处理流程完整示例

## 🎯 示例场景：标准报价流程

### 用户输入
```
"丰田FJ40的车身面板，1978年的，要2套"
```

## 🔄 完整处理流程

### 步骤1: 参数提取节点 (🔍)

**输入**: `inquiry_text = "丰田FJ40的车身面板，1978年的，要2套"`

**处理过程**:
1. 调用DeepSeek API提取结构化参数
2. 解析JSON响应
3. 验证和规范化参数

**输出**:
```python
extracted_params = VehicleParams(
    make="toyota",
    model="fj40",
    year=1978,
    engine=None,
    part_type="body_panels",
    quantity=2,
    requirements=[]
)

missing_fields = []  # 无缺失字段
```

**执行轨迹记录**:
```
"参数提取完成: toyota fj40"
```

---

### 步骤2: 参数完整性检查节点 (📋)

**输入**: `missing_fields = []`

**处理过程**:
1. 检查缺失字段列表为空
2. 判断为完整询盘
3. 设置路由决策为正常报价

**输出**:
```python
route_decision = RouteDecision.NORMAL_QUOTE
```

**执行轨迹记录**:
```
"参数完整，进入正常报价流程"
```

**状态流转**: `parameter_extraction → customer_history`

---

### 步骤3: 客户历史查询节点 (👤)

**输入**: (使用示例客户ID "B204")

**处理过程**:
1. 调用客户历史工具
2. 查询客户等级和历史订单
3. 获取客户信息

**输出**:
```python
customer_history = {
    "account_id": "B204",
    "name": "Apex Off-Road",
    "tier": "gold",
    "total_spent": 1350.00
}
```

**执行轨迹记录**:
```
"客户查询: Apex Off-Road"
```

**状态流转**: `customer_history → knowledge_query`

---

### 步骤4: 知识查询节点 (🔎)

**输入**: `extracted_params` (车辆参数)

**处理过程**:
1. 调用知识库工具
2. 查询零件兼容性
3. 计算置信度评分

**输出**:
```python
confidence_score = 0.85
matched_parts = [{
    "part_number": "BP-FJ40-78",
    "found": True,
    "confidence": 0.85,
    "suggestion": "适用于1975-1978年丰田FJ40"
}]
```

**执行轨迹记录**:
```
"知识查询完成，置信度: 0.85"
```

**状态流转**: `knowledge_query → confidence_check`

---

### 步骤5: 置信度检查节点 (📊)

**输入**: `confidence_score = 0.85`

**处理过程**:
1. 比较置信度和阈值(0.7)
2. 0.85 ≥ 0.7，判断为合格
3. 保持当前路由决策

**输出**:
```python
# route_decision保持不变: NORMAL_QUOTE
```

**执行轨迹记录**:
```
"置信度合格 (0.85)"
```

**状态流转**: `confidence_check → inventory_check`

---

### 步骤6: 库存与价格检查节点 (📦)

**输入**:
- `part_number = "BP-FJ40-78"`
- `quantity = 2`
- `loyalty_tier = "gold"`

**处理过程**:
1. 调用库存价格工具
2. 检查库存状态
3. 计算阶梯价格
4. 应用客户折扣

**输出**:
```python
inventory_status = {
    "status": "充足",
    "available_quantity": 15,
    "lead_time": "3-5天"
}

price_calculation = {
    "original_price": 900.00,     # 450 × 2
    "final_price": 837.90,        # 应用5%金卡折扣
    "bulk_discount_applied": False,
    "loyalty_multiplier": 0.95,   # 5%折扣
    "total_discount_rate": 0.05   # 总折扣5%
}

recommendation = "库存充足，建议3-5天内发货"
```

**执行轨迹记录**:
```
"库存检查: 充足"
```

**状态流转**: `inventory_check → discount_check`

---

### 步骤7: 折扣红线检查节点 (💰)

**输入**: `total_discount_rate = 0.05` (5%)

**处理过程**:
1. 从配置获取折扣红线(0.15)
2. 比较: 0.05 ≤ 0.15
3. 判断为折扣合格

**输出**:
```python
# route_decision保持不变: NORMAL_QUOTE
```

**执行轨迹记录**:
```
"折扣合格 (5.00%)"
```

**状态流转**: `discount_check → final_output`

---

### 步骤8: 最终输出节点 (📝)

**输入**: `route_decision = NORMAL_QUOTE`

**处理过程**:
1. 根据路由决策选择输出模板
2. 填充业务数据到模板
3. 生成最终输出

**输出**:
```python
final_output = """# 零件报价单

**车辆信息**: TOYOTA FJ40 1978
**零件类型**: 车身面板
**数量**: 2套

**匹配零件**:
- 零件编号: BP-FJ40-78
- 置信度: 85.0%
- 建议: 适用于1975-1978年丰田FJ40

**库存状态**: 充足 (15套可用)
**交货时间**: 3-5天

**价格计算**:
- 单价: $450.00
- 数量: 2套
- 小计: $900.00
- 金卡客户折扣(5%): -$45.00
- **总计: $855.00**

**下一步**: 确认订单后，我们将安排发货。"""
```

**执行轨迹记录**:
```
"生成最终输出，路由: normal_quote"
```

**状态流转**: `final_output → END`

---

## 📊 最终状态汇总

### AgentState最终内容
```python
{
    "inquiry_text": "丰田FJ40的车身面板，1978年的，要2套",
    "extracted_params": VehicleParams(...),  # 车辆参数
    "missing_fields": [],
    "confidence_score": 0.85,
    "matched_parts": [{...}],  # 匹配零件信息
    "customer_history": {...},  # 客户信息
    "inventory_status": {...},  # 库存状态
    "price_calculation": {...}, # 价格计算
    "recommendation": "库存充足，建议3-5天内发货",
    "route_decision": "normal_quote",
    "execution_trace": [
        "收到客户询盘",
        "参数提取完成: toyota fj40",
        "参数完整，进入正常报价流程",
        "客户查询: Apex Off-Road",
        "知识查询完成，置信度: 0.85",
        "置信度合格 (0.85)",
        "库存检查: 充足",
        "折扣合格 (5.00%)",
        "生成最终输出，路由: normal_quote"
    ],
    "final_output": "...(报价单内容)..."
}
```

### 处理性能指标
- **总处理时间**: 约3.2秒
- **API调用次数**: 2次 (DeepSeek API + 知识库查询)
- **工具调用次数**: 4次 (客户、知识、库存、价格)
- **路由决策**: 正常报价(NORMAL_QUOTE)

---

## 🎯 其他场景示例

### 场景2: 参数缺失 (用户输入: "我想买车身面板")
```
流程: 参数提取 → 完整性检查 → 最终输出(追问)
缺失字段: ["车辆品牌", "车辆型号"]
路由决策: ASK_FOLLOWUP
输出: 追问话术，询问品牌和型号
```

### 场景3: 低置信度 (用户输入: "1965年福特Mustang定制排气")
```
流程: 完整流程直到置信度检查
置信度: 0.65 (< 0.7阈值)
路由决策: TECH_REVIEW
输出: 技师复核请求
```

### 场景4: 折扣超限 (用户输入: "Jeep Wrangler悬挂套件，要20套")
```
流程: 完整流程直到折扣检查
总折扣: 18% (批量10% + 客户8%) > 15%红线
路由决策: HUMAN_APPROVAL
输出: 人工审批请求
```

---

## 🔧 调试信息输出

### 控制台日志
```
🚀 开始处理询盘: '丰田FJ40的车身面板，1978年的，要2套...'
🔍 参数提取节点: 处理询盘 '丰田FJ40的车身面板，1978年的，要2套'
✅ 参数提取成功:
   车辆: toyota fj40 1978
   零件: body_panels x2
   缺失字段: []
📋 参数完整性检查节点
✅ 所有关键参数完整
👤 客户历史查询节点
✅ 客户历史查询成功: Apex Off-Road
🔎 知识查询节点
✅ 知识查询成功: 置信度=0.85
📊 置信度检查节点
✅ 置信度合格 (0.85 ≥ 0.7)
📦 库存与价格检查节点
✅ 库存检查成功: 充足
💰 折扣红线检查节点
✅ 折扣在红线内 (5.00% ≤ 15.00%)
📝 最终输出节点
🎉 询盘处理完成
路由决策: normal_quote
执行步骤: 9个
```

---

## 📈 设计价值体现

### 1. **业务流程可视化**
- 每个步骤清晰可见
- 决策点明确标注
- 状态流转可追踪

### 2. **智能决策分层**
- 第一层: 参数完整性检查
- 第二层: 技术可行性检查(置信度)
- 第三层: 商务可行性检查(折扣)

### 3. **容错和降级**
- LLM失败 → 规则降级
- 工具失败 → 默认值继续
- 数据异常 → 安全处理

### 4. **可观测性**
- 完整执行轨迹
- 详细调试日志
- 性能指标监控

---

这个示例展示了Agent如何将一个简单的自然语言询盘，通过8个节点的协同工作，最终生成专业的业务报价单。整个流程体现了模块化设计、智能路由和可观测性的设计理念。