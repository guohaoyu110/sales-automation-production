# Agent节点职责详细说明表

## 📋 节点概览

| 节点名称 | 图标 | 主要职责 | 输入 | 输出 | 关键技术 |
|---------|------|----------|------|------|----------|
| **参数提取节点** | 🔍 | 从自然语言提取结构化参数 | `inquiry_text` | `extracted_params`, `missing_fields` | DeepSeek API, 规则降级 |
| **参数完整性检查** | 📋 | 检查关键字段是否完整 | `missing_fields` | `route_decision`, `final_output` | 业务规则判断 |
| **客户历史查询** | 👤 | 查询客户等级和历史记录 | (客户ID) | `customer_history` | 数据库查询 |
| **知识查询节点** | 🔎 | 查询零件兼容性和置信度 | `extracted_params` | `confidence_score`, `matched_parts` | 知识库检索 |
| **置信度检查节点** | 📊 | 根据置信度决定路由 | `confidence_score` | `route_decision` | 阈值判断(0.7) |
| **库存与价格检查** | 📦 | 检查库存，计算价格 | `part_number`, `quantity`, `loyalty_tier` | `inventory_status`, `price_calculation` | 阶梯价格算法 |
| **折扣红线检查** | 💰 | 检查折扣是否超限 | `total_discount_rate` | `route_decision` | 阈值判断(0.15) |
| **最终输出节点** | 📝 | 生成最终业务文档 | `route_decision`, 各种业务数据 | `final_output` | 模板生成 |

## 🔍 参数提取节点详细说明

### 功能描述
将自然语言询盘转换为结构化数据，支持中文和英文混合输入。

### 提取的字段
```python
{
    "make": "toyota",          # 车辆品牌（小写）
    "model": "fj40",           # 车辆型号（小写，下划线）
    "year": 1978,              # 车辆年份（1900-2024）
    "engine": "2.3T EcoBoost", # 发动机型号（可选）
    "part_type": "body_panels", # 零件类型
    "quantity": 2,             # 购买数量（1-1000）
    "requirements": ["4_inch_lift", "heavy_duty"] # 额外需求
}
```

### 技术实现
1. **LLM主路径**: 使用DeepSeek API，结构化JSON输出
2. **规则降级**: LLM失败时使用关键词匹配
3. **参数验证**: 年份范围、数量范围、格式标准化

### 示例
```
输入: "丰田FJ40的车身面板，1978年的，要2套"
输出: {
    "make": "toyota",
    "model": "fj40", 
    "year": 1978,
    "part_type": "body_panels",
    "quantity": 2
}
```

## 📋 参数完整性检查节点详细说明

### 关键字段检查
1. **必须字段**: 品牌(`make`)、型号(`model`)、零件类型(`part_type`)
2. **条件字段**: 排气系统需要发动机信息(`engine`)
3. **可选字段**: 年份、数量、额外需求

### 追问话术生成
根据缺失字段生成针对性的问题：
```
缺失: ["车辆品牌", "车辆型号"]
生成: 
# 需要补充的信息
1. 请问您的车辆是什么品牌？（例如：Toyota, Ford, Jeep等）
2. 请问您的车辆具体是什么型号？（例如：FJ40, Mustang, Wrangler等）
```

## 👤 客户历史查询节点详细说明

### 客户等级体系
| 等级 | 条件 | 折扣率 |
|------|------|--------|
| **VIP** | 累计消费 > $10,000 | 8% |
| **金卡** | 累计消费 > $5,000 | 5% |
| **银卡** | 累计消费 > $1,000 | 3% |
| **铜卡** | 累计消费 > $0 | 0% |
| **新客户** | 无历史记录 | 0% |

### 数据结构
```python
{
    "account_id": "B204",
    "name": "Apex Off-Road",
    "tier": "gold",
    "order_history": [...],
    "total_spent": 1350.00
}
```

## 🔎 知识查询节点详细说明

### 置信度计算
基于多个因素综合评分：
1. **精确匹配**: 品牌+型号+年份完全匹配 (0.9-1.0)
2. **近似匹配**: 品牌+型号匹配，年份接近 (0.7-0.9)
3. **通用匹配**: 仅品牌或类型匹配 (0.5-0.7)
4. **无匹配**: 无相关零件 (0.0-0.5)

### 匹配结果
```python
{
    "part_number": "BP-FJ40-78",
    "found": True,
    "confidence": 0.85,
    "suggestion": "适用于1975-1978年丰田FJ40"
}
```

## 📊 置信度检查节点详细说明

### 决策逻辑
```python
if confidence_score < 0.7:
    # 转技师复核
    route_decision = RouteDecision.TECH_REVIEW
    reason = f"置信度过低 ({confidence_score:.2f} < 0.7)"
else:
    # 继续正常流程
    # 保持现有的route_decision
    pass
```

