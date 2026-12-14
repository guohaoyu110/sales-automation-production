# Implementation Plan

## Overview

顺序按依赖关系排列：追踪和工具后端是后面所有部分的基础；助手需要工具后端和追踪；评测需要助手和追踪；API 与持久化使用前面的全部能力；MCP 和容器化放在最后。每个阶段结束时 pytest 必须全部通过且没有警告。

## Tasks

- [ ] 1. 基线与依赖
  - [ ] 1.1 确认新仓库中 26 项工具测试和 12 条评测通过，记录基线数字
    - 在 `eval/` 中保留当前基线报告，后续对比使用
    - _Requirements: 7.2_
  - [ ] 1.2 为第二阶段新增依赖选择版本并锁定：fastapi、uvicorn、sqlalchemy、pymysql、redis、fakeredis、mcp
    - 按运行时依赖和开发依赖分别写入 requirements.txt 与 requirements-dev.txt
    - _Requirements: 7.3_

- [ ] 2. 工具后端与执行追踪
  - [ ] 2.1 定义 ToolBackend 接口、ToolResult 和 ToolSpec，实现 LocalBackend，并把现有工作流的工具调用改为通过 ToolBackend
    - 配置项 TOOL_BACKEND，默认 local
    - _Requirements: 5.2, 5.4_
  - [ ] 2.2 实现 Tracer，提供节点、LLM 调用和工具调用的上下文管理器，记录耗时、token 和状态
    - 参数摘要截断到 200 字符，去掉密钥字段
    - _Requirements: 2.1, 2.2, 2.3_
  - [ ] 2.3 把工作流的 10 个节点接入 Tracer，追踪数据先保存在内存中，并在运行结束时返回
    - 页面节点流转图改为读取追踪数据，保持现有显示效果
    - _Requirements: 2.4_
  - [ ] 2.4 为 Tracer 和 LocalBackend 编写单元测试
    - _Requirements: 2.2, 5.2_

- [ ] 3. 技师复核助手
  - [ ] 3.1 编写手册文档（合成内容，每份文档标注"合成内容"），实现 manual_search（TF-IDF），返回文档名、章节和片段
    - 至少覆盖散热器、排气、悬挂三类手册
    - _Requirements: 1.7_
  - [ ] 3.2 为 fitment_lookup、install_rules_lookup、modification_lookup 实现 Pydantic 输入 Schema，并转换为工具描述
    - 工具只读，不返回价格和库存
    - _Requirements: 1.2, 5.4_
  - [ ] 3.3 实现 Function calling 循环：最大 5 次工具调用，单次工具 10 秒超时，整次运行 45 秒超时，预算用完后要求模型直接给出结论
    - 大模型调用使用 30 秒超时
    - _Requirements: 1.1, 1.2, 1.3_
  - [ ] 3.4 实现 AssistantReport 的解析与校验；建议零件必须在零件目录中，否则丢弃
    - _Requirements: 1.4_
  - [ ] 3.5 实现失败降级：模型或工具失败、超时、格式错误时返回带 failure 原因的报告，并记录到追踪
    - _Requirements: 1.5_
  - [ ] 3.6 在 TECH_REVIEW 路径中插入助手节点，结果只用于预填技师表单；确认路由、价格、折扣不变
    - _Requirements: 1.1, 1.6_
  - [ ] 3.7 页面显示助手依据、建议结论与降级提示
    - _Requirements: 1.4, 1.5_
  - [ ] 3.8 编写测试：使用脚本化的假模型覆盖正常调用、参数错误、工具超时、预算耗尽、格式错误、建议零件不存在
    - 测试中断言价格和路由在助手运行前后保持不变
    - _Requirements: 1.3, 1.5, 1.6_

- [ ] 4. 离线评测
  - [ ] 4.1 编写 50 条评测询盘，覆盖 6 个场景、参数缺失、英文询盘、非标改装、复购等情况，标注期望路由、来源和期望工具集合
    - 文件为 eval/cases.jsonl；来源字段注明合成或人工编写
    - _Requirements: 3.1_
  - [ ] 4.2 实现评测运行器，计算路由准确率、任务完成率、工具选择准确率、平均工具调用次数、p50/p95 延迟和总 token
    - _Requirements: 3.2_
  - [ ] 4.3 实现阈值比较与报告输出：报告写入 eval/reports/，任一指标不达标时非零退出
    - 报告记录阈值和调整原因（如有）
    - _Requirements: 3.3, 3.4_
  - [ ] 4.4 用真实模型运行评测，保存报告；文档中的数字只从该报告取得
    - _Requirements: 3.5_

