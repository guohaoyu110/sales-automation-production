# 销售询盘自动化系统

## 1. 项目是什么

这是一家经典车（老爷车）改装零件公司的询盘处理系统。输入是买家发来的一条询盘。输出是以下五类之一：报价单草稿、追问话术、折扣审批申请、技师工单，或客户分析报告。系统使用的客户、库存、价格、适配和订单数据都是模拟数据，放在 `mock_data/` 中。离线评测的样本由项目作者编写，是合成数据，不代表真实询盘的分布。

## 2. 核心链路

每条询盘先进入 `router`。`router` 是纯规则函数，不调用模型。它按优先级判定任务类型和执行模式（`workflow` 或 `agent`），判定结果写入状态和追踪记录。

```
询盘
 └─ router                                       规则判定任务类型和模式
     ├─ analysis_report ─► analysis_agent_entry ─► 客户分析 Agent ─► 报告 / 降级报告 / 接管
     ├─ followup ────────► followup ─────────────────────────────► 追问话术 / 接管
     └─ standard_quote、multi_part、discount_approval、nonstandard_review
          └─ parameter_extraction                 大模型提取，失败时用规则
               └─ completeness_check ── 缺参数 ──► generate_final_output
                    └─ customer_query ─► knowledge_query ─► confidence_check
                         ├─ 非标改装或置信度低 ─► generate_final_output ─► technician_assist（技师复核 Agent）
                         └─ 合格
                              └─ inventory_check ─► discount_check ─► generate_final_output
```

图中共 13 个节点，名称与 `src/agent/graph.py` 一致。`generate_final_output` 按路由生成对应的输出：报价单（`normal_quote`）、追问话术（`ask_followup`）、技师工单（`tech_review`）或审批单（`human_approval`）。复购询盘中的客户编号找不到历史订单时，`customer_query` 也会进入 `generate_final_output`，生成要求确认客户编号的追问。

`customer_query` 和 `knowledge_query` 仍调用第一阶段的工具模块，不经过工具后端。`inventory_check` 通过 `TOOL_BACKEND` 选择的后端调用 `inventory_pricing`。

## 3. Agent 用在哪里，为什么

系统只在两处使用 agent。

| 位置 | 触发条件 | Agent 可以调用的工具 |
|---|---|---|
| 技师复核助手（`technician_assist`） | 非标改装，路由到技师复核 | `fitment_lookup`、`install_rules_lookup`、`modification_lookup`、`manual_search` |
| 客户分析（`analysis_agent_entry`） | 询盘要求分析或报告，且询盘中有客户编号 | `customer_history`、`sales_analysis`、`report_generation` |

询盘中没有客户编号时，客户分析不运行 agent，系统只生成要求提供客户编号的追问。

技师复核助手的输出只用于预填技师表单，不能改变路由、价格、折扣或库存。客户分析报告由 `report_generation` 模板生成，报告中的数字只能来自工具的结果。

**为什么用 agent。** 两处需要的证据随情况变化。非标改装要查适配、安装前置条件、改装记录和手册。查哪几项、按什么顺序查，取决于具体车型。客户分析要看的指标取决于客户问的问题。因此让模型决定调用哪些工具。

这些限制和检查组成 agent harness，即包在模型外面的运行框架：模型提出动作，harness 执行、限制、校验和记录。代码对模型的选择加了以下限制，这些限制都由代码检查，不靠提示词：

- 允许列表：不在列表中的工具不会执行。
- 调用预算：默认最多 6 次。执行的调用和被拒绝的调用都计入。预算用完后，模型有一次不带工具的最终回合。
- 重复调用：同一工具、同一参数且之前已成功的调用，返回已有结果，不执行，不计入预算。
- 超时：单个工具 10 秒，整次运行 45 秒，单次模型调用 30 秒。
- 重试：模型超时或返回 5xx 时最多重试 2 次，间隔 1 秒和 2 秒。
- 输出校验：最终输出必须符合 Pydantic 模型。技师助手的输出没有路由、价格、折扣和库存字段，多出的字段会被拒绝。
- 配件代码校验：预填的配件代码（包括 `findings`、`manual_refs` 和 `notes` 中的代码）必须逐字出现在本次运行某个成功工具的输出中，否则整个预填被拒绝。
- 降级：技师助手失败时，生成带"需人工复核"说明的技师工单。工单只列出已经返回的资料，不给价格和建议。客户分析失败时，代码直接调用 `customer_history`、`sales_analysis` 和 `report_generation`（不经过模型），生成只含确定性指标的报告，状态为 `degraded`。
- 接管：降级也失败时，状态变为 `waiting_takeover`，不返回报价或结论。

