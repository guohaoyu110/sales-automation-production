# 销售自动化Agent系统设计详解

## 🎯 设计概述

这是一个基于LangGraph的汽车改装零件销售业务自动化Agent系统。Agent的核心设计思想是：**将复杂的业务逻辑分解为多个独立的节点，通过状态机协调节点间的数据流转和决策逻辑**。

## 🏗️ 架构设计原则

### 1. **模块化设计**
- 每个业务功能封装为独立的节点
- 节点之间通过共享状态（AgentState）通信
- 松耦合设计，便于测试和维护

### 2. **状态驱动**
- 所有节点都接收和返回相同的状态对象
- 状态包含完整的执行上下文
- 节点只关注自己的职责，不关心其他节点

### 3. **条件路由**
- 基于业务规则决定下一步执行路径
- 支持多种业务场景分支
- 决策逻辑集中在专门的路由节点

## 📊 Agent状态设计

### AgentState数据结构
```python
class AgentState(TypedDict):
    inquiry_text: str                     # 原始询盘文本
    extracted_params: VehicleParams      # 提取的结构化参数
    missing_fields: List[str]            # 缺失的关键字段
    confidence_score: float              # 知识库匹配置信度 (0.0-1.0)
    matched_parts: List[Dict[str, Any]]  # 匹配的SKU列表
    quote_summary: Dict[str, Any]        # 报价计算结果
    customer_history: Optional[Dict[str, Any]]  # 客户历史数据
    route_decision: str                  # 路由结果
    execution_trace: List[str]           # 执行步骤追踪
    final_output: str                    # 最终生成的业务文档
```

### 路由决策常量
```python
class RouteDecision:
    NORMAL_QUOTE = "normal_quote"      # 正常报价
    ASK_FOLLOWUP = "ask_followup"      # 参数缺失追问
    HUMAN_APPROVAL = "human_approval"  # 人工审批
    TECH_REVIEW = "tech_review"        # 技师复核
```

## 🔄 节点拆分设计

### 1. **参数提取节点 (ParameterExtractionNode)**
**职责**: 从自然语言提取结构化参数
```python
输入: inquiry_text (原始询盘)
输出: extracted_params, missing_fields
技术: DeepSeek API + 规则降级
```

**设计考虑**:
- 使用LLM处理复杂的自然语言理解
- 内置降级机制：LLM失败时使用规则提取
- 提取7个关键字段：品牌、型号、年份、发动机、零件类型、数量、特殊需求

### 2. **参数完整性检查节点 (ParameterCompletenessCheckNode)**
**职责**: 检查参数是否完整，决定是否需要追问
```python
输入: missing_fields
输出: route_decision (ASK_FOLLOWUP 或 NORMAL_QUOTE)
```

**设计考虑**:
- 关键字段缺失判断：品牌、型号、零件类型
- 自动生成针对性的追问话术
- 早期拦截不完整的询盘，减少无效处理

### 3. **客户历史查询节点 (CustomerHistoryNode)**
**职责**: 查询客户历史记录
```python
输入: (根据客户ID)
输出: customer_history (客户等级、历史订单)
```

**设计考虑**:
- 影响价格计算（老客户折扣）
- 简化实现：使用示例客户数据
- 实际系统需要客户识别机制

### 4. **知识查询节点 (KnowledgeQueryNode)**
**职责**: 查询零件兼容性和置信度
```python
输入: extracted_params (车辆参数)
输出: confidence_score, matched_parts
```

**设计考虑**:
- 基于车辆参数查询知识库
- 计算匹配置信度（0.0-1.0）
- 提供替代建议和安装规则

### 5. **置信度检查节点 (ConfidenceCheckNode)**
**职责**: 根据置信度决定路由
```python
输入: confidence_score
输出: route_decision (TECH_REVIEW 或保持原状)
阈值: 0.7 (可配置)
```

**设计考虑**:
- 低置信度（<70%）转技师复核
- 避免自动决策导致的错误匹配
- 保护业务质量

### 6. **库存与价格检查节点 (InventoryCheckNode)**
**职责**: 检查库存状态，计算价格
```python
输入: part_number, quantity, loyalty_tier
输出: inventory_status, price_calculation
```

**设计考虑**:
- 阶梯价格计算（批量折扣）
- 库存状态检查
- 客户等级折扣应用

### 7. **折扣红线检查节点 (DiscountCheckNode)**
**职责**: 检查总折扣是否超过毛利红线
```python
输入: price_calculation.total_discount_rate
输出: route_decision (HUMAN_APPROVAL 或保持原状)
阈值: 0.15 (15%，可配置)
```

**设计考虑**:
- 防止过度折扣影响利润
- 复杂折扣场景转人工审批
- 业务风险控制

### 8. **最终输出节点 (FinalOutputNode)**
**职责**: 根据路由决策生成最终输出
```python
输入: route_decision, 各种业务数据
输出: final_output (不同格式的业务文档)
```

**设计考虑**:
- 支持4种输出类型：报价单、追问话术、技师工单、审批工单
- 模板化输出生成
- 统一的输出格式

## 🛣️ 状态流转流程

