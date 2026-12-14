# Design Document

## Overview

第二阶段在现有工作流外围增加五块能力：技师复核助手、执行追踪、离线评测、API 与持久化、工具服务化。现有的 10 个节点、路由规则、价格计算和模板保持不变。新增代码主要位于 `src/assistant/`、`src/tracing/`、`src/persistence/`、`src/backends/`、`src/api/`、`src/evaluation/`，以及 `eval/cases.jsonl`、`Dockerfile`、`docker-compose.yml`。

## Key Decisions

| 编号 | 决策 | 理由 | 放弃的方案 |
|---|---|---|---|
| D1 | 路由、价格、折扣、是否转人工继续由规则完成 | 同一询盘每次结果必须一致，出了问题要能说明理由 | 让模型决定路由（agent 化） |
| D2 | 技师复核助手只在进入技师复核之前运行，只做预填 | 结论由技师确认，助手出错不会直接影响报价 | 助手直接给出报价或回复买家 |
| D3 | 不升级 LangGraph，人工环节的恢复依赖 MySQL 中保存的状态，不依赖 LangGraph checkpointer | 现有审批函数已经能接收状态；升级会引入接口变化风险 | 使用 LangGraph 的 interrupt 与 checkpointer |
| D4 | 手册检索使用 TF-IDF（纯 Python 或 scikit-learn） | 手册只有几份，不需要向量数据库和额外服务 | 向量数据库 |
| D5 | 追踪使用项目内的 MySQL 表 | 避免外部依赖和数据外传，后续可以导出到 LangSmith | LangSmith |
| D6 | 业务数据使用 SQLAlchemy 2.x，生产环境使用 MySQL 8，单元测试使用 SQLite | 单元测试快，MySQL 集成测试放在部署阶段验证 | 只用 MySQL |
| D7 | MCP 只包装工具，不改变工作流逻辑 | 工具可替换，工作流不需要知道工具在哪里运行 | 工作流直接依赖 MCP 客户端 |
| D8 | MySQL 是事实来源，Redis 只存短期追问会话 | Redis 数据可以丢失，业务记录不能丢 | Redis 存运行状态 |

## Architecture

```
Client (Streamlit / HTTP)
        │
FastAPI (src/api)          API_KEY 校验（可选）、输入校验
        │
InquiryService             提交、追问、审批、复核的入口
   ├── LangGraph workflow  现有 10 个节点
   │      └── Technician_Assistant   （仅技师复核路径）
   │              │
   │           ToolBackend ──┬── LocalBackend  （TOOL_BACKEND=local）
   │                         └── MCPBackend    （TOOL_BACKEND=mcp）──► MCP Server（7 个工具）
   ├── Tracer                 节点、LLM 调用、工具调用的记录
   ├── RunRepository (MySQL)  运行、追踪、人工记录、运行状态
   └── SessionStore (Redis)   追问会话，TTL 24 小时
```

## Components and Interfaces

### ToolBackend

```python
class ToolResult(BaseModel):
    ok: bool
    data: dict | None = None
    error: str | None = None
    duration_ms: float

class ToolBackend(Protocol):
    def list_tools(self) -> list[ToolSpec]: ...
    def call(self, name: str, args: dict, timeout_s: float) -> ToolResult: ...
```

`LocalBackend` 直接调用 `src/tools/` 与 `src/assistant/tools.py` 中的函数。`MCPBackend` 通过 MCP 客户端调用远程工具。两者由配置 `TOOL_BACKEND` 选择。

### Technician_Assistant

```python
class AssistantContext(BaseModel):
    vehicle: VehicleParams
    part_types: list[str]
    inquiry_text: str
    knowledge_results: list[dict]
    confidence: float

class EvidenceItem(BaseModel):
    tool: str
    source_id: str          # 例如 "manual:fj60_cooling#2.1" 或 "fitment:toyota_fj60"
    excerpt: str

class AssistantReport(BaseModel):
    summary: str
    evidence: list[EvidenceItem]
    suggested_conclusion: Literal["direct", "with_parts", "custom", "not_fit", "unknown"]
    suggested_main_part: str | None
    suggested_accessories: list[str]
    questions: list[str]
    tool_calls_used: int
    failure: str | None     # 失败时记录原因，此时其余字段为空
```

循环逻辑：

```
messages = [system, user(context)]
calls = 0
while True:
    resp = llm.chat(messages, tools=schemas, timeout=30)      # 带重试
    if resp has no tool_calls:
        report = parse_and_validate(resp)                      # 失败 → failure
        return report
    for call in resp.tool_calls:
        if calls >= MAX_TOOL_CALLS:
            messages += tool_message("调用次数已用完，请基于已有信息给出结论")
            continue
        calls += 1
        args = validate(call.args, schema[call.name])          # 失败 → 错误信息返回模型
        result = backend.call(call.name, args, timeout_s=10)
        messages += tool_message(result)
    if 整次运行超过 45 秒:
        return failure("超时")
```

