# Requirements Document

## Introduction

本规格定义销售询盘自动化系统的第二阶段。第一阶段（demo 清理）已完成，作为本阶段的基线。

第二阶段在现有 PoC 上完成五件事：技师复核助手（Tool Calling）、执行追踪、离线评测、API 与持久化、工具服务化（MCP）与容器化部署。目标是接近生产架构的参考实现，而不是生产系统。系统仍使用模拟数据，不接入真实 ERP/CRM，不包含登录与权限。

设计原则：路由、价格、折扣、是否转人工等业务判断继续由确定性规则完成。大模型工具调用只用于技师复核助手，助手的输出必须经过技师确认后才生效。

## Glossary

- **Workflow（工作流）**：现有的 LangGraph 状态图，共 10 个节点（8 个自动节点、2 个人工节点）。
- **Technician_Assistant（技师复核助手）**：进入技师复核前运行的大模型工具调用循环，负责整理依据并预填技师表单。
- **Tool（工具）**：带 Pydantic 输入 Schema 的业务能力，如适配查询、手册检索。
- **Tool_Backend（工具后端）**：工作流调用工具的统一接口，有本地实现和 MCP 客户端两种实现。
- **Run（运行）**：一条询盘从提交到结束的一次执行，对应一条运行记录。
- **Trace（追踪）**：一次运行中每个节点、每次大模型调用、每次工具调用的记录。
- **Eval_Set（评测集）**：带标注的询盘样本，用于离线回归评测。
- **Session（会话）**：买家补充信息期间的短期上下文，存放在 Redis 中。
- **Review（人工记录）**：经理审批或技师复核的结论，持久化在 MySQL 中。

## Requirements

### Requirement 1: 技师复核助手

**User Story:** 作为技师，我希望在复核前看到系统已经整理好的适配结果、安装规则、改装记录和手册依据，以便更快给出结论。

#### Acceptance Criteria

1. WHEN 一条询盘被路由到技师复核，THE Technician_Assistant SHALL 在技师表单显示之前运行，并可以调用已注册的工具。
2. THE Technician_Assistant SHALL 只能调用以下工具：fitment_lookup、install_rules_lookup、modification_lookup、manual_search。单次运行最多调用 5 次工具，单次工具调用超时 10 秒，整次运行超时 45 秒。
3. WHEN 模型给出的工具参数不符合 Pydantic 输入 Schema，THE Technician_Assistant SHALL 不执行该工具，把校验错误返回给模型，并计入工具调用次数。
4. THE Technician_Assistant SHALL 输出结构化结果，包含：摘要；依据列表（每条依据包含工具名和来源编号）；建议结论（直接安装、需加装配件、需定制、不能装、不确定之一）；建议主零件；建议配件；需要技师确认的问题。建议零件必须存在于零件目录中，否则丢弃。
5. IF 模型调用或工具调用失败、超时或返回格式错误，THEN THE 系统 SHALL 显示不带建议的技师表单，在追踪中记录失败原因，并继续正常流程。
6. THE Technician_Assistant SHALL NOT 修改路由决策、价格或折扣，SHALL NOT 向买家发送任何内容。
7. THE manual_search 工具 SHALL 只检索项目内的手册文档，每条依据附带文档名和章节名。仓库中的手册内容 SHALL 标注为合成内容。

### Requirement 2: 执行追踪

**User Story:** 作为开发者，我希望每次运行都能看到经过了哪些节点、调用了哪些模型和工具、花了多少时间和 token，以便定位问题和评估成本。

#### Acceptance Criteria

1. WHEN 一次运行结束（成功或失败），THE 系统 SHALL 写入一条运行记录，包含询盘文本、路由结果、运行状态、总耗时和总 token 数。
2. THE 追踪 SHALL 为每个节点记录开始时间、耗时和状态；为每次大模型调用记录用途、模型名、prompt token、completion token、耗时和状态；为每次工具调用记录工具名、参数摘要、耗时、状态和错误信息。
3. THE 追踪 SHALL NOT 记录 API 密钥、完整的系统提示词或客户密钥类信息。
4. THE 系统 SHALL 提供按运行编号查询追踪的接口。页面的节点流转图 SHALL 使用同一份追踪数据。

### Requirement 3: 离线评测

**User Story:** 作为项目负责人，我希望用一组带标注的询盘做回归评测，并且只看到真实运行的结果。

#### Acceptance Criteria

1. THE Eval_Set SHALL 包含不少于 50 条询盘。每条询盘 SHALL 标注期望路由和来源（合成或人工编写）。与技师复核助手相关的用例 SHALL 标注期望调用的工具集合。
2. THE 评测运行器 SHALL 计算以下指标：
   - 路由准确率：实际路由与期望路由一致的比例。
   - 任务完成率：路由正确、必需输出完整（报价单含总价，追问单含缺失字段，工单含置信度，审批单含差额）、且没有未处理错误的比例。
   - 工具选择准确率：在有期望工具的用例中，期望工具全部被调用，且没有调用不允许的工具的比例。
   - 平均工具调用次数。
   - 端到端延迟的 p50 和 p95。
   - 总 token 数。
3. THE 评测结果 SHALL 写入带时间戳的报告文件。报告中的数字 SHALL 只来自本次实际运行。
4. WHEN 任一指标低于配置阈值，THE 评测 SHALL 以非零退出码结束。初始阈值为：路由准确率不低于 90%，任务完成率不低于 90%，工具选择准确率不低于 80%。阈值可以在首次运行后调整，调整原因 SHALL 记录在报告中。
5. THE 项目文档 SHALL 只引用评测报告中的实测数字。

### Requirement 4: API 与持久化

**User Story:** 作为集成方，我希望通过 HTTP 接口提交询盘、完成人工环节和追问，并且服务重启后不丢失进行中的任务。

