# Implementation Plan

## Overview

任务按依赖关系排列：第 0 组先验证三个技术假设（LangGraph 循环、MCP 传输、DeepSeek 工具调用），再进入工具层、数据层、路由、Agent 运行时、追踪、持久化与 API、MCP、英文输出、评测、压力测试、部署和收尾。

每个工作包结束时 pytest 必须全部通过且没有警告。未通过验收的工作包不进入下一包。

## Tasks

- [ ] 0. 基线与技术验证
  - [ ] 0.1 确认新仓库中 26 项工具测试与 12 条评测通过，记录基线数字
    - _Requirements: 14.2_
  - [ ] 0.2 验证 LangGraph 0.0.38 的条件边与循环：用脚本化节点搭建 agent → tool → agent 的子图，确认循环与终止可用。若不可用，记录原因并提出单独的升级变更
    - _Requirements: 2.1, 15.6_
  - [ ] 0.3 验证 langchain-core 的 convert_to_openai_tool 与 langsmith.traceable 可以和当前依赖共存
    - _Requirements: 3.2, 8.4_
  - [ ] 0.4 用 MCP Python SDK 启动一个示例工具服务，验证 stdio 与 HTTP 两种传输，记录可用的传输方式
    - _Requirements: 5.1_
  - [ ] 0.5 用 DeepSeek 接口做一次带 tools 参数的真实调用，记录 tool_calls 与 usage 字段的结构
    - _Requirements: 2.1, 8.1_
  - [ ] 0.6 为新增依赖锁定版本（fastapi、uvicorn、sqlalchemy、pymysql、redis、fakeredis、mcp、httpx、langsmith、langchain-core）
    - 运行时依赖写入 requirements.txt，开发依赖写入 requirements-dev.txt
    - _Requirements: 14.3_

- [ ] 1. 工具层与 mock 数据源
  - [ ] 1.1 定义 8 个工具的输入与输出 Pydantic 模型，以及 ToolResult
    - _Requirements: 3.1, 3.2_
  - [ ] 1.2 定义 DataSource 协议，实现 MockDataSource（读取 mock_data 下的 JSON）
    - _Requirements: 4.1_
  - [ ] 1.3 实现 fitment_lookup、install_rules_lookup、modification_lookup
    - _Requirements: 3.1_
  - [ ] 1.4 编写 4 份合成手册（每份标注"合成内容"），实现 manual_search（TF-IDF），返回文档名、章节和片段
    - _Requirements: 3.1_
  - [ ] 1.5 实现 inventory_pricing（沿用第一阶段的价格规则）和 customer_history
    - _Requirements: 3.1, 3.5_
  - [ ] 1.6 实现 sales_analysis（确定性计算）和 report_generation（模板，数字只来自输入）
    - _Requirements: 3.3, 3.4_
  - [ ] 1.7 工具单元测试：Schema 校验；用已知订单验证 sales_analysis；inventory_pricing 与第一阶段结果一致
    - _Requirements: 3.3, 3.5, 14.2_

- [ ] 2. 业务数据与测试业务 API
  - [ ] 2.1 设计并建立 MySQL 业务表：parts、customers、orders、order_items、fitment、modifications
    - _Requirements: 7.2_
  - [ ] 2.2 编写 scripts/seed_mysql.py：从 mock_data 导入，只做字段映射和类型转换，不做清洗
    - _Requirements: 4.5_
  - [ ] 2.3 实现 business_api（FastAPI，数据来自 MySQL），导出 OpenAPI 到 contracts/business_api.openapi.json
    - _Requirements: 4.1, 4.3_
  - [ ] 2.4 实现 HttpDataSource，test 与 prod 共用，地址由配置决定；BUSINESS_API_URL 未设置时 prod 启动失败
    - _Requirements: 4.1, 4.2_
  - [ ] 2.5 契约测试：同一组断言在 MockDataSource 与 HttpDataSource 上运行，结果一致（P10）
    - _Requirements: 4.3_

- [ ] 3. 路由与工作流状态
  - [ ] 3.1 实现 InquiryFeatures 提取（规则）与 Router（纯函数），输出 task_type、mode 和 reasons
    - 优先级：客户分析 > 参数缺失 > 非标改装 > 多件组合 > 折扣审批 > 标准报价
    - _Requirements: 1.1, 1.2, 1.3_
  - [ ] 3.2 表驱动测试：每类任务至少 3 条，包含优先级冲突的用例；相同输入多次运行结果一致（P1）
    - _Requirements: 1.2, 1.3_
  - [ ] 3.3 把 Router 接入主工作流：客户分析在入口进入 agent 分支，其他类型保持现有节点路径；task_type、mode 写入状态和追踪
    - _Requirements: 1.3, 1.4_
  - [ ] 3.4 扩展 AgentState（task_type、mode、routing_reasons、tool_results、agent_output、status、failure、lang），并完成序列化往返测试（P8）
    - _Requirements: 7.1_
  - [ ] 3.5 无法判定类型时进入参数缺失追问；追问也无法生成时创建接管任务（落库在任务 6 完成）
    - _Requirements: 1.5_

