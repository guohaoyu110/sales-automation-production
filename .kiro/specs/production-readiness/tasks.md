# Implementation Plan

## Overview

任务按依赖关系排列：第 0 组先验证三个技术假设（LangGraph 循环、MCP 传输、DeepSeek 工具调用），再进入工具层、数据层、路由、Agent 运行时、追踪、持久化与 API、MCP、评测、压力测试、部署和收尾。

每个工作包结束时 pytest 必须全部通过且没有警告。未通过验收的工作包不进入下一包。

## Tasks

- [x] 0. 基线与技术验证
  - [x] 0.1 确认新仓库中 26 项工具测试与 12 条评测通过，记录基线数字
    - _Requirements: 13.2_
  - [x] 0.2 验证 LangGraph 0.0.38 的条件边与循环：用脚本化节点搭建 agent → tool → agent 的子图，确认循环与终止可用。若不可用，记录原因并提出单独的升级变更
    - _Requirements: 2.1, 14.6_
  - [x] 0.3 验证 langchain-core 的 convert_to_openai_tool 与 langsmith.traceable 可以和当前依赖共存
    - _Requirements: 3.2, 8.4_
  - [x] 0.4 用 MCP Python SDK 启动一个示例工具服务，验证 stdio 与 HTTP 两种传输，记录可用的传输方式
    - _Requirements: 5.1_
  - [x] 0.5 用 DeepSeek 接口做一次带 tools 参数的真实调用，记录 tool_calls 与 usage 字段的结构
    - _Requirements: 2.1, 8.1_
  - [x] 0.6 为新增依赖锁定版本（fastapi、uvicorn、sqlalchemy、pymysql、redis、fakeredis、mcp、httpx、langsmith、langchain-core）
    - 运行时依赖写入 requirements.txt，开发依赖写入 requirements-dev.txt
    - _Requirements: 13.3_

- [x] 1. 工具层与 mock 数据源
  - [x] 1.1 定义 8 个工具的输入与输出 Pydantic 模型，以及 ToolResult
    - _Requirements: 3.1, 3.2_
  - [x] 1.2 定义 DataSource 协议，实现 MockDataSource（读取 mock_data 下的 JSON）
    - _Requirements: 4.1_
  - [x] 1.3 实现 fitment_lookup、install_rules_lookup、modification_lookup
    - _Requirements: 3.1_
  - [x] 1.4 编写 4 份合成手册（每份标注"合成内容"），实现 manual_search（TF-IDF），返回文档名、章节和片段
    - _Requirements: 3.1_
  - [x] 1.5 实现 inventory_pricing（沿用第一阶段的价格规则）和 customer_history
    - _Requirements: 3.1, 3.5_
  - [x] 1.6 实现 sales_analysis（确定性计算）和 report_generation（模板，数字只来自输入）
    - _Requirements: 3.3, 3.4_
  - [x] 1.7 工具单元测试：Schema 校验；用已知订单验证 sales_analysis；inventory_pricing 与第一阶段结果一致
    - _Requirements: 3.3, 3.5, 13.2_

- [x] 2. 业务数据与测试业务 API
  - [x] 2.1 设计并建立 MySQL 业务表：parts、customers、orders、order_items、fitment、modifications
    - _Requirements: 7.2_
  - [x] 2.2 编写 scripts/seed_mysql.py：从 mock_data 导入，只做字段映射和类型转换，不做清洗
    - _Requirements: 4.5_
  - [x] 2.3 实现 business_api（FastAPI，数据来自 MySQL），导出 OpenAPI 到 contracts/business_api.openapi.json
    - _Requirements: 4.1, 4.3_
  - [x] 2.4 实现 HttpDataSource，test 与 prod 共用，地址由配置决定；BUSINESS_API_URL 未设置时 prod 启动失败
    - _Requirements: 4.1, 4.2_
  - [x] 2.5 契约测试：同一组断言在 MockDataSource 与 HttpDataSource 上运行，结果一致（P10）
    - _Requirements: 4.3_