### 完整流程图
```
开始
  ↓
🔍 参数提取节点
  ↓
📋 参数完整性检查节点
  ├─ 参数缺失 → 📝 最终输出节点 (追问话术)
  └─ 参数完整 → 👤 客户历史查询节点
                      ↓
                  🔎 知识查询节点
                      ↓
                  📊 置信度检查节点
                      ├─ 置信度低 → 📝 最终输出节点 (技师工单)
                      └─ 置信度合格 → 📦 库存与价格检查节点
                                          ↓
                                      💰 折扣红线检查节点
                                          ├─ 折扣超限 → 📝 最终输出节点 (审批工单)
                                          └─ 折扣合格 → 📝 最终输出节点 (标准报价单)
结束
```

### 详细流程说明

#### **阶段1: 参数处理**
1. **入口**: 接收原始自然语言询盘
2. **LLM提取**: 使用DeepSeek API提取结构化参数
3. **完整性检查**: 判断关键字段是否完整
4. **决策分支1**: 如果不完整，直接生成追问话术并结束

#### **阶段2: 业务查询**
5. **客户历史**: 查询客户等级和历史订单
6. **知识查询**: 基于车辆参数查询零件兼容性
7. **置信度检查**: 评估匹配质量
8. **决策分支2**: 如果置信度过低，生成技师复核请求并结束

#### **阶段3: 商务处理**
9. **库存检查**: 检查库存状态，计算价格
10. **折扣检查**: 评估总折扣是否超过红线
11. **决策分支3**: 如果折扣超限，生成人工审批请求并结束

#### **阶段4: 输出生成**
12. **最终输出**: 根据路由决策生成相应的业务文档

## 🎨 设计亮点

### 1. **智能路由决策**
- 多级条件路由：完整性 → 置信度 → 折扣
- 早期拦截无效请求，减少资源浪费
- 基于业务规则的风险控制

### 2. **容错设计**
- LLM失败时的规则降级
- 工具调用失败时的默认值处理
- 完整的错误追踪和用户反馈

### 3. **可配置性**
- 所有业务阈值都可配置（置信度、折扣红线等）
- 环境变量驱动的配置管理
- 易于调整业务规则

### 4. **可观测性**
- 完整的执行步骤追踪
- 详细的调试信息输出
- 支持界面可视化展示

## 🔧 技术实现细节

### LangGraph状态机
```python
# 创建状态图
workflow = StateGraph(AgentState)

# 添加节点
workflow.add_node("parameter_extraction", ParameterExtractionNode())
# ... 其他节点

# 设置边和条件路由
workflow.add_edge("parameter_extraction", "completeness_check")
workflow.add_conditional_edges(
    "completeness_check",
    lambda state: state["route_decision"],
    {
        RouteDecision.ASK_FOLLOWUP: "final_output",
        RouteDecision.NORMAL_QUOTE: "customer_history"
    }
)
```

### 节点执行模式
每个节点都是可调用对象：
```python
class MyNode:
    def __call__(self, state: AgentState) -> AgentState:
        # 处理逻辑
        state["some_field"] = processed_value
        return state
```

### 状态传递机制
- 所有节点接收和返回同一个状态对象
- 节点通过修改状态字典来传递数据
- 状态在整个流程中保持一致性

## 📈 支持的6个业务场景

### 场景1: 标准报价流程
```
用户: "丰田FJ40的车身面板，1978年的，要2套"
流程: 参数提取 → 客户历史 → 知识查询 → 库存检查 → 输出报价单
```

### 场景2: 参数缺失追问
```
用户: "我想买车身面板"
流程: 参数提取 → 发现缺失品牌、型号 → 生成追问话术
```

### 场景3: 低置信度技师复核
```
用户: "1965年福特Mustang的定制排气系统"
流程: 参数提取 → 知识查询 → 置信度过低 → 技师工单
```

### 场景4: 折扣超限人工审批
```
用户: "Jeep Wrangler悬挂套件，要20套"
流程: 完整流程 → 折扣超过15%红线 → 人工审批
```

### 场景5: 库存不足处理
```
用户: "Chevy K10的刹车系统，要50套"
流程: 完整流程 → 库存检查失败 → 提供替代建议
```

### 场景6: 新客户处理
```
用户: "我是新客户，想买散热器"
流程: 完整流程 → 按新客户价格计算 → 标准报价
```

## 🚀 扩展设计

### 可添加的扩展节点
1. **信用检查节点**: 检查客户信用额度
2. **物流查询节点**: 查询运输时间和成本
3. **安装服务节点**: 提供安装服务报价
4. **合同生成节点**: 自动生成销售合同

### 性能优化方向
1. **异步执行**: 非依赖节点可并行执行
2. **缓存机制**: 频繁查询结果缓存
3. **批量处理**: 支持批量询盘处理
4. **分布式扩展**: 高负载场景下的水平扩展

## 🧪 测试策略

### 单元测试
- 每个节点独立测试
- 模拟各种输入场景
- 验证错误处理逻辑

### 集成测试
- 完整流程端到端测试
- 6个业务场景覆盖测试
- 性能压力测试

### 验收测试
- 业务规则验证
- 用户界面测试
- 生产环境模拟测试

## 📚 总结

这个Agent系统的设计体现了以下核心思想：

1. **业务逻辑可视化**: 通过状态图清晰展示业务流程
2. **模块化可维护**: 每个节点职责单一，易于测试和修改
3. **智能决策**: 多级条件路由实现智能业务分流
4. **弹性设计**: 容错机制和降级策略保证系统可用性
5. **可扩展架构**: 易于添加新功能节点

这种设计模式不仅适用于销售自动化，也可以推广到其他业务流程自动化场景。