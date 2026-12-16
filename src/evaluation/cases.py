"""评测用例表（任务 8.1 / 8.2 的输入，共 25 条）。

- 编号 1–12：第一阶段的 12 条，来源 eval_agent.py 中的 EVAL_CASES。期望值由用户确认，直接写在这里。
- 编号 13–25：任务 8.1 新增的 13 条。期望值先写入 eval/expected_cases_v2.md，再写入这里，运行之后未修改。
  依据见该文件的"期望值依据"一节。
- 全部样本由项目作者编写，为合成数据，不代表真实询盘的分布。

字段：
- expected_task_type：TaskType 的取值。
- phase1_route：期望路由标签（RouteDecision 的取值）。期望终态为 STATUS_BY_ROUTE[phase1_route]；
  analysis_report 不在 STATUS_BY_ROUTE 中，其期望终态见 src/evaluation/runner.py 的 expected_status_for。
- expected_tools：只为 agent 用例设置（非标改装复核、客户分析与报告）；其余为 None，不参与工具选择准确率。
- source：样本来源。新增条目为"作者编写的合成样本"。
"""

from typing import NamedTuple, Optional, Tuple

from src.agent.state import RouteDecision
from src.routing.router import TaskType

SOURCE_SYNTHETIC = "作者编写的合成样本"

NONSTANDARD_TOOLS: Tuple[str, ...] = (
    "fitment_lookup",
    "install_rules_lookup",
    "modification_lookup",
    "manual_search",
)

ANALYSIS_TOOLS: Tuple[str, ...] = (
    "customer_history",
    "sales_analysis",
    "report_generation",
)


class EvalCase(NamedTuple):
    id: int
    category: str
    inquiry: str
    expected_task_type: str
    phase1_route: str
    expected_tools: Optional[Tuple[str, ...]]
    source: str = SOURCE_SYNTHETIC