- [x] 3. 路由与工作流状态
  - [x] 3.1 实现 InquiryFeatures 提取（规则）与 Router（纯函数），输出 task_type、mode 和 reasons
    - 优先级：客户分析 > 参数缺失 > 非标改装 > 多件组合 > 折扣审批 > 标准报价
    - _Requirements: 1.1, 1.2, 1.3_
  - [x] 3.2 表驱动测试：每类任务至少 3 条，包含优先级冲突的用例；相同输入多次运行结果一致（P1）
    - _Requirements: 1.2, 1.3_
  - [x] 3.3 把 Router 接入主工作流：客户分析在入口进入 agent 分支，其他类型保持现有节点路径；task_type、mode 写入状态和追踪
    - _Requirements: 1.3, 1.4_
  - [x] 3.4 扩展 AgentState（task_type、mode、routing_reasons、tool_results、agent_output、status、failure），并完成序列化往返测试（P8）
    - _Requirements: 7.1_
  - [x] 3.5 无法判定类型时进入参数缺失追问；追问也无法生成时创建接管任务（落库在任务 6 完成）
    - _Requirements: 1.5_

- [x] 4. Agent Runtime
  - [x] 4.1 实现 Agent_Subgraph：agent_model、tool_exec、finalize、degrade、takeover 节点与条件边，并记录每次状态迁移
    - _Requirements: 2.1, 2.6_
  - [x] 4.2 实现工具允许列表、调用预算、单次工具超时（10 秒）、整次超时（45 秒）；参数校验先于执行
    - _Requirements: 2.2, 2.3, 2.4_
  - [x] 4.3 实现模型调用的 30 秒超时与重试（超时或 5xx 最多 2 次，指数退避）；输出未通过 Schema 校验视为失败
    - _Requirements: 6.1, 2.5_
  - [x] 4.4 实现降级模板：非标改装降级为带"需人工复核"说明的技师工单；客户分析降级为只含确定性指标的报告
    - _Requirements: 6.2_
  - [x] 4.5 实现技师复核助手：路由到技师复核时调用 Agent_Subgraph，允许工具为 fitment_lookup、install_rules_lookup、modification_lookup、manual_search；结果只用于预填技师表单
    - _Requirements: 1.3, 3.5, 6.5_
  - [x] 4.6 实现客户分析 Agent：允许工具为 customer_history、sales_analysis、report_generation，最终报告由 report_generation 生成
    - _Requirements: 1.3, 2.2_
  - [x] 4.7 用脚本化假模型测试子图：正常结束、工具后结束、参数错误、允许列表外调用、预算用尽、超时、输出校验失败、降级成功、接管
    - _Requirements: 2.1–2.6, 6.2, 6.3_
  - [x] 4.8 测试技师助手不改变路由、价格、折扣和库存（P5）
    - _Requirements: 3.5, 6.5_
  - [x] 4.9 用真实模型运行三条样例（技师复核 1 条，客户分析 2 条），确认工具调用链路可用，记录 token 与延迟
    - _Requirements: 2.1, 8.1_
  - [x] 4.10 技师预填的配件代码校验扩展到 findings 与 notes 等所有自由文本字段；代码必须逐字出现在本次运行某个成功工具的输出中，否则拒绝预填；用同一样例复跑一次确认结果
    - _Requirements: 2.5_
  - [x] 4.11 修复：客户分析的降级报告必须包含确定性指标。模型不可用或失败时，降级路径直接调用 customer_history 和 sales_analysis（不经过模型），再用 report_generation 模板生成只含指标的报告，状态为 degraded；只有确定性工具也失败时才进入接管。补充测试覆盖：模型不可用时降级报告含指标，工具失败时转接管
    - _Requirements: 6.2, 6.3
  - [x] 4.12 修复：非标改装路由判定后直接转技师复核，不受适配置信度影响。ConfidenceCheckNode 只在任务类型不是非标改装时才按置信度决定路由；任务类型为 nonstandard_review 时路由必须为 tech_review。补充测试：置信度高的非标改装询盘（如 FJ40 换 5.0L V8）进入技师复核；标准询盘路由不变
    - _Requirements: 1.3, 1.4
  - [x] 4.13 修复：参数提取失败时，把错误类型和摘要写入追踪的失败事件；评测运行器不再丢弃提取阶段的输出，报告中能看到失败原因。补充测试：模拟提取失败，追踪中有失败事件，且失败原因出现在评测记录中
    - _Requirements: 8.2, 8.3
  - [x] 4.14 修复三处小问题：①非标改装技师工单中的阈值文字改为按实际阈值和路由原因生成，不再固定写"低于 70% 阈值"；②评测报告的提取标签只对真正做了参数提取的用例标注 llm 或 rule，对不做提取的用例（追问、客户分析）标注不适用；③异常路径中保存的错误信息（当前为 str(e)[:50]）经过脱敏，不含 API key 或 MYSQL_URL 的值。补充测试覆盖三项
    - _Requirements: 6.2, 8.3, 13.4
  - [x] 4.15 修复两处问题：①参数提取解析：模型返回列表而代码期望字符串时（案例 14 报 AttributeError: 'list' object has no attribute 'lower'），规范化字段类型，不再回退到规则；检查 llm_service 中所有对模型输出调用字符串方法的地方；②Streamlit 技师复核页面（src/agent/output_display.py 第 220 和 223 行）的阈值文字改为使用配置中的阈值，并与工单使用同一套文字规则（review_reason_text），高置信度的强制复核不显示"低于阈值"。不改期望值
    - _Requirements: 6.2, 8.3
  - [x] 4.16 修复路由关键词（不改优先级，不改期望值）：①车型关键词补充 dodge、道奇（品牌）和 charger（型号，品牌为 dodge）；②零件类别关键词在车身面板类别中补充"宽体"；③非标改装关键词去掉泛化的"改装"，改为"改装车""改装过""已改装""改装了"等明确表述，使"刹车改装套件"不再被判为非标改装。补充测试：案例 10 的文本判为非标改装，案例 11 的文本判为多件组合，案例 9、20、21 的判定不变
    - _Requirements: 1.1, 1.2, 1.3
  - [x] 4.17 界面：本次路径标签与 Agent 详情面板，并统一文案。页面顶部显示本次路径（工作流；工作流 + Agent（技师复核助手）；Agent（客户分析））和路由依据。只有本次运行使用了 Agent 时才显示 Agent 详情面板：状态（完成、降级、转人工）、每次模型调用的耗时和 token、每次工具调用的名称、是否成功、耗时、状态迁移、一行声明'本次 Agent 没有修改路由、价格、折扣或库存'。数据全部来自 agent_output。把页面上四处确定性步骤的'Agent'措辞改为'系统'（用 grep 查找确定性步骤中的'Agent'字样，app.py 与 output_display.py 中共四处，见项目汇报 11.3）。补充界面测试（Streamlit AppTest）：场景 1 显示'工作流'且没有 Agent 面板；场景 4 显示'工作流 + Agent'并有 Agent 面板；确定性步骤的文字中不含'Agent'
    - _Requirements: 1.4, 2.6, 8.5_
  - [x] 4.18 界面：技师预填来源标注与分析报告标注。技师表单标题写'Agent 预填（已校验）'，每个配件代码标注来源工具（即本次运行中输出包含该代码的成功工具；若 agent_output 中没有此信息，在校验时记录，不保存完整工具输出）。Agent 降级时表单标题改为'系统默认值（Agent 未完成）'，并显示降级原因。客户分析报告区标题下写明调用的三个工具，报告中的数字旁标注来源工具。补充界面测试：预填每个代码都有来源；降级时标题正确；分析报告标注三个工具
    - _Requirements: 6.5, 8.5_

  - [x] 4.19 修改预算语义（实现）：工具预算只统计实际执行的工具调用；预算用尽后，agent_model 发起一次不携带工具 Schema 的最终回合；该回合若仍返回工具调用，按输出校验失败处理。AgentPolicy 默认 max_tool_calls 改为 6，AGENT_MAX_TOOL_CALLS 保留
    - _Requirements: 2.3, 2.8_
  - [x] 4.20 重复调用处理（实现）：tool_exec 对同一工具、同一参数且已成功执行过的调用，直接返回已有结果，不执行，不计入次数，并记录追踪事件
    - _Requirements: 2.7_
  - [x] 4.21 更新测试并通过：把 4.7 中"预算用尽立即降级"的期望改为"预算用尽后最终回合成功""最终回合仍请求工具则降级"；新增"重复调用不执行且不计数"；更新 test_defaults_match_the_spec 的预算默认值；pytest -q -W error 全部通过
    - _Requirements: 2.3, 2.7, 2.8_

