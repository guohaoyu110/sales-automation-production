# Design Document

## Overview

第二阶段在第一阶段的 10 节点工作流上增加四层能力：

1. **路由层**：确定性地判定 6 类任务类型，并据此选择执行模式（workflow 或 agent）。
2. **Agent 运行时**：用 LangGraph 子图实现工具调用循环，条件边控制调用、迁移和终止。
3. **工具与数据层**：8 个带 Pydantic Schema 的业务工具，通过 ToolBackend 调用（本地或 MCP），通过 DataSource 读取数据（mock、test、prod）。
4. **服务层**：FastAPI、MySQL、Redis、追踪、评测、压力测试和容器部署。

现有的节点、价格规则和模板保留，新增代码放在以下目录：

```
src/routing/        任务类型判定（纯函数）
src/runtime/        Agent 子图、降级与人工接管
src/tools/          8 个工具（替换原有 4 个数据工具的入口，逻辑迁移）
src/datasource/     mock、http 两种数据源与契约
src/backends/       local、mcp 两种工具后端
src/mcp_server/     MCP 服务入口
src/tracing/        追踪记录与 LangSmith 适配
src/persistence/    SQLAlchemy 模型、仓储、Redis 会话
src/api/            FastAPI 应用
src/evaluation/     评测运行器与指标
src/loadtest/       压力测试
business_api/      测试业务 API（FastAPI，数据来自 MySQL）
contracts/          业务 API 的 OpenAPI 文件
scripts/            seed_mysql.py、loadtest.py 等
eval/cases.jsonl    评测集
```

## Simplifications and Decisions

| 编号 | 决策 | 理由 | 放弃的方案 |
|---|---|---|---|
| D1 | 任务类型由确定性规则在入口判定，优先级：客户分析 > 参数缺失 > 非标改装 > 多件组合 > 折扣审批 > 标准报价 | 类型必须可复现、可统计；与"钱和安全由规则决定"一致 | 由模型判定任务类型 |
| D2 | 客户分析类型在入口直接进入 agent 模式；非标改装复核只在路由到技师复核时进入 agent 模式 | 分析任务在入口即可识别；技师复核需要先经过适配置信度判断 | 所有 agent 任务都在入口选择 |
| D3 | 不升级 LangGraph。Agent 子图使用 StateGraph 的条件边和循环实现，版本验证放在任务 0.2 | 当前版本的条件边和循环应可用；升级会引入接口风险 | 使用新版本的 checkpointer 与 interrupt |
| D4 | 人工环节的恢复依赖 MySQL 中的状态快照，不依赖 LangGraph checkpointer | 快照可控、可查询，重启后语义清楚 | LangGraph checkpointer |
| D5 | LangChain 只使用 langchain-core 的消息类型。OpenAI 工具描述由 `XxxInput.model_json_schema()` 经一个小的辅助函数生成，不使用 langchain-core 的 `convert_to_openai_tool` | 避免引入 LangChain 的模型与链抽象，保持调用可控。`convert_to_openai_tool` 不识别 Pydantic v2 模型（它只识别 langchain-core 自带的 pydantic.v1 模型），会把模型当作普通函数处理，丢失可选字段和字段描述；它调用的辅助函数已标记弃用，计划 0.3.0 移除（任务 0.3 验证）。简历中"LangChain"指的就是这一层用法 | 使用 LangChain 的 Agent 执行器；使用 `convert_to_openai_tool` |
| D6 | LangSmith 通过 `langsmith.traceable` 装饰模型调用、工具调用和节点，启用时才导出；本项目自己的追踪表仍是事实来源 | 不依赖外部服务也能运行；可以在有账号时展示 LangSmith 界面 | 只用 LangSmith |
| D7 | 测试业务 API 使用 FastAPI 实现，数据来自 MySQL；prod 数据源使用同一份 OpenAPI 契约，只是地址不同 | 测试环境与生产接口的切换只改配置，并可以用同一套契约测试验证 | 直接连接 MySQL 的工具 |
| D8 | 手册检索使用 TF-IDF | 手册只有少量文档，不需要向量数据库 | 向量数据库 |
| D9 | MySQL 是事实来源；Redis 只存追问会话，有过期时间 | Redis 数据可能丢失，业务记录不能丢 | Redis 保存运行状态 |

