# Requirements Document

## Introduction

本规格定义销售与客户服务流程自动化 Agent 系统的第二阶段，目标是在第一阶段 PoC 的基础上尽可能接近一个可演示、可度量、接近生产架构的系统。

第一阶段（demo 清理）已完成，是本阶段的基线。本阶段覆盖以下能力：

- 基于 LangGraph 的有状态 Agent 运行时，按任务类型在确定性工作流与 LLM 工具调用之间选择。
- 8 个带 Pydantic Schema 的业务工具，通过 MCP Server 暴露，并支持本地 mock、测试环境和生产接口三种数据源。
- 结构化状态、重试、降级、超时和人工接管。
- Redis 保存短期会话，MySQL 保存执行记录与业务数据。
- 追踪（模型调用、工具调用、状态迁移、失败节点、token、延迟），并可选导出到 LangSmith。
- 覆盖 6 类任务的离线评测，报告 Tool Selection Accuracy、Task Completion Rate、平均工具调用次数和端到端延迟。
- FastAPI 服务与 Docker 部署。

明确排除：数据清洗；大规模数据处理与生产量级的运行；对真实 ERP、CRM 的对接（生产接口只实现到可配置、可契约测试的程度）。

**指标口径。** 任何对外引用的数字（任务完成率、工具选择准确率、平均工具调用次数、延迟、处理时间）只能来自本项目评测脚本的实际运行结果，并注明样本来源（合成样本）。本规格不设定"必须达到某个数字"的结果目标，只设定达标阈值，实测值如果低于阈值，需要先改进系统或调整阈值并说明理由，不能只改报告。

## Glossary

- **Task_Type（任务类型）**：6 类典型任务之一，由确定性规则从询盘中判定。
- **Execution_Mode（执行模式）**：`workflow`（确定性节点）或 `agent`（LLM 工具调用循环）。由 Task_Type 决定。
- **Router（路由器）**：根据确定性规则输出 Task_Type 与 Execution_Mode 的纯函数。
- **Agent_Subgraph（Agent 子图）**：用 LangGraph 实现的工具调用循环，包含模型调用、工具执行、结束三类节点，通过条件边控制循环与终止。
- **Tool（工具）**：带 Pydantic 输入与输出 Schema 的业务能力，共 8 个。
- **Tool_Backend（工具后端）**：工作流调用工具的接口，实现为本地调用或 MCP 客户端。
- **Data_Source（数据源）**：工具读取业务数据的接口，实现为 mock（本地 JSON）、test（测试业务 API）、prod（生产业务 API，按配置连接）。
- **Trace（追踪）**：一次运行中的节点、状态迁移、模型调用、工具调用和失败记录。
- **Eval_Set（评测集）**：60 条带标注的合成询盘，每类任务 10 条。由项目作者编写，不代表真实询盘的分布。
- **Takeover_Task（人工接管任务）**：Agent 与降级都无法完成时，生成的需要人处理的任务记录。
- **Session（会话）**：买家补充信息期间的短期上下文，保存在 Redis 中，有过期时间。
- **Run（运行）**：一条询盘从提交到结束的一次执行。

## Requirements

### Requirement 1: 任务路由与执行模式选择

**User Story:** 作为系统设计者，我希望系统根据任务类型决定用确定性工作流还是 LLM 工具调用，并且相同的输入总是得到相同的选择。

#### Acceptance Criteria

1. THE Router SHALL 将每条询盘判定为以下 6 类 Task_Type 之一：标准报价、参数缺失追问、多件组合报价、折扣审批、非标改装复核、客户分析与报告。
2. THE Router SHALL 是纯函数：相同的询盘文本与相同的提取结果 SHALL 产生相同的 Task_Type 与 Execution_Mode。
3. THE Router SHALL 为以下 Task_Type 选择 `workflow` 模式：标准报价、参数缺失追问、多件组合报价、折扣审批。为以下 Task_Type 选择 `agent` 模式：非标改装复核、客户分析与报告。
4. THE 系统 SHALL 把 Task_Type、Execution_Mode 与判定依据写入追踪记录。
5. IF 询盘无法判定为任何 Task_Type，THEN THE 系统 SHALL 进入参数缺失追问；IF 追问也无法生成，THEN THE 系统 SHALL 创建 Takeover_Task。

### Requirement 2: Agent 运行时

**User Story:** 作为开发者，我希望工具调用循环由 LangGraph 的条件路由控制，每一次循环和终止都有明确的原因。

#### Acceptance Criteria