### 阈值可配置
```python
# 从配置读取
confidence_threshold = get_config().business.confidence_threshold  # 默认0.7
```

## 📦 库存与价格检查节点详细说明

### 价格计算算法
```
原始价格 = 基础单价 × 数量
批量折扣 = 数量 ≥ 10 ? 10% : 0%
客户折扣 = 根据客户等级 (VIP: 8%, 金卡: 5%, ...)
最终价格 = 原始价格 × (1 - 批量折扣) × (1 - 客户折扣)
```

### 库存状态
```python
{
    "status": "充足",  # 充足/紧张/缺货
    "available_quantity": 15,
    "lead_time": "3-5天"
}
```

## 💰 折扣红线检查节点详细说明

### 折扣计算
```
总折扣率 = 批量折扣率 + 客户折扣率
毛利红线 = 15% (可配置)

if 总折扣率 > 毛利红线:
    # 转人工审批
    route_decision = RouteDecision.HUMAN_APPROVAL
```

### 业务意义
防止销售人员过度使用折扣权限，保护公司利润。

## 📝 最终输出节点详细说明

### 四种输出类型

#### 1. 标准报价单
```markdown
# 零件报价单

**车辆信息**: TOYOTA FJ40 1978
**零件类型**: 车身面板
**数量**: 2套

**匹配零件**:
- 零件编号: BP-FJ40-78
- 置信度: 85.0%
- 建议: 适用于1975-1978年丰田FJ40
```

#### 2. 追问话术
```markdown
# 需要补充的信息

为了更好地为您服务，请提供以下信息：
1. 请问您的车辆是什么品牌？
2. 请问您的车辆具体是什么型号？
```

#### 3. 技师工单
```markdown
# 需要技师复核

**查询信息**:
- 车辆: TOYOTA FJ40 1978
- 零件: 车身面板 x2
- 置信度: 65.0% (低于70%阈值)

**复核原因**: 系统自动匹配置信度过低
```

#### 4. 审批工单
```markdown
# 需要人工审批

**审批原因**: 涉及特殊折扣或复杂业务规则。

**处理流程**:
1. 销售代表将在4小时内联系您
2. 确认详细需求和特殊条款
3. 提供最终审批报价
```

## 🔗 节点间数据流转

### 状态传递示例
```python
# 节点1 → 节点2
state = {
    "inquiry_text": "丰田FJ40的车身面板",
    "extracted_params": VehicleParams(...),
    "missing_fields": [],
    "route_decision": "normal_quote",
    # ...
}

# 节点2处理后
state["customer_history"] = {"tier": "gold", "name": "Apex Off-Road"}
```

### 数据依赖关系
```
参数提取 → 完整性检查 → 客户历史 → 知识查询
               ↓                    ↓
          最终输出(追问)     置信度检查 → 库存检查
                                   ↓       ↓
                              最终输出   折扣检查
                                         ↓
                                     最终输出
```

## 🛡️ 错误处理机制

### 1. LLM调用失败
- 降级到规则提取
- 记录错误日志
- 继续处理（使用默认值）

### 2. 工具调用失败
- 返回默认值
- 记录执行轨迹
- 不影响整体流程

### 3. 数据验证失败
- 使用安全默认值
- 生成警告信息
- 继续后续处理

## 📊 性能指标

### 处理时间目标
| 场景类型 | 目标时间 | 包含内容 |
|----------|----------|----------|
| 简单询盘 | < 3秒 | 参数提取 + 报价 |
| 标准流程 | < 5秒 | 完整流程（无API延迟） |
| 复杂询盘 | < 10秒 | 包含API调用和复杂计算 |

### 成功率目标
- 参数提取成功率: > 95%
- 路由决策准确率: > 90%
- 系统可用性: > 99%

## 🔧 扩展接口

### 新增节点接口
```python
class CustomNode:
    def __call__(self, state: AgentState) -> AgentState:
        # 实现自定义逻辑
        state["custom_field"] = "value"
        return state

# 注册到状态图
workflow.add_node("custom_node", CustomNode())
```

### 配置扩展
```python
# 新增业务规则
class ExtendedBusinessConfig(BusinessConfig):
    new_rule: float = Field(0.1, description="新业务规则")
```

## 🎯 设计总结

这个Agent系统的节点设计体现了以下原则：

1. **单一职责**: 每个节点只做一件事
2. **明确接口**: 输入输出定义清晰
3. **可测试性**: 节点可独立测试
4. **可组合性**: 节点可灵活组合
5. **可扩展性**: 易于添加新节点

通过这种设计，系统能够：
- 清晰处理复杂业务逻辑
- 灵活适应业务规则变化
- 方便进行单元测试和调试
- 支持可视化监控和追踪