## Architecture

```
Client (Streamlit / HTTP / curl)
        │
FastAPI (src/api)         API_KEY、输入校验、OpenAPI
        │
InquiryService            提交、追问、审批、复核、接管任务
        │
LangGraph main workflow   10 个节点（同第一阶段）
   ├── Router             任务类型与执行模式（纯函数）
   ├── workflow nodes     确定性节点
   ├── Agent_Subgraph     模型 ⇄ 工具 循环；降级；人工接管
   │       └── ToolBackend ──┬── LocalBackend
   │                         └── MCPBackend ──► MCP Server（8 个工具）
   │                                              └── DataSource
   │                                                   ├── MockDataSource（JSON）
   │                                                   └── HttpDataSource ──► business_api（test，MySQL）
   │                                                                          或 BUSINESS_API_URL（prod）
   ├── Tracer             节点事件、状态迁移、模型与工具调用、token、延迟
   │       └── LangSmith（可选）
   ├── RunRepository      MySQL：运行、状态快照、追踪、人工记录、接管任务、业务数据
   └── SessionStore      Redis：追问会话，TTL 24 小时
```

## Components and Interfaces

### Router

```python
class TaskType(str, Enum):
    STANDARD_QUOTE = "standard_quote"
    FOLLOWUP = "followup"
    MULTI_PART = "multi_part"
    DISCOUNT_APPROVAL = "discount_approval"
    NONSTANDARD_REVIEW = "nonstandard_review"
    ANALYSIS_REPORT = "analysis_report"

class RoutingDecision(BaseModel):
    task_type: TaskType
    mode: Literal["workflow", "agent"]
    reasons: list[str]          # 命中的规则，写入追踪

def classify(inquiry: InquiryFeatures) -> RoutingDecision: ...
```

`InquiryFeatures` 由规则提取：是否包含分析或报告意图、客户编号、缺失字段、非标改装关键词、零件类别数量、额外折扣要求。

规则优先级与 `mode` 的对应关系见 D1 和 D2。`classify` 不调用模型，不读取数据库。

### Agent_Subgraph

LangGraph 子图的状态：

```python
class AgentSubState(TypedDict):
    task_type: str
    messages: list[dict]          # OpenAI 格式的消息
    allowed_tools: list[str]
    tool_calls_used: int
    max_tool_calls: int
    started_at: float
    final: dict | None            # 通过输出 Schema 校验的结果
    failure: str | None           # 失败原因（节点名 + 错误类型）
    transitions: list[dict]       # 状态迁移记录
```

节点与条件边：

| 节点 | 作用 | 出边 |
|---|---|---|
| agent_model | 调用模型。预算未用尽且上一回合不全是重复调用时携带允许工具的 Schema；预算已用尽，或上一回合全是重复调用时，不携带，只允许一次最终回合 | 有工具调用且预算未用尽 → tool_exec；输出通过校验 → finalize；预算已用尽且最终回合仍请求工具或输出未通过校验 → degrade；超时 → degrade；失败（重试后）→ degrade |
| tool_exec | 校验参数、执行工具（单次 10 秒超时）、把结果或错误追加到消息。同一工具同一参数且已成功的调用直接返回已有结果，不执行、不计数 | 未超时 → agent_model；整次超时 → degrade |
| finalize | 保存 final，状态设为 completed | END |
| degrade | 调用确定性模板生成降级结果，状态设为 degraded | 模板成功 → END；失败 → takeover |
| takeover | 创建 Takeover_Task，状态设为 waiting_takeover | END |

工具调用不在允许列表中时，`tool_exec` 不执行该调用，把"工具不可用"返回模型，并计入调用次数。