**模型不决定的内容。** 价格、折扣、毛利红线、路由和库存由确定性节点和工具计算。模型的输出不能修改这些结果。

**模型的其他用途。** 参数提取是另一处模型调用。每条走参数提取节点的询盘调用一次，没有重试。追问话术、报价单、审批单和技师工单都由模板生成，不调用模型。

**实际情况。** 目前的样本中，agent 的工具调用顺序是固定的。技师助手按允许列表的顺序调用工具，客户分析总是依次调用 `customer_history`、`sales_analysis` 和 `report_generation`。最近一次真实运行（8.10）中，案例 10 和 21 都多次调用了 `manual_search`。也就是说，现在一段固定脚本也能完成同样的工作。agent 的价值在于证据不足时可以改变调用顺序。这一点还没有在更大的样本上验证。

## 4. 与第一阶段 demo 的区别

| 项目 | 第一阶段 demo | 当前版本 |
|---|---|---|
| 入口和路由 | 参数提取后直接进入流程 | `router` 按规则判定 6 类任务和执行模式 |
| 工作流节点 | 8 个自动节点 | 13 个图节点，包括 router、追问、接管、分析入口和技师助手 |
| agent | 无 | 2 处：技师复核助手、客户分析 |
| 工具 | 4 个（知识、库存、客户、报告） | 8 个，每个都有 Pydantic 输入和输出模型 |
| 数据 | 本地 JSON | 数据源协议：`mock`（本地 JSON）；`test` 和 `prod` 通过 HTTP 访问 `BUSINESS_API_URL`，test 的业务 API 数据在 MySQL 中 |
| 工具后端 | 节点直接调用工具函数 | `local`（本进程内）或 `mcp`，由 `TOOL_BACKEND` 选择 |
| MCP | 无 | 服务端提供 8 个工具，支持 stdio 和 streamable-http |
| 追踪 | 节点轨迹文字 | 结构化事件：节点进入和退出、状态迁移、模型调用、工具调用、失败 |
| 评测 | 12 条，结果显示在页面侧边栏 | 25 条，运行器记录路由、任务完成、工具选择、token 和延迟，报告写入 `eval/reports/` |
| 测试 | 26 项工具测试 | 623 项通过，2 项跳过（最近一次运行） |
| 密钥 | `.env` | `.env`；部署到 Streamlit 时使用 Secrets |

## 5. 以后加功能时改哪里

### 新增一个工具

1. `src/tools/schemas.py`：加输入模型（设置 `extra="forbid"`）和输出模型。
2. `src/tools/`：加实现模块。
3. `src/runtime/tool_specs.py`：在 `TOOL_SPECS` 中加入名称、输入适配器和描述。模型看到的工具说明来自这里。
4. `src/runtime/tool_invoker.py`：在 `IMPLEMENTATIONS` 中加一行。工具实际执行时查的是这张表，缺这一行时调用会返回 `ToolNotFound`。
5. `src/runtime/policy.py`：如果 agent 要用这个工具，把它加入对应任务类型的 `ALLOWED_TOOLS`。
6. MCP 服务端的工具列表从 `TOOL_SPECS` 生成（`src/mcp_server/server.py` 的 `tool_definitions`），新工具会出现在列表中。执行仍走第 4 步的 `IMPLEMENTATIONS`。
7. 测试：在 `tests/test_tool_schemas.py` 中补充 schema 测试，并把新工具名加入 `tests/test_mcp_server.py` 的 `EXPECTED_TOOLS`。

### 新增一种任务类型

1. `src/routing/features.py`：加关键词。
2. `src/routing/router.py`：在 `TaskType` 中加枚举值，在 `TASK_LABELS` 和 `MODE_BY_TASK` 中加对应条目，在 `_RULES` 中按优先级加规则。
3. `src/agent/graph.py`：在 `create_agent_graph` 中 `router` 的条件边映射里加一行，指向新节点或已有节点。如果新增节点，还要加 `add_node` 和边。
4. 如果新类型使用 agent，还要改 `src/runtime/policy.py`（允许列表）、`src/runtime/outputs.py`（`VALIDATORS`）、`src/runtime/assistants.py`（提示词和入口）和 `src/runtime/degrade.py`（降级模板）。
5. `src/evaluation/cases.py` 和 `eval/expected_cases_v2.md`：先写入期望的任务类型、路由、终态和工具，再运行系统。

### 新增 agent 步骤或新助手

