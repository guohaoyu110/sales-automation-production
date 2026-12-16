"""
任务路由（纯函数）。

classify 只依赖 InquiryFeatures，不调用模型，不读取数据库。
优先级（D1）：客户分析 > 参数缺失 > 非标改装 > 多件组合 > 折扣审批 > 标准报价。
执行模式（Requirement 1.3）：客户分析与非标改装复核为 agent，其余为 workflow。
"""

from enum import Enum
from typing import Callable, List, Literal, Tuple

from pydantic import BaseModel, ConfigDict

from src.routing.features import InquiryFeatures, extract_features


class TaskType(str, Enum):
    STANDARD_QUOTE = "standard_quote"
    FOLLOWUP = "followup"
    MULTI_PART = "multi_part"
    DISCOUNT_APPROVAL = "discount_approval"
    NONSTANDARD_REVIEW = "nonstandard_review"
    ANALYSIS_REPORT = "analysis_report"


TASK_LABELS = {
    TaskType.STANDARD_QUOTE: "标准报价",
    TaskType.FOLLOWUP: "参数缺失追问",
    TaskType.MULTI_PART: "多件组合报价",
    TaskType.DISCOUNT_APPROVAL: "折扣审批",
    TaskType.NONSTANDARD_REVIEW: "非标改装复核",
    TaskType.ANALYSIS_REPORT: "客户分析与报告",
}

MODE_BY_TASK = {
    TaskType.STANDARD_QUOTE: "workflow",
    TaskType.FOLLOWUP: "workflow",
    TaskType.MULTI_PART: "workflow",
    TaskType.DISCOUNT_APPROVAL: "workflow",
    TaskType.NONSTANDARD_REVIEW: "agent",
    TaskType.ANALYSIS_REPORT: "agent",
}


class RoutingDecision(BaseModel):
    model_config = ConfigDict(frozen=True)

    task_type: TaskType
    mode: Literal["workflow", "agent"]
    reasons: List[str]


# 按优先级排列：(任务类型, 命中条件, 依据描述)
_RULES: List[Tuple[TaskType, Callable[[InquiryFeatures], bool], Callable[[InquiryFeatures], str]]] = [
    (
        TaskType.ANALYSIS_REPORT,
        lambda f: f.analysis_intent,
        lambda f: "询盘包含分析或报告意图",
    ),
    (
        TaskType.FOLLOWUP,
        lambda f: bool(f.missing_fields),
        lambda f: "缺少 " + "、".join(f.missing_fields),
    ),
    (
        TaskType.NONSTANDARD_REVIEW,
        lambda f: bool(f.nonstandard_hits),
        lambda f: "非标改装关键词: " + "、".join(f.nonstandard_hits),
    ),
    (
        TaskType.MULTI_PART,
        lambda f: len(f.part_types) >= 2,
        lambda f: f"零件类别 {len(f.part_types)} 个",
    ),
    (
        TaskType.DISCOUNT_APPROVAL,
        lambda f: f.requested_discount > 0,
        lambda f: f"客户要求额外折扣 {f.requested_discount * 100:g}%",
    ),
]


def classify(features: InquiryFeatures) -> RoutingDecision:
    """判定任务类型与执行模式。命中多条规则时取优先级最高的一条，其余记入 reasons。"""
    hits = [
        (task_type, describe(features))
        for task_type, matches, describe in _RULES
        if matches(features)
    ]
    if not hits:
        task_type = TaskType.STANDARD_QUOTE
        reasons = ["未命中特殊规则，按标准报价处理"]
    else:
        task_type, winning_reason = hits[0]
        reasons = [f"{TASK_LABELS[task_type]}：{winning_reason}"]
        reasons += [
            f"同时命中（优先级较低，未采用）{TASK_LABELS[other]}：{reason}"
            for other, reason in hits[1:]
        ]
    return RoutingDecision(task_type=task_type, mode=MODE_BY_TASK[task_type], reasons=reasons)


def route(inquiry_text: str) -> RoutingDecision:
    """从询盘文本到路由结果的完整路径：规则提取特征，再判定。"""
    return classify(extract_features(inquiry_text))