### 工具（8 个）

| 工具 | 用途 | 数据来源 | 允许的任务类型 |
|---|---|---|---|
| fitment_lookup | 车型、年份、发动机与零件的适配及置信度 | fitment | 工作流内部使用；非标改装复核 |
| install_rules_lookup | 安装前置条件与必配件 | fitment 中的 prerequisites 与 recommended_accessories | 非标改装复核 |
| modification_lookup | 已知改装记录与常见换装 | modification_records | 非标改装复核 |
| manual_search | 手册检索（TF-IDF），返回文档名、章节、片段 | 项目内手册文件 | 非标改装复核 |
| inventory_pricing | 库存、阶梯价、客户等级价 | parts | 工作流内部使用 |
| customer_history | 客户等级、订单摘要、最近一单物流 | customers、orders | 客户分析与报告；工作流内部使用 |
| sales_analysis | 订单数、累计金额、平均单价、高频零件、复购间隔（确定性计算） | orders、order_items | 客户分析与报告 |
| report_generation | 按报告类型套用模板生成报告，数字来自输入 | 输入参数 | 客户分析与报告；工作流内部使用 |

每个工具有 `XxxInput` 与 `XxxOutput` 两个 Pydantic 模型。工具描述由 `XxxInput.model_json_schema()` 经辅助函数转换为 OpenAI tools 格式生成（见 D5），MCP 工具描述使用同一份模型。

`inventory_pricing` 是唯一计算价格的工具，价格规则与第一阶段一致（超过 10 套打 9 折，客户等级系数）。

### ToolBackend 与 DataSource

```python
class ToolBackend(Protocol):
    def call(self, name: str, args: dict, timeout_s: float) -> ToolResult: ...
    def list_tools(self) -> list[ToolSpec]: ...

class DataSource(Protocol):
    def get_fitment(self, q: FitmentQuery) -> list[FitmentEntry]: ...
    def get_part(self, part_number: str) -> Part | None: ...
    def get_customer(self, customer_id: str) -> Customer | None: ...
    def get_orders(self, customer_id: str) -> list[Order]: ...
    def get_modifications(self, make: str, model: str) -> list[Modification]: ...
    def list_parts(self) -> list[Part]: ...
```

- `MockDataSource`：读取 `mock_data/` 下的 JSON。
- `HttpDataSource`：通过 httpx 调用 `business_api` 的接口，`test` 与 `prod` 共用，只是地址不同。`prod` 地址由 `BUSINESS_API_URL` 指定，未设置时启动失败。
- 契约测试：同一组断言同时运行在 `MockDataSource` 与指向 `business_api` 的 `HttpDataSource` 上。

### 业务 API（测试环境）

`business_api/` 是一个 FastAPI 服务，数据来自 MySQL。接口包括：

- `GET /v1/fitment`
- `GET /v1/modifications`
- `GET /v1/parts`，`GET /v1/parts/{part_number}`
- `GET /v1/customers/{customer_id}`，`GET /v1/customers/{customer_id}/orders`

OpenAPI 描述导出到 `contracts/business_api.openapi.json`，并纳入契约测试。

### MCP 服务

`src/mcp_server/` 使用 MCP Python SDK 暴露 8 个工具。工具输入输出模型与本地工具相同。`MCPBackend` 是 MCP 客户端，通过 `TOOL_BACKEND=mcp` 启用。传输方式由任务 0.4 的验证结果决定（stdio 或 HTTP）。

### Tracer 与 LangSmith

```python
with tracer.span("node", name="router") as s: ...
with tracer.llm_call(purpose="agent", model=model) as c: c.usage(prompt, completion)
with tracer.tool_call(name, args_summary) as t: ...
tracer.transition(src="agent_model", dst="tool_exec", reason="tool_calls_present")
tracer.failure(node="agent_model", error_type="TimeoutError", message="...")
```