1. THE Agent_Subgraph SHALL 包含模型调用节点、工具执行节点和结束节点，并通过条件边决定下一步：有工具调用则进入工具执行节点，模型给出最终结果则进入结束节点，超时或最终回合失败则进入降级节点。
2. THE Agent_Subgraph SHALL 只能调用所属 Task_Type 的允许工具列表中的工具：非标改装复核允许 fitment_lookup、install_rules_lookup、modification_lookup、manual_search；客户分析与报告允许 customer_history、sales_analysis、report_generation。
3. THE Agent_Subgraph SHALL 限制每次运行实际执行的工具调用次数（默认 6 次，可配置；4 个计划调用加 2 次余量）、单次工具调用超时（10 秒）和整次运行超时（45 秒）。工具调用次数只限制工具执行，不限制最终回合。
4. WHEN 工具参数不符合输入 Schema，THE Agent_Subgraph SHALL 不执行该工具，将校验错误返回模型，并计入调用次数。
5. THE Agent_Subgraph 的最终输出 SHALL 通过输出 Schema 校验；校验失败视为一次模型失败。
6. THE 系统 SHALL 记录 Agent_Subgraph 的每次状态迁移，包括从哪个节点到哪个节点、原因和时间。
7. WHEN 模型请求的工具与一次已成功执行的调用的工具名和参数完全相同，THE Agent_Subgraph SHALL 不再执行该工具，而是把已有结果返回模型，且该请求不计入工具调用次数。若一个回合的工具请求全部是重复调用，THE Agent_Subgraph SHALL 把下一次模型调用作为最终回合（不携带工具 Schema），使循环必然结束。
8. WHEN 工具调用次数已用尽，THE Agent_Subgraph SHALL 发起一次不携带工具 Schema 的模型调用，让模型只根据已有工具结果给出最终输出。若该回合中模型仍请求工具，THE Agent_Subgraph SHALL 将其视为输出未通过校验。

### Requirement 3: 业务工具

**User Story:** 作为平台开发者，我希望每个业务能力都是一个有明确输入输出 Schema 的工具，并且可以被模型和工作流同样调用。

#### Acceptance Criteria

1. THE 系统 SHALL 提供 8 个业务工具：fitment_lookup（车型与零件适配）、install_rules_lookup（安装前置条件与必配件）、modification_lookup（已知改装记录）、manual_search（安装手册检索）、inventory_pricing（库存与阶梯价格）、customer_history（客户历史、等级、物流）、sales_analysis（客户采购分析）、report_generation（报告生成）。
2. EACH 工具 SHALL 有 Pydantic 输入模型和输出模型，工具描述 SHALL 由这些模型生成。
3. THE sales_analysis 工具 SHALL 基于订单数据计算订单数、累计金额、平均单价、高频零件、复购间隔等指标，计算过程 SHALL 不使用大模型。
4. THE report_generation 工具 SHALL 按报告类型（客户分析报告、报价单、追问单）套用模板生成内容，内容中的数字 SHALL 来自前面工具的结果。
5. THE 价格计算 SHALL 只由 inventory_pricing 工具及工作流中的确定性节点完成，任何工具或模型输出都不得直接修改价格。

### Requirement 4: 数据源与工具后端切换

**User Story:** 作为部署人员，我希望通过配置在本地模拟数据、测试业务接口和生产业务接口之间切换，而不改代码。

#### Acceptance Criteria

1. THE 系统 SHALL 通过配置项 DATA_SOURCE 选择数据源：`mock` 读取本地 JSON；`test` 通过 HTTP 访问测试业务 API，该 API 的数据来自 MySQL；`prod` 通过 HTTP 访问 BUSINESS_API_URL 指定的生产业务 API。
2. WHEN DATA_SOURCE 为 `prod` 且 BUSINESS_API_URL 未设置或无法连接，THEN THE 系统 SHALL 启动失败或返回明确的错误，SHALL NOT 静默回退到 mock 数据。
3. THE 测试业务 API SHALL 提供与 prod 相同的接口契约（OpenAPI 描述），并由 mock、test 两种数据源通过同一套契约测试。
4. THE 系统 SHALL 通过配置项 TOOL_BACKEND 选择工具后端：`local` 直接调用工具，`mcp` 通过 MCP 客户端调用工具。
5. THE 系统 SHALL 提供脚本将 mock_data 中的 JSON 导入 MySQL，供测试业务 API 使用。该脚本只做格式转换和导入，不做数据清洗。

### Requirement 5: MCP 服务

**User Story:** 作为平台开发者，我希望业务工具可以作为独立的 MCP 服务运行，Agent 只依赖工具协议，不依赖具体实现。

#### Acceptance Criteria

1. THE 系统 SHALL 提供 MCP Server，暴露全部 8 个业务工具，工具名称、描述和输入 Schema 与本地工具一致。
2. WHEN TOOL_BACKEND 为 `mcp`，THE 工作流与 Agent_Subgraph SHALL 通过 MCP 客户端调用工具，结果 SHALL 与 `local` 模式一致。
3. THE 评测 SHALL 在 `local` 与 `mcp` 两种后端下各运行一次，路由、任务类型和报价金额 SHALL 完全一致。