- [x] 5. 追踪与 LangSmith
  - [x] 5.1 实现 Tracer：节点、状态迁移、模型调用、工具调用和失败记录；参数摘要截断到 200 字符，去掉密钥字段
    - _Requirements: 8.1, 8.2, 8.3_
  - [ ]* 5.2 用 langsmith.traceable 装饰模型调用、工具执行和节点函数；只在 LANGSMITH_TRACING 为 true 且配置了 API Key 时导出
    - _Requirements: 8.4_
  - [ ]* 5.3 页面节点流转图改用追踪数据，并在箭头上显示迁移原因
    - _Requirements: 8.5_
  - [ ]* 5.4 测试：追踪完整性（P6）；敏感字段不出现在追踪中；未配置 LangSmith 时功能正常
    - _Requirements: 8.3, 8.4_
  - [ ]* 5.5 手动验证：配置 LangSmith 后，一次运行能在 LangSmith 项目中看到完整 trace。记录结果，不作为自动测试
    - _Requirements: 8.4_

- [ ]* 6. 持久化与 API
  - 暂缓：当前阶段不做，之后有时间再做
  - [ ]* 6.1 用 SQLAlchemy 定义运行、状态快照、追踪事件、模型调用、工具调用、人工记录和接管任务表
    - _Requirements: 7.2_
  - [ ]* 6.2 实现 RunRepository 与 InquiryService：提交、查询、追问、经理审批、技师复核、接管任务的查询与关闭
    - _Requirements: 7.2, 10.1_
  - [ ]* 6.3 实现 Redis 追问会话（TTL 24 小时）与追问回复接口；Redis 不可用返回 503，会话过期返回 410
    - _Requirements: 7.3, 7.5_
  - [ ]* 6.4 实现 FastAPI 端点与 OpenAPI；健康检查覆盖 MySQL、Redis、工具后端和数据源
    - _Requirements: 10.1, 10.5_
  - [ ]* 6.5 实现输入校验（422）、API_KEY 鉴权（401）、MySQL 不可用时返回 503
    - _Requirements: 10.2, 10.3, 10.4_
  - [ ]* 6.6 重启测试：重建服务对象后，等待复核和等待接管的运行仍可完成，结果与未重启时一致（P11）
    - _Requirements: 7.4_
  - [ ]* 6.7 接口测试（TestClient，SQLite，fakeredis）：提交、追问、审批、复核、接管、鉴权、校验、503、410
    - _Requirements: 10.1–10.4_