- 每个事件写入内存列表，运行结束时批量写入 MySQL。
- `langsmith.traceable` 装饰模型调用函数、工具执行函数和节点函数。只有 `LANGSMITH_TRACING=true` 且有 `LANGSMITH_API_KEY` 时才会导出。
- 参数摘要最长 200 字符，去掉 `api_key`、`authorization` 等字段。

### InquiryService

- `submit(text)`：路由 → 执行 → 保存状态与追踪。路由为追问时写入 Redis 会话。
- `reply(run_id, text)`：读取会话，合并文本，调用 `submit`，新运行的 `parent_run_id` 指向原运行。
- `manager_review`、`technician_review`：加载快照，调用 `human_review` 中已有的函数，保存人工记录与新快照。
- `close_takeover(task_id, handler, note)`：关闭接管任务。

## Data Models

### 运行与追踪

```
runs
  id CHAR(36) PK, parent_run_id CHAR(36) NULL, inquiry_text TEXT
  task_type VARCHAR(32), mode VARCHAR(16), route VARCHAR(32)
  status VARCHAR(20)     running | completed | degraded | waiting_review | waiting_takeover | failed
  error TEXT NULL, total_ms INT, total_prompt_tokens INT, total_completion_tokens INT
  created_at DATETIME, updated_at DATETIME

run_snapshots
  run_id CHAR(36) PK FK, state_json JSON, updated_at DATETIME

trace_events                     节点执行与状态迁移
  id BIGINT PK, run_id FK, seq INT
  kind VARCHAR(16)                  node | transition | failure
  name VARCHAR(64), started_at DATETIME, duration_ms INT, status VARCHAR(16)
  detail JSON                       # 迁移的 from/to/reason；失败的节点、错误类型和信息

llm_calls                        每次模型调用（token 统计使用此表）
  id BIGINT PK, run_id FK, seq INT, purpose VARCHAR(32), model VARCHAR(64)
  prompt_tokens INT, completion_tokens INT, duration_ms INT, status VARCHAR(16), error TEXT

tool_calls                       每次工具调用
  id BIGINT PK, run_id FK, seq INT, tool_name VARCHAR(64), args_summary VARCHAR(200)
  duration_ms INT, status VARCHAR(16), error TEXT, result_summary VARCHAR(200)
```

三张表分开存储，原因是模型和工具调用需要单独统计 token、次数和延迟。

### 人工与接管

```
reviews
  id, run_id FK, kind VARCHAR(16) manager | technician, reviewer VARCHAR(64), decision JSON, created_at

takeover_tasks
  id, run_id FK, reason TEXT, status VARCHAR(16) open | closed, handler VARCHAR(64) NULL,
  note TEXT NULL, created_at DATETIME, closed_at DATETIME NULL
```

### 业务数据（由 scripts/seed_mysql.py 从 mock_data 导入）

```
parts            part_number PK, description, base_price, quantity_threshold, percentage_discount,
                 inventory_level, low_stock_threshold, lead_time_days
customers        customer_id PK, name, loyalty_tier, join_date, total_spent, order_count, email, phone
orders           order_id PK, customer_id FK, date, status, total_amount, carrier, tracking_number,
                 shipping_status, estimated_delivery, actual_delivery
order_items      id PK, order_id FK, part_number FK, quantity, unit_price, total
fitment          id PK, make, model, years JSON, engine_code NULL, part_type, part_number FK,
                 confidence, notes, installation_prerequisites JSON, recommended_accessories JSON
modifications    id PK, make, model, original_engine, common_swaps JSON, notes
```

导入脚本只做字段映射和类型转换。这些数据是模拟数据，不做清洗。

### 工作流状态

`AgentState`（第一阶段的 TypedDict）增加：

- `task_type`、`mode`、`routing_reasons`
- `tool_results: list[ToolResult]`
- `agent_output: dict | None`
- `status`、`failure`

`serialize_state` 与 `deserialize_state` 负责把 `VehicleParams` 和 Pydantic 模型转换为 JSON 类型，其余字段直接保存。