- [ ] 4. Agent 运行时
  - [ ] 4.1 实现 Agent_Subgraph：agent_model、tool_exec、finalize、degrade、takeover 节点与条件边，并记录每次状态迁移
    - _Requirements: 2.1, 2.6_
  - [ ] 4.2 实现工具允许列表、调用预算、单次工具超时（10 秒）、整次超时（45 秒）；参数校验先于执行
    - _Requirements: 2.2, 2.3, 2.4_
  - [ ] 4.3 实现模型调用的 30 秒超时与重试（超时或 5xx 最多 2 次，指数退避）；输出未通过 Schema 校验视为失败
    - _Requirements: 6.1, 2.5_
  - [ ] 4.4 实现降级模板：非标改装降级为带"需人工复核"说明的技师工单；客户分析降级为只含确定性指标的报告
    - _Requirements: 6.2_
  - [ ] 4.5 实现技师复核助手：路由到技师复核时调用 Agent_Subgraph，允许工具为 fitment_lookup、install_rules_lookup、modification_lookup、manual_search；结果只用于预填技师表单
    - _Requirements: 1.3, 3.5, 6.5_
  - [ ] 4.6 实现客户分析 Agent：允许工具为 customer_history、sales_analysis、report_generation，最终报告由 report_generation 生成
    - _Requirements: 1.3, 2.2_
  - [ ] 4.7 用脚本化假模型测试子图：正常结束、工具后结束、参数错误、允许列表外调用、预算用尽、超时、输出校验失败、降级成功、接管
    - _Requirements: 2.1–2.6, 6.2, 6.3_
  - [ ] 4.8 测试技师助手不改变路由、价格、折扣和库存（P5）
    - _Requirements: 3.5, 6.5_
  - [ ] 4.9 用真实模型运行三条样例（技师复核 1 条，客户分析 2 条），确认工具调用链路可用，记录 token 与延迟
    - _Requirements: 2.1, 8.1_

- [ ] 5. 追踪与 LangSmith
  - [ ] 5.1 实现 Tracer：节点、状态迁移、模型调用、工具调用和失败记录；参数摘要截断到 200 字符，去掉密钥字段
    - _Requirements: 8.1, 8.2, 8.3_
  - [ ] 5.2 用 langsmith.traceable 装饰模型调用、工具执行和节点函数；只在 LANGSMITH_TRACING 为 true 且配置了 API Key 时导出
    - _Requirements: 8.4_
  - [ ] 5.3 页面节点流转图改用追踪数据，并在箭头上显示迁移原因
    - _Requirements: 8.5_
  - [ ] 5.4 测试：追踪完整性（P6）；敏感字段不出现在追踪中；未配置 LangSmith 时功能正常
    - _Requirements: 8.3, 8.4_
  - [ ] 5.5 手动验证：配置 LangSmith 后，一次运行能在 LangSmith 项目中看到完整 trace。记录结果，不作为自动测试
    - _Requirements: 8.4_

- [ ] 6. 持久化与 API
  - [ ] 6.1 用 SQLAlchemy 定义运行、状态快照、追踪事件、模型调用、工具调用、人工记录和接管任务表
    - _Requirements: 7.2_
  - [ ] 6.2 实现 RunRepository 与 InquiryService：提交、查询、追问、经理审批、技师复核、接管任务的查询与关闭
    - _Requirements: 7.2, 10.1_
  - [ ] 6.3 实现 Redis 追问会话（TTL 24 小时）与追问回复接口；Redis 不可用返回 503，会话过期返回 410
    - _Requirements: 7.3, 7.5_
  - [ ] 6.4 实现 FastAPI 端点与 OpenAPI；健康检查覆盖 MySQL、Redis、工具后端和数据源
    - _Requirements: 10.1, 10.5_
  - [ ] 6.5 实现输入校验（422）、API_KEY 鉴权（401）、MySQL 不可用时返回 503
    - _Requirements: 10.2, 10.3, 10.4_
  - [ ] 6.6 重启测试：重建服务对象后，等待复核和等待接管的运行仍可完成，结果与未重启时一致（P11）
    - _Requirements: 7.4_
  - [ ] 6.7 接口测试（TestClient，SQLite，fakeredis）：提交、追问、审批、复核、接管、鉴权、校验、503、410
    - _Requirements: 10.1–10.4_

- [ ] 7. MCP 服务与后端切换
  - [ ] 7.1 实现 MCP Server，暴露 8 个工具，工具描述与 Pydantic 模型一致
    - _Requirements: 5.1_
  - [ ] 7.2 实现 MCPBackend；TOOL_BACKEND 为 local 或 mcp 时切换
    - _Requirements: 5.2, 4.4_
  - [ ] 7.3 后端等价测试（P9）：同一组询盘在两种后端下的任务类型、路由和金额一致
    - _Requirements: 5.2, 5.3_

