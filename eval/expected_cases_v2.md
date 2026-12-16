# 评测集扩充：新增 13 条的期望值（任务 8.1，Requirement 9.1）

本表在运行系统之前写入。期望值来自需求、设计决策和 mock_data 中的业务规则，没有参考任何路由器输出。运行之后不修改本表和 `src/evaluation/cases.py` 中的期望值。

样本来源：全部为作者编写的合成样本，不代表真实询盘的分布。

## 期望值依据

- 任务类型优先级（design.md D1）：客户分析 > 参数缺失 > 非标改装 > 多件组合 > 折扣审批 > 标准报价。
- 路由标签（第一阶段）：参数缺失 → `ask_followup`；置信度低于 70% 或非标改装 → `tech_review`；折扣超过 15% 毛利红线 → `human_approval`；其余 → `normal_quote`。
- 终态：`STATUS_BY_ROUTE`（`src/agent/graph.py`）。`ask_followup` 与 `normal_quote` → `completed`，`tech_review` 与 `human_approval` → `waiting_review`。客户分析路由（`analysis_report`）不在 `STATUS_BY_ROUTE` 中，见下方说明。
- 批量折扣：数量超过 10 套，享受 10% 折扣（`BULK_THRESHOLD` 10，`BULK_DISCOUNT` 10%，`src/tools/inventory_pricing.py`）。
- 毛利红线：总折扣超过 15%（`mock_data/inventory_pricing.json` 的 `margin_redline`）。总折扣 = 1 − (1 − 0.10) × (1 − 额外折扣)。
- 必配件：`mock_data/vehicle_fitment.json` 中 `recommended_accessories` 里 `required: true` 的零件。
- 客户编号：`mock_data/customer_history.json` 中存在的 B204、cust_001、cust_002、cust_003。
- 期望工具：非标改装使用第一阶段允许列表的 4 个工具（`fitment_lookup`、`install_rules_lookup`、`modification_lookup`、`manual_search`）；客户分析使用 `customer_history`、`sales_analysis`、`report_generation`。

## 新增 13 条

| 新编号 | 询盘原文 | 期望任务类型 | 期望路由标签 | 期望终态 | 期望工具 | 来源 | 备注 |
|---|---|---|---|---|---|---|---|
| 13 | 丰田的车身面板，要2套 | followup | ask_followup | completed | 无 | 作者编写的合成样本 | 缺车辆型号（只有品牌）。依据：需求 1.5、2.1 |
| 14 | 1978年丰田FJ40，车身面板和悬挂套件各2套 | multi_part | normal_quote | completed | 无 | 作者编写的合成样本 | 两类零件：BP-FJ40-78（0.95）、SUS-FJ40-HD（0.90）。无 required 必配件；悬挂的"可能需要加长刹车油管"是可选前置条件，不计入必配件 |
| 15 | 1995年的Jeep Wrangler YJ，要4寸升高悬挂套件和刹车套件，各1套 | multi_part | normal_quote | completed | 无 | 作者编写的合成样本 | 两类零件：SUS-WRANGLER-HD（0.92）、BRAKE-WRANGLER-YJ（0.90）。必配件：BL-EXT-YJ-4IN、DS-CV-YJ-4IN（required: true）。选配 CA-EXT-YJ 不计入 |
| 16 | 1977年雪佛兰K10，要刹车套件和4寸升高套件，各1套 | multi_part | normal_quote | completed | 无 | 作者编写的合成样本 | 两类零件：BRAKE-K10-FULL（0.88）、SUS-K10-4INCH（0.85）。无 required 必配件；悬挂的"必须同步升级刹车系统"由同单刹车套件满足 |
| 17 | 丰田FJ40车身面板，1978年的，要12套。能不能再额外给6%的折扣？ | discount_approval | human_approval | waiting_review | 无 | 作者编写的合成样本 | 12 套享受 10% 批量价；总折扣 1 − 0.90 × 0.94 = 15.4%，刚好超过 15% 红线 |
| 18 | 丰田FJ40车身面板，1978年的，要15套，再额外给10%的折扣 | discount_approval | human_approval | waiting_review | 无 | 作者编写的合成样本 | 15 套享受 10% 批量价；总折扣 1 − 0.90 × 0.90 = 19%，明显超过红线 |
| 19 | 丰田FJ40车身面板，1978年的，要12套，能不能额外给3%的折扣？ | discount_approval | normal_quote | completed | 无 | 作者编写的合成样本 | 有额外折扣请求，故任务类型为折扣审批；总折扣 1 − 0.90 × 0.97 = 12.7%，在红线内，不需审批 |
| 20 | 我的1978年丰田FJ40换装了5.0L V8发动机，车身面板还能直接装吗？ | nonstandard_review | tech_review | waiting_review | fitment_lookup、install_rules_lookup、modification_lookup、manual_search | 作者编写的合成样本 | 换装发动机属于未列入数据的改装，标准车身面板的适配不确定，转技师复核。FJ40 适配数据中没有 V8 记录 |
| 21 | 2021年福特Mustang加装了涡轮增压器，想买2.3T EcoBoost专用排气系统，能直接装上吗？ | nonstandard_review | tech_review | waiting_review | fitment_lookup、install_rules_lookup、modification_lookup、manual_search | 作者编写的合成样本 | 加装涡轮属于未列入数据的改装，转技师复核。不是标准套件的改装词 |
| 22 | 请分析客户 B204 的采购情况 | analysis_report | analysis_report | completed | customer_history、sales_analysis、report_generation | 作者编写的合成样本 | 客户分析直接进入 agent 分支。终态由 Agent 运行结果决定，见下方说明 |
| 23 | 给 cust_002 出一份采购报告 | analysis_report | analysis_report | completed | customer_history、sales_analysis、report_generation | 作者编写的合成样本 | 同上 |
| 24 | 帮我分析一下 cust_001 最近的订单情况 | analysis_report | analysis_report | completed | customer_history、sales_analysis、report_generation | 作者编写的合成样本 | 同上 |
| 25 | cust_003 的采购报表，看看采购金额和常买零件 | analysis_report | analysis_report | completed | customer_history、sales_analysis、report_generation | 作者编写的合成样本 | 同上 |

## 说明

1. 第 14 至 16 条的库存状态（例如 SUS-FJ40-HD 库存 1 套）不影响第一阶段路由。路由只由置信度、参数完整性和折扣决定。
2. 第 19 条没有对应的"刚好等于 15%"样本。用 10% 批量价计算时，额外折扣为 5.56% 才恰好等于红线，不是整数百分比，因此不作为样本。设计文档中"刚好等于红线"的样本暂缺，原因在此。
3. `STATUS_BY_ROUTE` 中没有 `analysis_report`。客户分析的终态由 Agent 运行结果决定（`AnalysisAgentEntryNode` 把 `status` 设为 `run.status`）。期望终态按正常完成写为 `completed`。运行器需要为此路由提供期望终态，见 `src/evaluation/runner.py` 的 `expected_status_for`。
4. 默认运行不调用模型（`UnavailableChatModel`，见 `src/evaluation/runner.py`）。agent 节点按设计会降级。按这一设定，第 20 至 25 条的工具选择预计判为不一致，客户分析的终态预计为 `degraded`。这是默认运行的设定，不是期望值的修改。
5. 第 10 条（道奇 Charger）和第 11 条（刹车改装套件）保留为已知问题，不改动。