## Error Handling

| 场景 | 处理 | 对外表现 |
|---|---|---|
| 模型超时或 5xx | 重试 2 次，指数退避 | 重试仍失败 → 进入 degrade |
| 模型返回无法解析的结果或未通过输出 Schema 校验 | 记为失败，进入 degrade | 同上 |
| 工具参数校验失败 | 错误信息返回模型，计入次数 | 模型可修正后重试 |
| 工具不在允许列表 | 不执行，返回错误，计入次数 | 同上 |
| 工具超时 | 记录超时，返回模型 | 同上 |
| 整次运行超时或次数用尽 | 进入 degrade | 降级结果，状态 degraded |
| degrade 模板失败 | 进入 takeover | 状态 waiting_takeover，接管任务 open |
| 工作流确定性节点的数据源失败 | 运行标记 failed | 报价不生成；API 返回失败状态与原因 |
| MySQL 不可用 | 写入前失败 | 503 |
| Redis 不可用 | 只影响追问 | 追问接口 503，其余正常 |
| 追问会话过期 | 删除会话 | 410 |
| prod 数据源未配置或不可达 | 启动失败或返回明确错误 | 启动日志明确；请求返回 503 |

## Correctness Properties

以下属性用于验证实现，每条都应有自动化测试（单元测试、契约测试或评测）覆盖。

### Property 1: 路由确定性

*For any* 相同的询盘与提取结果，Router 的输出 SHALL 相同。

**Validates: Requirements 1.2**

### Property 2: 工具允许列表

*For any* Agent_Subgraph 执行的任何工具 SHALL 属于当前 Task_Type 的允许列表。

**Validates: Requirements 2.2**

### Property 3: 调用预算

*For any* 任一 Agent 运行，实际执行的工具调用次数 SHALL NOT 超过配置上限（默认 6）。预算用尽后，模型只能在不携带工具 Schema 的回合中给出最终结果；该回合中请求的工具 SHALL NOT 被执行。

**Validates: Requirements 2.3, 2.8**

### Property 4: 参数校验先于执行

*For any* 未通过 Schema 校验的工具调用 SHALL NOT 被执行。

**Validates: Requirements 2.4**

### Property 5: 助手不改变业务结果

*For any* 进入技师复核的询盘，运行 Agent 前后的路由、价格、折扣和库存 SHALL 相同。

**Validates: Requirements 3.5, 6.5**

### Property 6: 迁移完整

*For any* 每次运行的追踪事件 SHALL 形成一条从入口到终态的完整迁移链，终态与运行状态一致。

**Validates: Requirements 2.6, 8.1**

### Property 7: 失败可见

*For any* 任何失败 SHALL 产生以下结果之一：降级结果（状态 degraded 且含降级标记）、接管任务（状态 waiting_takeover），或失败状态（状态 failed 且含原因）。不存在无标记的部分报价。

**Validates: Requirements 6.2, 6.3, 6.5**

### Property 8: 状态往返

*For any* `deserialize_state(serialize_state(s))` SHALL 与 `s` 在所有字段上相等，覆盖每条路由路径。

**Validates: Requirements 7.1**

### Property 9: 后端等价

*For any* 评测集中的每条询盘，`local` 与 `mcp` 后端的 task_type、route、报价总额 SHALL 完全相同。

**Validates: Requirements 5.2, 5.3**

### Property 10: 数据源等价

*For any* 契约测试中的每个断言，在 `MockDataSource` 与 `HttpDataSource`（指向 business_api）上 SHALL 同时成立。

**Validates: Requirements 4.3**

### Property 11: 重启可继续

*For any* 处于 waiting_review 或 waiting_takeover 的运行，在重新创建服务对象后完成审批、复核或关闭，结果 SHALL 与未重启时相同。

**Validates: Requirements 7.4**

### Property 12: 追问合并

*For any* 追问回复的输入 SHALL 包含原询盘与补充文本，新运行的 parent_run_id SHALL 等于原运行编号。