- [ ] 8. 中英文输出
  - [ ] 8.1 为报价单和追问话术编写英文模板，与中文共用同一份数据结构
    - _Requirements: 11.1_
  - [ ] 8.2 语言选择：请求参数 lang 优先；未指定时，询盘主要为英文字符则输出英文
    - _Requirements: 11.2_
  - [ ] 8.3 完整性测试：中英文输出的金额、编号和必需字段一致
    - _Requirements: 11.3_

- [ ] 9. 离线评测
  - [ ] 9.1 编写 60 条合成评测用例（每类任务 10 条），标注期望任务类型、路由和输出要素；agent 用例标注期望工具
    - 文件为 eval/cases.jsonl，每条注明来源为合成
    - _Requirements: 9.1_
  - [ ] 9.2 实现评测运行器，计算路由准确率、任务完成率、工具选择准确率、平均工具调用次数、p50/p95 延迟、每类平均耗时和 token 总数
    - _Requirements: 9.2_
  - [ ] 9.3 实现 local 与 mcp 两种后端的运行，并比较一致性
    - _Requirements: 9.3_
  - [ ] 9.4 输出报告到 eval/reports/，包含样本来源、运行环境、模型名和阈值；低于阈值时非零退出
    - _Requirements: 9.4, 9.5_
  - [ ] 9.5 用真实模型运行两种后端，保存报告
    - _Requirements: 9.5, 9.6_

- [ ] 10. 压力测试
  - [ ] 10.1 实现压力测试脚本：指定并发和样本数，测量吞吐、p50/p95 延迟和错误率；支持纯工作流与包含模型调用两种模式
    - _Requirements: 12.1, 12.2_
  - [ ] 10.2 运行两种模式并保存报告，注明机器、并发和样本数；不推算生产周处理量
    - _Requirements: 12.3_

- [ ] 11. Docker 与端到端验证
  - [ ] 11.1 编写 Dockerfile 与 .dockerignore，确保镜像不含 .env、虚拟环境和缓存
    - _Requirements: 13.1, 13.4_
  - [ ] 11.2 编写 docker-compose.yml，启动 api、mcp、business-api、mysql、redis，每个服务配置健康检查
    - _Requirements: 13.2_
  - [ ] 11.3 验证：compose 启动后 /health 返回 200，提交示例询盘得到结果
    - _Requirements: 13.3_
  - [ ] 11.4 在容器内运行评测（真实模型，MCP 后端），保存报告
    - _Requirements: 13.3, 9.5_

- [ ] 12. 文档与收尾
  - [ ] 12.1 更新 README：架构、运行方式、环境变量、评测和压力测试的运行方法、与生产系统的差距
    - _Requirements: 14.5_
  - [ ] 12.2 核对项目报告与 README 中的每个数字，都能对应到报告文件；删除未经实测的数字
    - _Requirements: 14.5, 14.6_
  - [ ] 12.3 全量运行 pytest，确认无警告；确认仓库中没有密钥、.env 和数据库文件
    - _Requirements: 14.1, 14.4_

## Task Dependency Graph

```json
{
"waves": [
  { "id": 0, "tasks": ["0.1", "0.2", "0.3", "0.4", "0.5", "0.6"] },
  { "id": 1, "tasks": ["1.1", "1.2", "2.1"] },
  { "id": 2, "tasks": ["1.3", "1.4", "1.5", "1.6", "2.2", "2.3", "3.1", "3.4"] },
  { "id": 3, "tasks": ["1.7", "2.4", "3.2", "3.5", "5.1"] },
  { "id": 4, "tasks": ["2.5", "3.3", "4.1", "4.2", "5.2", "5.3", "6.1"] },
  { "id": 5, "tasks": ["4.3", "4.4", "4.5", "4.6", "5.4", "6.2", "7.1"] },
  { "id": 6, "tasks": ["4.7", "4.8", "4.9", "5.5", "6.3", "6.4", "7.2", "8.1"] },
  { "id": 7, "tasks": ["6.5", "6.6", "6.7", "7.3", "8.2", "8.3", "9.1", "9.2"] },
  { "id": 8, "tasks": ["9.3", "9.4", "10.1", "11.1"] },
  { "id": 9, "tasks": ["9.5", "10.2", "11.2", "11.3"] },
  { "id": 10, "tasks": ["11.4", "12.1", "12.2", "12.3"] }
]
}
```

## Notes

- 任务 0.2 的结论决定 Agent 子图的实现方式。若 LangGraph 0.0.38 不满足需要，需要先提出单独的升级变更，再继续任务 4。
- 任务 0.4 的结论决定 MCP 的传输方式，影响任务 7 与任务 11 的容器配置。
- 任务 9.5 与 11.4 的评测报告是项目报告中所有数字的唯一来源。报告生成之前，项目文档中 SHALL NOT 出现具体的指标数字。
- 任务 4.9 与 9.5 调用真实模型，需要有效的 DeepSeek 密钥。密钥只通过环境变量注入。
