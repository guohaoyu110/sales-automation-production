"""评测指标（任务 8.2，Requirement 9.2）。

纯函数，只处理运行记录，不调用模型。比率的分母为 0 时返回 None，表示不适用，不返回 0。

- 准确率：判对的用例数 / 参与判定的用例数 N。
- 工具选择准确率：只统计有期望工具的用例（flag 不为 None）。
- 延迟百分位：最近秩法（nearest-rank）。N 个值从小到大排序，第 p 百分位取第 ceil(p * N / 100) 个值。
"""

import math
from typing import Dict, Iterable, Optional, Sequence, Tuple


def ratio(correct: int, n: int) -> Optional[float]:
    return correct / n if n else None


def accuracy(outcomes: Sequence[bool]) -> Dict[str, object]:
    """判对的比例。返回判对数、N 与比率（N 为 0 时比率为 None）。"""
    correct = sum(1 for outcome in outcomes if outcome)
    return {"correct": correct, "n": len(outcomes), "rate": ratio(correct, len(outcomes))}


def tool_selection_correct(expected: Sequence[str], called: Sequence[str], allowlist: Sequence[str]) -> bool:
    """期望工具全部被调用，且没有调用允许列表之外的工具。

    called 包含被拒绝的调用（它们也计为调用），所以调用允许列表之外的工具一定判为不正确。
    """
    called_set = set(called)
    return set(expected) <= called_set and called_set <= set(allowlist)


def tool_selection_accuracy(flags: Sequence[Optional[bool]]) -> Dict[str, object]:
    """flags 中每项对应一条用例。None 表示该用例没有期望工具，不计入 N。"""
    return accuracy([flag for flag in flags if flag is not None])


def nearest_rank(values: Sequence[float], p: float) -> Optional[float]:
    """最近秩法百分位。values 为空时返回 None。p 必须在 (0, 100] 内。"""
    if not 0 < p <= 100:
        raise ValueError(f"percentile must be in (0, 100], got {p}")
    if not values:
        return None
    ordered = sorted(values)
    rank = math.ceil(p * len(ordered) / 100)
    return ordered[rank - 1]


def mean(values: Sequence[float]) -> Optional[float]:
    return sum(values) / len(values) if values else None


def mean_by(pairs: Iterable[Tuple[str, float]]) -> Dict[str, Dict[str, object]]:
    """按键分组求平均。返回 {键: {"n": 数量, "mean": 平均值}}，键按首次出现的顺序排列。"""
    groups: Dict[str, list] = {}
    for key, value in pairs:
        groups.setdefault(key, []).append(value)
    return {key: {"n": len(values), "mean": mean(values)} for key, values in groups.items()}