### Requirement 6: 可靠性：重试、降级、超时与人工接管

**User Story:** 作为运营负责人，我希望系统在模型或工具出错时仍然给出可处理的结果，并且不会悄悄丢失任务。

#### Acceptance Criteria

1. THE 大模型调用 SHALL 设置 30 秒超时；超时或服务端 5xx 错误 SHALL 最多重试 2 次，使用指数退避。
2. WHEN Agent_Subgraph 因模型失败、工具失败、超时或输出校验失败（包括工具预算用尽后的最终回合）而无法完成，THE 系统 SHALL 进入降级节点：使用确定性模板生成结果（非标改装复核降级为带"需人工复核"说明的技师工单；客户分析降级为只含确定性指标的报告），并在追踪中记录失败节点与原因。
3. IF 降级结果仍无法生成，THEN THE 系统 SHALL 创建 Takeover_Task，记录原始询盘、失败原因和当前状态，并把运行状态设为 `waiting_takeover`。
4. THE Takeover_Task SHALL 可以通过 API 查询和关闭，关闭时记录处理人与处理说明。
5. THE 系统 SHALL NOT 在任何失败情况下返回没有依据的报价或结论。

### Requirement 7: 状态与持久化

**User Story:** 作为开发者，我希望运行状态是结构化的，并且重启服务后进行中的任务不丢失。

#### Acceptance Criteria

1. THE 工作流状态 SHALL 使用 Pydantic 或 TypedDict 定义，包含任务类型、执行模式、工具结果、Agent 输出、运行状态和执行轨迹。
2. THE 系统 SHALL 使用 MySQL 保存：运行记录、运行状态快照、追踪事件、模型调用记录、工具调用记录、人工记录（审批与复核）、Takeover_Task，以及业务数据（零件、客户、订单、适配与安装规则）。
3. THE 系统 SHALL 使用 Redis 保存追问会话（原询盘、合并后的补充文本、轮次），TTL 为 24 小时。
4. WHILE 一次运行处于 `waiting_review` 或 `waiting_takeover` 状态，服务重启后 SHALL 仍能完成审批、复核或关闭接管任务，结果与未重启时一致。
5. IF Redis 不可用，THEN 追问回复接口 SHALL 返回 503；其他接口 SHALL 正常工作。IF 会话已过期，THEN 追问回复接口 SHALL 返回 410。

### Requirement 8: 追踪与可观测

**User Story:** 作为开发者，我希望每次运行都能看到模型调用、工具调用、状态迁移、失败节点、token 消耗和每一步的耗时。

#### Acceptance Criteria

1. THE 追踪 SHALL 为每个节点记录开始时间、耗时和状态；为每次模型调用记录模型名、prompt token、completion token、耗时和状态；为每次工具调用记录工具名、参数摘要、耗时、状态和错误信息；为每次状态迁移记录来源、目标和原因。
2. THE 追踪 SHALL 标记失败节点。一次运行失败时，追踪 SHALL 包含失败节点、错误类型和错误信息。
3. THE 追踪 SHALL NOT 记录 API 密钥或完整系统提示词。
4. WHERE LANGSMITH_API_KEY 已配置，THE 系统 SHALL 把模型调用、工具调用和节点执行同时发送到 LangSmith；未配置时 SHALL 不影响其他功能。
5. THE 系统 SHALL 提供按运行编号查询追踪的接口，页面的节点流转图 SHALL 使用同一份追踪数据。

### Requirement 9: 离线评测

**User Story:** 作为项目负责人，我希望用一组带标注的典型任务评估系统，并且评估结果可以重复运行。

#### Acceptance Criteria

1. THE Eval_Set SHALL 包含 60 条合成询盘，每类 Task_Type 10 条。样本由项目作者编写，为合成数据，不代表真实询盘的分布；报告与文档 SHALL 注明该限制。每条 SHALL 标注期望 Task_Type、期望路由、期望输出要素；agent 模式的用例 SHALL 额外标注期望调用的工具集合（至少一个）。
2. THE 评测 SHALL 计算以下指标，并按 Task_Type 分组汇总：
   - 路由准确率：实际路由与期望路由一致的比例。
   - Task Completion Rate：路由正确、期望输出要素全部存在、没有未处理错误的比例。
   - Tool Selection Accuracy：在有期望工具的用例中，期望工具全部被调用，且没有调用允许列表之外工具的比例。
   - 平均工具调用次数。
   - 端到端延迟的 p50 与 p95，以及每类任务的平均耗时。
   - 模型调用的总 prompt token 与 completion token。