`suggested_main_part` 必须是零件目录中的编号，否则置为 `None` 并记录。

### Tracer

```python
with tracer.span("node", name="knowledge_query") as s: ...
with tracer.llm_call(purpose="assistant", model=model) as c: c.set_usage(prompt, completion)
with tracer.tool_call(name, args) as t: ...
```

一次运行结束时，Tracer 把数据写入 `runs`、`node_spans`、`llm_calls`、`tool_calls` 四张表。Tracer 只记录参数摘要（截断到 200 字符，去掉密钥字段）。

### RunRepository 与 SessionStore

- `RunRepository`：`create_run`、`save_state`、`load_state`、`save_trace`、`add_review`、`get_run`。
- `SessionStore`：`put(run_id, context, ttl=86400)`、`get(run_id)`、`delete(run_id)`。上下文包含原询盘、已合并的补充文本和轮次。

### 状态序列化

`AgentState` 中只有 `extracted_params`（`VehicleParams`）不是普通 JSON 类型。`serialize_state` 把它转成 dict，`deserialize_state` 反向转换。其余字段（字符串、数字、列表、字典）直接保存。序列化的往返测试 SHALL 覆盖所有路由路径。

### InquiryService

- `submit(text) -> RunView`：创建运行，执行工作流，保存状态和追踪；路由为追问时保存 Redis 会话。
- `reply(run_id, text) -> RunView`：读取会话，合并文本，调用 `submit`，新运行的 `parent_run_id` 指向原运行。
- `manager_review(run_id, decision, approver, comment)`：加载状态，调用 `human_review.apply_manager_decision`，保存人工记录和新状态。
- `technician_review(run_id, conclusion, technician, main_part, accessories, notes)`：加载状态，调用 `human_review.apply_tech_review`，保存人工记录和新状态。

## Data Models

```
runs
  id              CHAR(36) PK
  parent_run_id   CHAR(36) NULL
  inquiry_text    TEXT
  route           VARCHAR(32)
  status          VARCHAR(16)      running | waiting_review | completed | failed
  error           TEXT NULL
  total_ms        INT
  total_tokens    INT
  created_at, updated_at  DATETIME

run_state
  run_id          CHAR(36) PK FK
  state_json      JSON
  updated_at      DATETIME

node_spans
  id, run_id FK, node VARCHAR(64), started_at DATETIME, duration_ms INT, status VARCHAR(16), detail TEXT

llm_calls
  id, run_id FK, purpose VARCHAR(32), model VARCHAR(64),
  prompt_tokens INT, completion_tokens INT, duration_ms INT, status VARCHAR(16), error TEXT

tool_calls
  id, run_id FK, step INT, tool_name VARCHAR(64), args_summary VARCHAR(200),
  duration_ms INT, status VARCHAR(16), error TEXT, result_summary VARCHAR(200)

reviews
  id, run_id FK, kind VARCHAR(16)    manager | technician
  reviewer VARCHAR(64), decision JSON, created_at DATETIME
```

## API

| 方法 | 路径 | 说明 | 鉴权 |
|---|---|---|---|
| POST | /inquiries | 提交询盘，返回运行编号与结果 | 写入类 |
| GET | /inquiries/{id} | 查询运行结果与状态 | 否 |
| GET | /inquiries/{id}/trace | 查询追踪 | 否 |
| POST | /inquiries/{id}/reply | 追问回复，合并后重新运行 | 写入类 |
| POST | /inquiries/{id}/manager-review | 经理审批 | 写入类 |
| POST | /inquiries/{id}/technician-review | 技师复核 | 写入类 |
| GET | /health | 健康检查，检查 MySQL、Redis、工具后端的连通性 | 否 |

## Configuration

| 变量 | 默认值 | 说明 |
|---|---|---|
| OPENAI_API_KEY | 无 | DeepSeek 密钥，只通过环境变量注入 |
| OPENAI_API_BASE / OPENAI_MODEL | 已有 | 与第一阶段相同 |
| TOOL_BACKEND | local | local 或 mcp |
| DATA_SOURCE | mock | mock 或 prod（prod 未实现时启动失败） |
| DATABASE_URL | sqlite:///./dev.db | 生产环境设置为 MySQL 连接串 |
| REDIS_URL | redis://localhost:6379/0 | 追问会话 |
| MCP_URL | 无 | TOOL_BACKEND=mcp 时使用 |
| API_KEY | 无 | 未设置时关闭写入鉴权（仅演示） |
| ASSISTANT_MAX_TOOL_CALLS | 5 | 助手最大工具调用次数 |

## Error Handling