- [ ] 5. 持久化与 API
  - [ ] 5.1 用 SQLAlchemy 定义 runs、run_state、node_spans、llm_calls、tool_calls、reviews 六张表，实现 RunRepository
    - 单元测试使用 SQLite，DATABASE_URL 配置生产环境的 MySQL
    - _Requirements: 2.1, 4.2_
  - [ ] 5.2 实现状态序列化与反序列化，覆盖所有路由路径的往返测试
    - _Requirements: 4.4_
  - [ ] 5.3 实现 InquiryService：提交、查询、追踪保存、经理审批、技师复核，并在每次状态变化时保存 run_state
    - 审批和复核使用 human_review 中已有的函数
    - _Requirements: 4.4_
  - [ ] 5.4 实现 FastAPI 端点：提交、查询、追踪、经理审批、技师复核、健康检查
    - 健康检查覆盖 MySQL、Redis、工具后端
    - _Requirements: 4.1, 4.6_
  - [ ] 5.5 用 Redis 保存追问会话（TTL 24 小时），实现追问回复端点，合并文本后重新运行，新运行记录 parent_run_id
    - Redis 不可用返回 503，会话过期返回 410
    - _Requirements: 4.3, 4.5_
  - [ ] 5.6 实现输入校验（非空、不超过 2000 字符，返回 422）和可选 API Key 鉴权（写入类接口）
    - _Requirements: 4.7, 4.8_
  - [ ] 5.7 为大模型调用增加重试：超时或 5xx 最多重试 2 次，指数退避
    - _Requirements: 4.9_
  - [ ] 5.8 编写接口测试（TestClient，SQLite，fakeredis）：提交、追问、审批、复核、鉴权、校验、503、410
    - 增加一条测试：重启服务（重建应用对象）后，等待复核的运行仍可完成复核
    - _Requirements: 4.1, 4.4, 4.5, 4.7, 4.8_

- [ ] 6. 工具服务化（MCP）
  - [ ] 6.1 最小验证：用锁定版本的 mcp SDK 启动一个只含一个工具的服务，确认 stdio 与 HTTP 两种传输的可用性，记录结论
    - 如果 HTTP 传输不可用，容器内改用 stdio 方式，并在设计中更新说明
    - _Requirements: 5.1_
  - [ ] 6.2 实现 MCP Server，暴露 7 个工具（fitment_lookup、install_rules_lookup、modification_lookup、manual_search、customer_history、inventory_pricing、report_generation）
    - 工具描述与 Pydantic Schema 一致
    - _Requirements: 5.1, 5.4_
  - [ ] 6.3 实现 MCPBackend，通过 TOOL_BACKEND=mcp 切换
    - _Requirements: 5.2_
  - [ ] 6.4 一致性测试：同一组询盘分别用两种后端运行，比较路由和金额
    - _Requirements: 5.2_
  - [ ] 6.5 实现 DATA_SOURCE 配置：mock 可用；prod 在适配器未实现时启动失败并给出明确错误
    - _Requirements: 5.3_

- [ ] 7. 容器化与部署
  - [ ] 7.1 编写 Dockerfile 与 .dockerignore，确保镜像不含 .env、虚拟环境和缓存
    - _Requirements: 6.1, 6.4_
  - [ ] 7.2 编写 docker-compose.yml，启动 api、mcp、mysql、redis，并为每个服务配置健康检查
    - _Requirements: 6.2_
  - [ ] 7.3 验证：`docker compose up` 后 /health 返回 200，并提交一条示例询盘得到结果
    - _Requirements: 6.3_
  - [ ] 7.4 在部署环境中用真实模型和 MCP 后端运行一次离线评测，保存报告
    - _Requirements: 6.5_
  - [ ] 7.5 更新 README：运行方式、环境变量、与生产系统的差距
    - _Requirements: 6.6_

- [ ] 8. 质量收尾
  - [ ] 8.1 全量运行 pytest，确认无警告；确认仓库中没有密钥、.env 或数据库文件
    - _Requirements: 7.1, 7.2, 7.4, 8.1_
  - [ ] 8.2 核对项目文档中的数字与最新评测报告一致，并更新第一阶段报告中的待办状态
    - _Requirements: 3.5_

## Task Dependency Graph

```json
{
"waves": [
  { "id": 0, "tasks": ["1.1", "1.2"] },
  { "id": 1, "tasks": ["2.1", "2.2"] },
  { "id": 2, "tasks": ["2.3", "2.4", "3.1", "3.2"] },
  { "id": 3, "tasks": ["3.3", "3.4", "3.5"] },
  { "id": 4, "tasks": ["3.6", "3.7", "3.8", "4.1"] },
  { "id": 5, "tasks": ["4.2", "4.3", "5.1", "5.2"] },
  { "id": 6, "tasks": ["4.4", "5.3", "5.4", "5.6", "5.7"] },
  { "id": 7, "tasks": ["5.5", "5.8", "6.1", "6.2"] },
  { "id": 8, "tasks": ["6.3", "6.4", "6.5", "7.1", "7.2"] },
  { "id": 9, "tasks": ["7.3", "7.4", "7.5", "8.1", "8.2"] }
]
}
```

## Notes

- 每个阶段结束时 pytest 必须全部通过且没有警告。
- 任务 3 依赖任务 2 的 ToolBackend 和 Tracer，任务 4 依赖任务 2 和 3。
- 任务 6 的最小验证结论可能改变任务 7.2 的容器配置，需要在任务 6.1 完成后确认。