**Validates: Requirements 7.3**

## Testing Strategy

- **单元测试**（pytest，SQLite，fakeredis）：Router（规则表驱动，含优先级用例）、工具输入输出模型、sales_analysis 的计算（用已知订单验证）、Agent 子图（用脚本化的假模型覆盖：正常结束、工具调用后结束、参数错误、允许列表外调用、预算用尽后的最终回合、重复调用、超时、输出校验失败）、Tracer、状态序列化。
- **契约测试**：同一组断言在 MockDataSource 与 HttpDataSource（business_api）上运行。
- **接口测试**（TestClient）：提交、追问、审批、复核、接管、鉴权、输入校验、503、410、401、422。
- **后端等价测试**：同一组询盘分别在 local 与 mcp 下运行，比较路由与金额。
- **评测**（真实模型）：`python -m src.evaluation.runner`，两种后端各一次，报告写入 `eval/reports/`。
- **样本数量**：每类任务 10 条，以覆盖该类的主要分支为准。例如折扣审批类分别包含刚好超过红线、刚好等于红线、明显超过红线的情况；非标改装类包含关键词识别、已知改装记录、低置信度三种情况。样本数量不追求更多。
- **评测样本的限制**：60 条样本由项目作者编写，全部为合成数据。它用于检验路由分支、工具选择和任务完成的逻辑是否正确，不用于估计真实询盘中各类任务的占比或系统的真实表现。报告必须注明这一点。
- **压力测试**：`python -m src.loadtest.run`，两种模式各一次，报告写入 `loadtest/reports/`。
- **容器验证**：`docker compose up` 后访问 /health，提交示例询盘，在容器内运行评测。
- 所有阶段结束时 pytest 必须全部通过且没有警告。

## Risks

| 风险 | 影响 | 应对 |
|---|---|---|
| 模型的工具调用不稳定或成本高 | Tool Selection Accuracy 下降，成本上升 | 允许列表、预算上限、降级模板；评测中按任务类型统计 |
| LangGraph 0.0.38 的条件循环子图不满足需要 | Agent 子图无法实现 | 任务 0.2 先验证；失败时按 D3 的例外条款单独升级 |
| LangSmith 账号或网络不可用 | 无法展示 LangSmith 界面 | LangSmith 为可选项；本地追踪表始终可用 |
| MCP SDK 版本或传输方式变化 | MCP 集成失败 | 锁定版本；任务 0.4 先验证传输方式 |
| 测试业务 API 的数据与 mock 数据不一致 | 契约测试失败或结果偏差 | 同一份种子数据；契约测试覆盖关键字段 |
| 评测集由作者编写 | 指标可能偏乐观 | 报告注明为合成样本；不以指标为目标调整样本 |
| 工作量超出预期 | 进度延迟 | 每个工作包有独立验收点；未通过的工作包不进入下一包 |

## Effort Estimate

按全职工作日估计，不含第一阶段：

| 工作包 | 工作日 |
|---|---|
| 0 基线与技术验证 | 1–2 |
| 1 工具与 mock 数据源 | 3–4 |
| 2 MySQL 业务数据、测试业务 API、HTTP 数据源、契约测试 | 4–5 |
| 3 路由与工作流状态 | 2–3 |
| 4 Agent 运行时、技师复核助手、分析 Agent、降级与接管 | 6–9 |
| 5 追踪与 LangSmith | 2–3 |
| 6 持久化与 API（Redis、接管任务） | 5–7 |
| 7 MCP 服务与后端切换 | 3–4 |
| 9 评测集与评测脚本 | 4–5 |
| 10 压力测试 | 1 |
| 11 Docker 与端到端验证 | 2–3 |
| 12 文档与收尾 | 1–2 |
| **合计** | **34–48** |

估计假设每个工作包都完成验收，模型与 LangSmith 账号可以正常使用，且不包括英文输出、数据清洗和大规模数据处理。