#### Acceptance Criteria

1. THE 系统 SHALL 提供以下接口：提交询盘、查询运行结果、查询追踪、经理审批、技师复核、追问回复、健康检查。
2. THE 系统 SHALL 使用 MySQL 持久化运行记录、追踪记录、大模型调用记录、工具调用记录和人工记录。
3. THE 系统 SHALL 使用 Redis 保存追问会话（原询盘和已补充内容的合并文本、轮次），TTL 为 24 小时。WHEN 买家通过追问回复接口补充信息，THE 系统 SHALL 合并文本后重新运行，并以原运行编号作为父运行编号写入新的运行记录。
4. WHILE 一次运行处于等待经理审批或技师复核的状态，THE 系统 SHALL 把运行状态保存在 MySQL 中。服务重启后，审批或复核 SHALL 仍能完成。
5. IF Redis 不可用，THEN 追问回复接口 SHALL 返回 503；其他接口 SHALL 继续正常工作。IF 追问会话已过期，THEN 追问回复接口 SHALL 返回 410，并提示重新提交询盘。
6. IF MySQL 不可用，THEN 接口 SHALL 返回 503。在数据写入成功之前，接口 SHALL NOT 返回成功。
7. THE 询盘输入 SHALL 校验：去除首尾空白后不能为空，长度不超过 2000 个字符，否则返回 422。
8. WHERE 配置了 API_KEY，THE 写入类接口（提交、审批、复核、追问回复）SHALL 要求请求头 X-API-Key 与之一致，否则返回 401。未配置 API_KEY 时 SHALL 不启用鉴权，且文档中 SHALL 标明该情况仅适用于演示环境。
9. THE 大模型调用 SHALL 设置 30 秒超时。超时或服务端 5xx 错误 SHALL 最多重试 2 次，并使用指数退避。

### Requirement 5: 工具服务化

**User Story:** 作为平台开发者，我希望工具可以独立部署和替换，工作流不需要知道工具在哪里运行。

#### Acceptance Criteria

1. THE 系统 SHALL 通过 MCP Server 暴露以下 7 个工具：fitment_lookup、install_rules_lookup、modification_lookup、manual_search、customer_history、inventory_pricing、report_generation。
2. THE 工作流 SHALL 通过 Tool_Backend 接口调用工具。配置 TOOL_BACKEND 为 local 或 mcp 即可切换实现。在同一组测试询盘上，两种实现的路由结果和报价金额 SHALL 完全一致。
3. THE 系统 SHALL 通过 DATA_SOURCE 选择数据来源。DATA_SOURCE 为 mock 时使用模拟数据。DATA_SOURCE 为 prod 时，若生产适配器未实现，系统 SHALL 启动失败并给出明确错误，SHALL NOT 静默回退到模拟数据。
4. THE 工具的输入 Schema SHALL 由 Pydantic 模型生成，MCP 中的工具描述 SHALL 与之保持一致。

### Requirement 6: 容器化与部署

**User Story:** 作为部署人员，我希望用一条命令启动全部服务，并且镜像中不包含任何密钥。

#### Acceptance Criteria

1. THE 项目 SHALL 提供 Dockerfile 用于构建 API 镜像。镜像 SHALL NOT 包含 .env 文件、虚拟环境或缓存文件，相关规则 SHALL 写入 .dockerignore。
2. THE docker-compose 配置 SHALL 启动 api、mcp、mysql、redis 四个服务，每个服务 SHALL 配置健康检查。
3. WHEN 执行 `docker compose up` 且全部服务健康后，GET /health SHALL 返回 200，并且 SHALL 能通过 API 提交一条示例询盘并得到结果。
4. THE 密钥 SHALL 只通过环境变量或本地 .env 文件注入，SHALL NOT 出现在代码、镜像或文档中。
5. THE 部署 SHALL 使用真实大模型和 MCP 后端完整跑一次离线评测，并保存报告。
6. THE README SHALL 列出与生产系统的差距，至少包括：模拟数据、未接入真实 ERP/CRM、无完整权限体系、单实例部署、评测集规模。

### Requirement 7: 质量与交付

**User Story:** 作为项目负责人，我希望每个阶段结束时仓库都处于可运行、可验证的状态。

#### Acceptance Criteria

1. THE 每个阶段完成时，pytest SHALL 全部通过且没有警告。
2. THE 第一阶段基线中的 26 项工具测试 SHALL 持续通过。
3. THE 新增的外部依赖 SHALL 在 requirements.txt 中锁定版本。
4. THE 仓库 SHALL NOT 包含真实密钥、.env 文件或数据库文件。

### Requirement 8: 非目标

**User Story:** 作为项目负责人，我希望明确本阶段不做什么，避免范围蔓延。

#### Acceptance Criteria

1. THE 本阶段 SHALL NOT 接入真实 ERP、CRM 或承运商接口。
2. THE 本阶段 SHALL NOT 实现登录、角色权限和多租户。
3. THE 本阶段 SHALL NOT 实现高可用集群和自动扩缩容。
4. THE 本阶段 SHALL NOT 实现监控告警平台（如 Prometheus、Grafana）。
5. THE 本阶段 SHALL NOT 使用 LangSmith 作为追踪后端。追踪使用项目内的表实现，后续可以导出。
6. THE 本阶段 SHALL NOT 升级 LangGraph 版本。除非实测证明必须升级，否则保持当前版本；如需升级，SHALL 作为单独变更处理。
7. THE 本阶段 SHALL NOT 实现英文报价单和英文追问话术。这是第一阶段报告中列出的待办。
8. THE 本阶段 SHALL NOT 包含数据清洗。该工作由同事完成，不在本仓库中。
