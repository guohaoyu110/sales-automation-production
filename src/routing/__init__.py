"""任务路由：规则特征提取（features）与纯函数 Router（router）。"""

from src.routing.features import InquiryFeatures, extract_features
from src.routing.router import MODE_BY_TASK, TASK_LABELS, RoutingDecision, TaskType, classify, route

__all__ = [
    "InquiryFeatures",
    "MODE_BY_TASK",
    "RoutingDecision",
    "TASK_LABELS",
    "TaskType",
    "classify",
    "extract_features",
    "route",
]