- [x] 7. MCP 服务与后端切换
  - [x] 7.1 实现 MCP Server，暴露 8 个工具，工具描述与 Pydantic 模型一致
    - _Requirements: 5.1_
  - [x] 7.2 实现 MCPBackend；TOOL_BACKEND 为 local 或 mcp 时切换
    - _Requirements: 5.2, 4.4_
  - [x] 7.3 后端等价测试（P9）：同一组询盘在两种后端下的任务类型、路由和金额一致
    - _Requirements: 5.2, 5.3_
  - [x] 7.4 修复（部分）：TOOL_BACKEND 为 mcp 时，inventory_check 节点通过共享的工具后端调用 inventory_pricing，报价金额经过 MCP；mock 数据源在文件变化时重新加载。已知差距：customer_query 与 knowledge_query 仍使用第一阶段的规则逻辑，未经过 MCP，需要另行决定（输出字段与置信度规则不一致）
    - _Requirements: 5.2, 4.4

- [x] 8. 离线评测（扩充与报告）
  - [x] 8.1 在第一阶段 12 条基础上新增 13 条，共 25 条，使六类任务每类至少 4 条（现有分布：标准报价 5、参数缺失 3、多件组合 1、折扣审批 1、非标改装 2、客户分析 0）。新增条目的期望任务类型、路由、终止状态和期望工具先写入表格，再运行系统
    - 现有用例 10（"道奇 Charger"，车型关键词缺失）和用例 11（"刹车改装套件"，改装关键词误判）保留并标注为已知问题。期望值按需求写，不为了通过而修改路由规则
    - 每条注明来源为"作者编写的合成样本"
    - _Requirements: 9.1_
  - [x] 8.2 实现评测运行器，计算路由准确率、任务完成率、工具选择准确率、平均工具调用次数、p50/p95 延迟、每类平均耗时和 token 总数
    - 第一阶段 12 条已接入运行器；扩充后的 25 条由 8.1 提供
    - _Requirements: 9.2_
  - [ ]* 8.3 实现 local 与 mcp 两种后端的运行，并比较一致性
    - 等价性已由 7.3 的测试覆盖，这里暂缓
    - _Requirements: 9.3_
  - [x] 8.4 输出报告到 eval/reports/（JSON 与 Markdown），包含样本来源、运行模式（真实模型或规则提取）、模型名、运行时间，以及每项指标和它的 N。本阶段不设通过阈值；阈值待真实运行数据出来后再定，需求 9.5 需同步修改
    - _Requirements: 9.4_
  - [x] 8.5 用真实模型运行一次 25 条评测（本地后端），保存报告。MCP 后端的等价性已在 7.3 覆盖，这里不重复运行。预计约 50 到 80 次模型调用
    - _Requirements: 9.5, 9.6_
  - [x] 8.6 在 4.12 和 4.13 完成后，用真实模型重新运行 25 条评测（本地后端），保存新报告，并与 8.5 的报告逐项对比。期望值不修改
    - _Requirements: 9.5, 9.6
  - [x] 8.7 在 4.15 完成后，用真实模型再运行一次 25 条评测（本地后端），保存新报告，并与 8.6 的报告逐项对比。期望值不修改
    - _Requirements: 9.5, 9.6
  - [x] 8.8 在 4.16（路由关键词修复）完成后，用真实模型重新运行 25 条评测（本地后端），保存新报告，并与 8.7 的报告逐项对比，重点看案例 10、11。期望值不修改
    - _Requirements: 9.5, 9.6