| 场景 | 处理 | 对外表现 |
|---|---|---|
| 大模型超时或 5xx | 重试 2 次，指数退避 | 重试后仍失败：助手返回失败，表单不带建议 |
| 大模型返回的 JSON 无法解析 | 不重试，记为失败 | 同上 |
| 工具参数校验失败 | 错误信息返回模型，计入调用次数 | 模型可以修正参数重试 |
| 工具超时 | 记录超时，错误信息返回模型 | 同上 |
| 工具后端不可用（mcp 模式） | 助手降级；核心报价工具失败则运行标记为 failed | 助手失败不影响报价；报价工具失败返回 failed，不生成部分报价 |
| MySQL 不可用 | 请求在写入前失败 | 503 |
| Redis 不可用 | 只影响追问回复 | 追问接口 503，其他接口正常 |
| 追问会话过期 | 删除会话 | 410 |

## Correctness Properties

以下属性用于验证实现，并与需求中的验收标准对应。每条属性都应有对应的自动化测试（单元测试或评测）。

### Property 1: 助手不改变业务结果

*For any* 进入技师复核的询盘，运行助手前后的路由决策、价格、折扣和库存状态 SHALL 完全相同。

**Validates: Requirements 1.6**

### Property 2: 工具调用预算

*For any* 助手运行，工具调用次数 SHALL NOT 超过 ASSISTANT_MAX_TOOL_CALLS（默认 5），且未通过 Schema 校验的调用 SHALL NOT 被执行。

**Validates: Requirements 1.2, 1.3**

### Property 3: 建议零件属于目录

*For any* 助手输出，suggested_main_part 与 suggested_accessories 中的每个编号 SHALL 存在于零件目录中，否则为空或被丢弃。

**Validates: Requirements 1.4**

### Property 4: 状态往返一致

*For any* 工作流最终状态，deserialize_state(serialize_state(state)) SHALL 与原状态在所有字段上相等。

**Validates: Requirements 4.4**

### Property 5: 追踪完整

*For any* 完成的运行，系统 SHALL 有且只有一条运行记录，并且每个实际执行过的节点 SHALL 有且只有一个节点跨度。

**Validates: Requirements 2.1, 2.2**

### Property 6: 后端等价

*For any* 评测集中的询盘，TOOL_BACKEND=local 与 TOOL_BACKEND=mcp 的路由与报价总额 SHALL 完全相同。

**Validates: Requirements 5.2**

### Property 7: 追问合并

*For any* 追问回复，新运行的输入 SHALL 包含原询盘文本和补充文本，且新运行的 parent_run_id SHALL 等于原运行编号。

**Validates: Requirements 4.3**

### Property 8: 重启后可继续

*For any* 处于 waiting_review 状态的运行，重新创建服务对象后，经理审批或技师复核 SHALL 能成功完成，且结果与未重启时相同。

**Validates: Requirements 4.4**

## Testing Strategy

- **单元测试**（pytest，SQLite，fakeredis）：工具 Schema、AssistantReport 校验、助手循环（使用脚本化的假模型）、Tracer 记录、状态序列化往返、会话过期。
- **接口测试**（FastAPI TestClient）：提交、追问、审批、复核、鉴权、输入校验、错误码。
- **后端一致性测试**：同一组询盘分别通过 LocalBackend 和 MCPBackend 运行，比较路由与金额。
- **评测**（真实模型）：`python -m src.evaluation.runner`，结果写入 `eval/reports/`。
- **部署验证**：`docker compose up` 后访问 /health，并提交示例询盘。
- 所有阶段完成时 pytest 必须无警告。

## Risks

| 风险 | 影响 | 应对 |
|---|---|---|
| 模型的工具调用不稳定 | 助手结果质量下降 | 强制 Schema 校验、调用次数上限、失败降级；评测中单独统计工具选择准确率 |
| 合成手册与真实手册差距大 | 助手依据不代表真实情况 | 手册标注为合成；页面和文档中明确说明 |
| MCP SDK 版本变化 | 集成失败 | 锁定版本；在任务 6.1 先做最小验证 |
| 评测集由作者编写 | 指标可能偏乐观 | 报告注明来源；评测集可扩充但不以指标为目标调整样本 |
| 阶段拖延 | 进度不可控 | 每个阶段有独立验收点，未完成的阶段不进入下一阶段 |

## Effort Estimate

按全职工作日估计，不含第一阶段：

| 阶段 | 工作日 |
|---|---|
| 工具后端抽象与执行追踪 | 2–3 |
| 技师复核助手 | 4–6 |
| 离线评测（含标注 50 条） | 3–4 |
| API、MySQL、Redis | 5–7 |
| MCP 服务化与容器化 | 3–4 |
| 合计 | 17–24 |

估计假设每个阶段结束后都完成验收，且没有 MCP SDK 或模型接口的重大变更。