3. THE 评测 SHALL 同时输出 `local` 与 `mcp` 两种后端的结果，并比较两者的一致性。
4. THE 评测报告 SHALL 写入带时间戳的文件，包含样本来源、运行环境、模型名和阈值。报告中的数字 SHALL 只来自本次运行。
5. WHEN 任一指标低于阈值，THE 评测 SHALL 以非零退出码结束。初始阈值：路由准确率 ≥ 90%，Task Completion Rate ≥ 90%，Tool Selection Accuracy ≥ 85%。
6. THE 项目文档 SHALL 只引用评测报告中的数字，并注明样本为合成样本。

### Requirement 10: API 服务

**User Story:** 作为集成方，我希望通过 HTTP 接口提交询盘、查看结果、完成人工环节和处理接管任务。

#### Acceptance Criteria

1. THE 系统 SHALL 提供以下接口：提交询盘、查询运行结果、查询追踪、追问回复、经理审批、技师复核、查询与关闭 Takeover_Task、健康检查、OpenAPI 文档。
2. THE 询盘输入 SHALL 去除首尾空白后非空，且不超过 2000 个字符，否则返回 422。
3. WHERE API_KEY 已配置，THE 写入类接口 SHALL 要求请求头 X-API-Key 与之一致，否则返回 401。
4. WHEN MySQL 不可用，THE 接口 SHALL 返回 503，且在数据写入成功前 SHALL NOT 返回成功。
5. THE 健康检查 SHALL 报告 MySQL、Redis、工具后端和数据源的连通状态。

### Requirement 11: 性能与容量验证

**User Story:** 作为项目负责人，我希望知道服务在本机上的吞吐和延迟，并且不把它当作生产容量的承诺。

#### Acceptance Criteria

1. THE 系统 SHALL 提供压力测试脚本，在指定并发下提交一组询盘，记录吞吐（请求/秒）、p50 与 p95 延迟、错误率。
2. THE 压力测试 SHALL 同时测量两种模式：纯工作流模式（不调用模型）与包含模型调用的模式。
3. THE 压力测试报告 SHALL 注明运行机器、并发数、样本数，且 SHALL NOT 根据测试结果推算生产环境的周处理量。

### Requirement 12: 部署

**User Story:** 作为部署人员，我希望用一条命令启动全部服务，并且镜像中没有任何密钥。

#### Acceptance Criteria

1. THE 项目 SHALL 提供 Dockerfile 构建 API 镜像；镜像 SHALL NOT 包含 .env、虚拟环境或缓存文件。
2. THE docker-compose SHALL 启动 api、mcp、business-api、mysql、redis 五个服务，每个服务配置健康检查。
3. WHEN `docker compose up` 且服务健康后，THE 系统 SHALL 满足：GET /health 返回 200；通过 API 提交一条示例询盘得到结果；评测脚本可在容器内运行。
4. THE 密钥 SHALL 只通过环境变量或本地 .env 注入，SHALL NOT 出现在代码、镜像或文档中。

### Requirement 13: 质量、交付与指标口径

**User Story:** 作为项目负责人，我希望仓库在每个阶段结束时都可以运行、可以验证，并且对外的描述与实现一致。

#### Acceptance Criteria

1. THE 每个阶段结束时 pytest SHALL 全部通过且没有警告。
2. THE 第一阶段基线中的 26 项工具测试 SHALL 持续通过。
3. THE 新增依赖 SHALL 在 requirements.txt 中锁定版本。
4. THE 仓库 SHALL NOT 包含真实密钥、.env 文件或数据库文件。
5. THE README 与项目报告中的每一项描述 SHALL 能对应到仓库中的代码、测试或评测报告。涉及数量的描述（工具数、任务类型数）SHALL 与实现一致。
6. THE 项目报告 SHALL NOT 包含以下未经实测的数字：每周处理量、完成率、处理时间的改善幅度。这些数字只在有对应的实测报告后才可以写入，并 SHALL 注明测量方法和样本来源。

### Requirement 14: 非目标

**User Story:** 作为项目负责人，我希望明确本阶段不做什么，避免范围蔓延。

#### Acceptance Criteria

1. THE 本阶段 SHALL NOT 包含数据清洗，以及生产数据的导入与校验。
2. THE 本阶段 SHALL NOT 包含大规模数据处理，以及生产量级的持续运行。
3. THE 本阶段 SHALL NOT 对接真实 ERP、CRM 或承运商系统。prod 数据源只实现到可配置、契约测试和错误处理的程度。
4. THE 本阶段 SHALL NOT 包含登录、角色权限和多租户。
5. THE 本阶段 SHALL NOT 包含高可用集群、自动扩缩容和监控告警平台。
6. THE 本阶段 SHALL NOT 升级 LangGraph 版本。除非任务 0.2 的验证证明当前版本无法满足需求，否则保持现有版本；如需升级，SHALL 作为单独变更处理。
7. THE 本阶段 SHALL NOT 包含英文报价单和英文追问话术。