- [x] 8.9 评测口径（实现）：runner 的任务完成率按 Agent 状态统计，降级和接管不计为完成；报告增加 Agent 状态列与降级数量；更新相关测试断言。期望值不修改
  - _Requirements: 9.2, 9.4_
- [x] 8.10 真实模型重跑：在 4.21 和 8.9 完成后，用真实模型重跑 25 条评测（本地后端），保存新报告，与 8.8 对比。说明案例 10、21 的降级是否消失。期望值不修改。完成：第一次运行（上限 1000，报告 real-20261216T073642Z）有 4 条截断；上限调到 2000 后重跑（real-20261216T083720Z），任务完成 24/25，剩 1 条降级是 findings 超过 schema 上限
  - _Requirements: 9.5, 9.6_

- [ ] 10. 部署（Streamlit）
  - [x] 10.1 检查部署入口：app.py 在默认配置（DATA_SOURCE=mock、TOOL_BACKEND=local）下可以启动；在干净的虚拟环境中按 requirements.txt 安装后能启动，部署方式与第一阶段相同
    - 运行时依赖只放 requirements.txt，测试依赖只放 requirements-dev.txt
    - _Requirements: 13.3_
  - [x] 10.2 密钥读取：同时支持环境变量和 Streamlit secrets。缺少 DeepSeek 密钥时，页面显示明确提示，不直接报错退出。.env 和 secrets 文件不进入仓库
    - _Requirements: 13.4_
  - [ ] 10.3 部署到 Streamlit Community Cloud（与第一阶段相同）。需要你在 Streamlit 账号中完成登录、授权和部署；我提供配置说明和检查清单。记录部署地址
    - _Requirements: 12.3_
  - [ ] 10.4 线上冒烟测试：6 个场景各提交一条，确认页面出现预期的路由和结果。记录结果，不作为自动测试
    - _Requirements: 12.3_