- 子图的节点和边在 `src/runtime/subgraph.py`。
- 助手的入口和提示词在 `src/runtime/assistants.py`。
- 输出模型和校验在 `src/runtime/outputs.py`。
- 降级文字在 `src/runtime/degrade.py`。
- 子图的测试在 `tests/test_runtime_subgraph.py`。

### 新增数据源，或改数据文件

- 数据源协议和实现：`src/datasource/protocol.py`、`src/datasource/mock.py`、`src/datasource/http.py`。选择逻辑在 `src/datasource/factory.py`。
- 业务 API 和数据库：`business_api/`。导入脚本是 `scripts/seed_mysql.py`，每次运行都会替换六张业务表的内容。
- 契约：`contracts/business_api.openapi.json`，用 `scripts/export_openapi.py` 重新导出。测试会比对提交的文件和重新生成的结果。
- 修改 `mock_data/` 中的文件后，`MockDataSource` 会在下次调用时重新加载。`test` 数据源读的是 MySQL，需要重新运行 `scripts/seed_mysql.py`。

### 新增业务规则（价格、阈值）

- 阈值和系数在 `src/utils/config_manager.py` 中，由环境变量设置，例如 `BULK_THRESHOLD`、`BULK_DISCOUNT`、`MARGIN_REDLINE`、`CONFIDENCE_THRESHOLD`。
- 价格计算在 `src/tools/inventory_pricing.py`。
- 价格和库存数据在 `mock_data/inventory_pricing.json`。其中的 `margin_redline` 字段目前没有被运行路径读取，修改它不会改变红线。
- 规则变化前，先更新期望值（`src/evaluation/cases.py` 和 `eval/expected_cases_v2.md`），再运行评测。

### 新增 skill（开发经验）

`skills/` 里是开发经验说明，不属于运行时（见 `skills/README.md`）。新增时从 `skills/TEMPLATE/SKILL.md` 复制一份，并参考 `skills/data-consistency-audit/SKILL.md` 中的数据检查方法。

## 6. 运行方式

创建环境并安装依赖：

```bash
python3.11 -m venv venv
venv/bin/python -m pip install -r requirements.txt
venv/bin/python -m pip install -r requirements-dev.txt   # 运行测试时安装
cp .env.example .env                                     # 然后在 .env 中填入自己的值
```

| 用途 | 命令 | 说明 |
|---|---|---|
| 测试 | `venv/bin/python -m pytest -q -W error` | 不调用模型 |
| 界面 | `venv/bin/python -m streamlit run app.py` | 默认使用 `mock` 数据和 `local` 工具后端 |
| 默认评测 | `venv/bin/python -m src.evaluation.runner` | 规则提取，agent 模型为桩，不调用网络，不写文件 |
| 真实模型评测 | `venv/bin/python -m src.evaluation.runner --real-model --write-report` | **调用 DeepSeek API，会产生费用**。报告写入 `eval/reports/` |
| 业务 API | `venv/bin/python -m uvicorn business_api.app:create_app --factory --port 8001` | 需要 `MYSQL_URL` 和可用的 MySQL |
| 导入业务数据 | `venv/bin/python scripts/seed_mysql.py` | 需要 `MYSQL_URL`，会替换六张业务表的内容 |
| 导出 API 契约 | `venv/bin/python scripts/export_openapi.py` | 不需要 MySQL，会更新 `contracts/business_api.openapi.json` |
| MCP 服务（stdio） | `venv/bin/python -m src.mcp_server` | 通常由客户端启动。直接运行时会等待标准输入 |
| MCP 服务（HTTP） | `venv/bin/python -m src.mcp_server --transport streamable-http --port 8000` | 端点为 `/mcp`。使用时设置 `TOOL_BACKEND=mcp` 和 `MCP_SERVER_URL=http://127.0.0.1:8000/mcp` |

## 7. 环境变量