PHASE1_CASES: Tuple[EvalCase, ...] = (
    EvalCase(1, "标准报价", "丰田FJ40的车身面板，1978年的，要2套",
             TaskType.STANDARD_QUOTE.value, RouteDecision.NORMAL_QUOTE, None),
    EvalCase(2, "标准报价", "福特Mustang 2021年，2.3T EcoBoost发动机，要1套排气系统",
             TaskType.STANDARD_QUOTE.value, RouteDecision.NORMAL_QUOTE, None),
    EvalCase(3, "标准报价（英文）", "Need 2 sets of steel body panels for a 1978 Toyota FJ40.",
             TaskType.STANDARD_QUOTE.value, RouteDecision.NORMAL_QUOTE, None),
    EvalCase(4, "参数缺失", "福特Mustang 2021年的排气系统，要1套",
             TaskType.FOLLOWUP.value, RouteDecision.ASK_FOLLOWUP, None),
    EvalCase(5, "参数缺失", "我想买车身面板",
             TaskType.FOLLOWUP.value, RouteDecision.ASK_FOLLOWUP, None),
    EvalCase(6, "参数缺失", "需要改装零件",
             TaskType.FOLLOWUP.value, RouteDecision.ASK_FOLLOWUP, None),
    EvalCase(7, "批量折扣（红线内）", "丰田FJ40车身面板，1978年的，要12套",
             TaskType.STANDARD_QUOTE.value, RouteDecision.NORMAL_QUOTE, None),
    EvalCase(8, "折扣超限审批",
             "丰田FJ40车身面板，1978年的，要20套。量比较大，能不能在批量价基础上再额外给8%的折扣？",
             TaskType.DISCOUNT_APPROVAL.value, RouteDecision.HUMAN_APPROVAL, None),
    EvalCase(9, "非标改装",
             "我的丰田Land Cruiser FJ60（1985年）已经换装了LS3 V8发动机，想买一个标准散热器，能直接装上吗？",
             TaskType.NONSTANDARD_REVIEW.value, RouteDecision.TECH_REVIEW, NONSTANDARD_TOOLS),
    EvalCase(10, "非标改装", "1972年道奇Charger，想做一套定制宽体套件",
             TaskType.NONSTANDARD_REVIEW.value, RouteDecision.TECH_REVIEW, NONSTANDARD_TOOLS),
    EvalCase(11, "多SKU组合", "1995年的Jeep Wrangler YJ，想同时买刹车改装套件和4寸升高套件，各1套",
             TaskType.MULTI_PART.value, RouteDecision.NORMAL_QUOTE, None),
    EvalCase(12, "老客户复购", "我是老客户B204，想按上次的订单再订一批，另外帮我查一下上一单的物流到哪了",
             TaskType.STANDARD_QUOTE.value, RouteDecision.NORMAL_QUOTE, None),
    # ---- 任务 8.1 新增 13 条（期望值见 eval/expected_cases_v2.md）----
    EvalCase(13, "参数缺失（缺车型）", "丰田的车身面板，要2套",
             TaskType.FOLLOWUP.value, RouteDecision.ASK_FOLLOWUP, None, SOURCE_SYNTHETIC),
    EvalCase(14, "多件组合", "1978年丰田FJ40，车身面板和悬挂套件各2套",
             TaskType.MULTI_PART.value, RouteDecision.NORMAL_QUOTE, None, SOURCE_SYNTHETIC),
    EvalCase(15, "多件组合（必配件）", "1995年的Jeep Wrangler YJ，要4寸升高悬挂套件和刹车套件，各1套",
             TaskType.MULTI_PART.value, RouteDecision.NORMAL_QUOTE, None, SOURCE_SYNTHETIC),
    EvalCase(16, "多件组合", "1977年雪佛兰K10，要刹车套件和4寸升高套件，各1套",
             TaskType.MULTI_PART.value, RouteDecision.NORMAL_QUOTE, None, SOURCE_SYNTHETIC),
    EvalCase(17, "折扣超限审批（刚好超过红线）", "丰田FJ40车身面板，1978年的，要12套。能不能再额外给6%的折扣？",
             TaskType.DISCOUNT_APPROVAL.value, RouteDecision.HUMAN_APPROVAL, None, SOURCE_SYNTHETIC),
    EvalCase(18, "折扣超限审批（明显超过）", "丰田FJ40车身面板，1978年的，要15套，再额外给10%的折扣",
             TaskType.DISCOUNT_APPROVAL.value, RouteDecision.HUMAN_APPROVAL, None, SOURCE_SYNTHETIC),
    EvalCase(19, "折扣（红线内）", "丰田FJ40车身面板，1978年的，要12套，能不能额外给3%的折扣？",
             TaskType.DISCOUNT_APPROVAL.value, RouteDecision.NORMAL_QUOTE, None, SOURCE_SYNTHETIC),
    EvalCase(20, "非标改装（换装发动机）", "我的1978年丰田FJ40换装了5.0L V8发动机，车身面板还能直接装吗？",
             TaskType.NONSTANDARD_REVIEW.value, RouteDecision.TECH_REVIEW, NONSTANDARD_TOOLS, SOURCE_SYNTHETIC),
    EvalCase(21, "非标改装（加装部件）",
             "2021年福特Mustang加装了涡轮增压器，想买2.3T EcoBoost专用排气系统，能直接装上吗？",
             TaskType.NONSTANDARD_REVIEW.value, RouteDecision.TECH_REVIEW, NONSTANDARD_TOOLS, SOURCE_SYNTHETIC),
    EvalCase(22, "客户分析", "请分析客户 B204 的采购情况",
             TaskType.ANALYSIS_REPORT.value, RouteDecision.ANALYSIS_REPORT, ANALYSIS_TOOLS, SOURCE_SYNTHETIC),
    EvalCase(23, "客户分析", "给 cust_002 出一份采购报告",
             TaskType.ANALYSIS_REPORT.value, RouteDecision.ANALYSIS_REPORT, ANALYSIS_TOOLS, SOURCE_SYNTHETIC),
    EvalCase(24, "客户分析", "帮我分析一下 cust_001 最近的订单情况",
             TaskType.ANALYSIS_REPORT.value, RouteDecision.ANALYSIS_REPORT, ANALYSIS_TOOLS, SOURCE_SYNTHETIC),
    EvalCase(25, "客户分析", "cust_003 的采购报表，看看采购金额和常买零件",
             TaskType.ANALYSIS_REPORT.value, RouteDecision.ANALYSIS_REPORT, ANALYSIS_TOOLS, SOURCE_SYNTHETIC),
)