- [x] 11. 文档与收尾
  - [x] 11.1 更新 README：运行方式、Streamlit 部署步骤、环境变量、评测运行方法、与生产系统的差距，并说明评测样本为作者编写的合成数据
    - _Requirements: 13.5_
  - [x] 11.2 核对项目报告与 README 中的每个数字，都能对应到报告文件；删除未经实测的数字
    - 完成：数字更新为 8.10 报告和测试结果；4.9 早期样本没有报告文件，删除其 token 和耗时数字
    - _Requirements: 13.5, 13.6_
  - [x] 11.3 全量运行 pytest，确认无警告；确认仓库中没有密钥、.env 和数据库文件
    - _Requirements: 13.1, 13.4_

## Task Dependency Graph

```json
{
"waves": [
  { "id": 0, "tasks": ["0.1", "0.2", "0.3", "0.4", "0.5", "0.6"] },
  { "id": 1, "tasks": ["1.1", "1.2", "2.1"] },
  { "id": 2, "tasks": ["1.3", "1.4", "1.5", "1.6", "2.2", "2.3", "3.1", "3.4"] },
  { "id": 3, "tasks": ["1.7", "2.4", "3.2", "3.5", "5.1", "5.2", "5.3", "5.4", "5.5"] },
  { "id": 4, "tasks": ["2.5", "3.3", "4.1", "4.2", "6.1"] },
  { "id": 5, "tasks": ["4.3", "4.4", "4.5", "4.6", "6.2", "7.1"] },
  { "id": 6, "tasks": ["4.7", "4.8", "4.9", "6.3", "6.4", "7.2"] },
  { "id": 7, "tasks": ["6.5", "6.6", "6.7", "7.3", "7.4", "8.1", "10.1"] },
  { "id": 8, "tasks": ["8.4", "4.14", "4.15", "4.16"] },
  { "id": 9, "tasks": ["8.5", "10.2", "4.12", "4.13", "8.6", "8.7", "8.8", "4.17", "4.18"] },
  { "id": 10, "tasks": ["10.3", "11.1"] },
  { "id": 11, "tasks": ["10.4"] },
  { "id": 12, "tasks": ["8.3", "11.2"] },
  { "id": 13, "tasks": ["4.19"] },
  { "id": 14, "tasks": ["4.20"] },
  { "id": 15, "tasks": ["4.21", "8.9"] },
  { "id": 16, "tasks": ["8.10"] }
]
}
```

## Notes

- 当前范围：在现有基础上做评测扩充（8.1、8.4、8.5）和 Streamlit 部署（10 组）。压力测试（原第 9 组）已取消。Docker 相关任务（原 10.1–10.4）已由 Streamlit 部署替代。持久化与 API（第 6 组）、LangSmith 导出（5.2–5.5）仍然暂缓。标记为 `[ ]*` 的任务排队时会被跳过。
- 需求同步：需求 11（压力测试）已取消，需求 12（Docker 部署）改为 Streamlit 部署，需求 9.5 的阈值待定。这些修改需要你确认后再改 requirements.md。

- 任务 0.2 的结论决定 Agent 子图的实现方式。若 LangGraph 0.0.38 不满足需要，需要先提出单独的升级变更，再继续任务 4。
- 任务 0.4 的结论决定 MCP 的传输方式，影响任务 7 与任务 10 的容器配置。
- 任务 8.5 与 10.4 的评测报告是项目报告中所有数字的唯一来源。报告生成之前，项目文档中 SHALL NOT 出现具体的指标数字。
- 任务 4.9 与 8.5 调用真实模型，需要有效的 DeepSeek 密钥。密钥只通过环境变量注入。