| 变量 | 默认值 | 用途 |
|---|---|---|
| `DATA_SOURCE` | `mock`（未设置或为空） | 数据来源。`mock` 读取 `mock_data/`；`test` 和 `prod` 读取 `BUSINESS_API_URL` 指向的业务 API。其他值会报配置错误，不回退到 mock。 |
| `TOOL_BACKEND` | `local`（未设置或为空） | 工具后端。`local` 在本进程内调用工具，`mcp` 通过 MCP 调用。其他值会在创建工作流时报错。 |
| `BUSINESS_API_URL` | 无 | 业务 API 地址，例如 `http://127.0.0.1:8001`。`DATA_SOURCE` 为 `test` 或 `prod` 时必填。未设置或不是 http(s) 地址时创建数据源失败。 |
| `MCP_SERVER_URL` | 无 | 只在 `TOOL_BACKEND=mcp` 时有效。未设置时，后端以 stdio 启动子进程 `python -m src.mcp_server`。设置后使用 streamable-http，例如 `http://127.0.0.1:8000/mcp`。 |
| `MYSQL_URL` | 无 | 业务 API 和 `scripts/seed_mysql.py` 的数据库连接串。未设置时两者都会报错。日志和追踪中不显示其值。 |
| `OPENAI_API_KEY` | 空 | 大模型密钥。为空时不发送请求：参数提取退回规则，agent 降级。 |
| `OPENAI_API_BASE` | `https://api.openai.com/v1` | OpenAI 兼容接口的地址。本项目使用 DeepSeek，需要设为 DeepSeek 的地址（见 `DEPLOY.md` 第 4 节）。 |
| `OPENAI_MODEL` | `gpt-4` | 模型名。本项目使用 DeepSeek 时设为 DeepSeek 的模型名。最近一次真实运行使用的模型名是 `deepseek-chat`（见评测报告）。 |

另有 `AGENT_MAX_TOOL_CALLS`（默认 5），用于设置 agent 的工具调用上限。其余 agent 限制写在 `src/runtime/policy.py` 中。

## 8. 密钥

密钥不写进代码，也不提交到仓库。

- 本地运行：写在项目根目录的 `.env` 中。可以复制 `.env.example` 再填入。`.env` 已在 `.gitignore` 中。
- 也可以写在 `.streamlit/secrets.toml`。复制 `secrets.toml.example` 并填入真实值。`.streamlit/` 已在 `.gitignore` 中。
- 部署到 Streamlit Community Cloud：在应用的 Secrets 中填写同样的变量。

读取顺序是先读环境变量（包括 `.env` 加载的值），再读 Streamlit secrets。环境变量中已有非空值时，不会被 secrets 覆盖。`MYSQL_URL` 也只放在 `.env` 或环境变量中。

没有配置 `OPENAI_API_KEY` 时，页面顶部显示提示。参数提取退回规则，非标改装复核降级为技师工单，其余流程不变。

## 9. 部署

部署到 Streamlit Community Cloud 的步骤、Secrets 内容和检查清单见根目录的 `DEPLOY.md`。线上地址尚未记录，部署后填入。

Python 版本选 3.11（推荐）或 3.12。不能用 3.13，因为 `numpy==1.26.4` 没有 Python 3.13 的预编译包。这一点在 macOS arm64 和 Linux x86_64 上用 pip 检查过。本地 venv 使用 Python 3.11.4。3.12 没有在本地验证过。

## 10. 评测

评测集有 25 条询盘，全部由项目作者编写，是合成样本，不代表真实询盘的分布。编号 1–12 来自第一阶段的 `eval_agent.py`，期望路由按第一阶段需求的验收标准确定。编号 13–25 是任务 8.1 新增的，期望值写在 `eval/expected_cases_v2.md`，先于运行写入，运行之后没有修改。样本的来源标签写在 `src/evaluation/cases.py` 中，为"作者编写的合成样本"。

| 任务类型 | 编号 | 条数 |
|---|---|---|
| `standard_quote`（标准报价） | 1, 2, 3, 7, 12 | 5 |
| `followup`（参数缺失追问） | 4, 5, 6, 13 | 4 |
| `multi_part`（多件组合） | 11, 14, 15, 16 | 4 |
| `discount_approval`（折扣审批） | 8, 17, 18, 19 | 4 |
| `nonstandard_review`（非标改装） | 9, 10, 20, 21 | 4 |
| `analysis_report`（客户分析） | 22, 23, 24, 25 | 4 |

运行方法见第 6 节。最近一次真实模型运行（任务 8.10 重跑，完成 token 上限 2000）的报告是 `eval/reports/real-20261216T083720Z.md`（同名 `.json` 为机器可读版本）。上限 1000 的上一次运行是 `real-20261216T073642Z`。配置的模型是 `deepseek-chat`，API 返回的模型名是 `deepseek-flash`。报告中没有设定通过阈值。

| 指标 | 结果 | N |
|---|---|---|
| 路由准确率（任务类型） | 100.0%（25/25） | 25 |
| 路由标签一致 | 100.0%（25/25） | 25 |
| 任务完成率（Agent 降级不计为完成） | 96.0%（24/25） | 25 |
| Agent 运行结果：完成 / 降级 / 接管 | 7 / 1 / 0 | 8 |
| 工具选择准确率 | 100.0%（8/8） | 8 |
| 平均工具调用次数 | 1.36 | 25 |
| 延迟 p50 / p95 | 1556.1 ms / 8226.1 ms | 25 |
| 模型调用 token（prompt / completion） | 59014 / 8732 | 27 条调用记录，失败 0 条 |
| 参数提取 token | 未记录 | - |

**这一轮的解读。** 上限 1000 的上一次运行中，4 次 Agent 降级的最终回复都被截断（completion 正好 1000 个 token）。上限调到 2000 后，截断没有再出现。这次唯一的降级（案例 9）是技师预填的 findings 有 9 条，超过 schema 的上限 8 条。是否放宽这个上限还没有决定。

**历史记录。** 任务 8.8（25/25 完成）把 Agent 降级也计为完成，案例 10、21 实际降级，因此不能与 8.10 直接比较。上限 1000 的上一次 8.10 运行（`real-20261216T073642Z`）完成率为 84%（21/25）。这批 25 条样本在修复时也用过，所以任何一轮的结果都不能说明系统对新询盘的表现。

默认运行（`venv/bin/python -m src.evaluation.runner`，不加 `--real-model`）使用规则提取，agent 模型为桩，不访问网络。它的数字只反映规则降级路径，不代表真实模型的表现。默认运行不写文件，本 README 不引用它的数字。

页面侧边栏的评测视图读取的是第一阶段的 `eval/eval_report.json`，不显示 `eval/reports/` 中的报告。

## 11. 已知限制

下面列出与生产系统的差距。这是一个演示和评估用的系统，不能直接用于真实交易。

1. 运行记录、审批记录和接管任务只保存在当前会话的内存中，没有落库。任务 6（持久化与 API）暂缓。
2. 没有登录和角色权限。
3. MCP 服务端和业务 API 都没有鉴权。
4. 无模型时的规则提取会误读中文年份。例如"1978年"被识别为 2000，英文中的 "1978" 可以正确识别。
5. `customer_query` 和 `knowledge_query` 仍使用第一阶段的工具模块，不经过 MCP。这是任务 7.4 未完成的部分。这两个节点的输出规则与 agent 使用的工具不同。
6. 评测集只有 25 条，是作者编写的合成样本，远少于最初计划的 60 条。最近一次真实运行只有一轮，而且样本上做过关键词修复。
7. 参数提取的 token 没有记录。
8. 页面侧边栏的评测视图读取第一阶段的 `eval/eval_report.json`，不显示 `eval/reports/` 中的报告。
9. 没有 `.streamlit/secrets.toml`，并且 `OPENAI_API_KEY`、`OPENAI_API_BASE`、`OPENAI_MODEL` 中至少有一个没有设置时，Streamlit 会在页面上显示一个红色的 secrets 错误框。程序会捕获这个异常，功能不受影响。此结论依据 Streamlit 1.28.0 的源码，没有在浏览器中看到过。
10. 数据文件有已知的不一致：
    - `mock_data/customer_history.json` 中订单 `ord_20261208_204` 的 `total_amount` 为 2043.47，两条明细合计为 1952.96。
    - `mock_data/inventory_pricing.json` 中的 `quantity_threshold` 不参与库存和价格计算。`margin_redline` 没有被运行路径读取。
11. 没有接入真实 ERP、CRM 或承运商系统。`prod` 数据源只实现到可配置、可测试的程度。
12. 没有压力测试，吞吐和延迟没有在负载下测量。
13. 置信度系数（年份不符乘 0.7，发动机不符或未确认乘 0.5，非标改装乘 0.3）写在 `src/tools/knowledge.py` 中，没有用历史数据校准。
14. 工具超时后，工作线程仍会运行到结束，只是结果被丢弃。Python 线程无法从外部停止。
15. 模型的完成 token 上限 `LLM_MAX_TOKENS` 默认为 2000（之前为 1000）。上限 1000 时，8.10 的技师助手最终回复有 4 次被截断。调高后没有再出现截断。
16. 技师预填的 findings 最多 8 条。8.10 重跑中有 1 条因超过上限而降级，放宽上限尚未决定。

## 12. 文档

以下文件与本 README 对应，都在仓库中：

- `DEPLOY.md`：Streamlit Community Cloud 的部署步骤、Secrets 内容和检查清单。
- `secrets.toml.example`：Secrets 模板，只含占位符。
- `contracts/business_api.openapi.json`：业务 API 的契约。
- `eval/expected_cases_v2.md`：新增的 13 条样本的期望值依据。
- `eval/reports/`：评测报告（JSON 和 Markdown）。
- `skills/README.md`：开发经验说明的格式。
