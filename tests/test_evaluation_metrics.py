"""评测指标的单元测试（任务 8.2）。输入为小的已知列表，期望值可以手算。"""

import pytest

from src.evaluation import metrics


def test_three_correct_out_of_four_is_seventy_five_percent():
    result = metrics.accuracy([True, True, True, False])
    assert result == {"correct": 3, "n": 4, "rate": 0.75}


def test_accuracy_over_no_cases_is_not_applicable_not_zero():
    assert metrics.accuracy([]) == {"correct": 0, "n": 0, "rate": None}


def test_tool_selection_with_empty_set_is_not_applicable():
    assert metrics.tool_selection_accuracy([]) == {"correct": 0, "n": 0, "rate": None}


def test_tool_selection_with_only_cases_without_expected_tools_is_not_applicable():
    assert metrics.tool_selection_accuracy([None, None]) == {"correct": 0, "n": 0, "rate": None}


def test_tool_selection_skips_cases_without_expected_tools():
    result = metrics.tool_selection_accuracy([None, True, False, None])
    assert result == {"correct": 1, "n": 2, "rate": 0.5}


def test_tool_selection_needs_every_expected_tool():
    expected = ("a", "b")
    allowlist = ("a", "b", "c")
    assert metrics.tool_selection_correct(expected, ["a", "b"], allowlist)
    assert not metrics.tool_selection_correct(expected, ["a"], allowlist)
    assert not metrics.tool_selection_correct(expected, [], allowlist)


def test_tool_selection_rejects_a_call_outside_the_allowlist_but_accepts_repeats():
    expected = ("a", "b")
    allowlist = ("a", "b", "c")
    assert not metrics.tool_selection_correct(expected, ["a", "b", "d"], allowlist)
    assert metrics.tool_selection_correct(expected, ["a", "a", "b"], allowlist)


def test_nearest_rank_p50_and_p95_on_twenty_known_values():
    values = list(range(1, 21))
    assert metrics.nearest_rank(values, 50) == 10  # rank ceil(0.5 * 20) = 10
    assert metrics.nearest_rank(values, 95) == 19  # rank ceil(0.95 * 20) = 19


def test_nearest_rank_on_unsorted_five_values():
    values = [35, 15, 50, 20, 40]
    assert metrics.nearest_rank(values, 50) == 35  # rank ceil(2.5) = 3
    assert metrics.nearest_rank(values, 95) == 50  # rank ceil(4.75) = 5


def test_nearest_rank_p95_of_twelve_values_is_the_maximum():
    values = [float(v) for v in range(1, 13)]
    assert metrics.nearest_rank(values, 95) == 12.0  # rank ceil(11.4) = 12


def test_nearest_rank_of_nothing_is_none_and_bad_percentile_is_rejected():
    assert metrics.nearest_rank([], 50) is None
    with pytest.raises(ValueError):
        metrics.nearest_rank([1.0], 0)


def test_mean_by_groups_and_counts_in_first_seen_order():
    result = metrics.mean_by([("a", 1.0), ("b", 4.0), ("a", 3.0)])
    assert result == {"a": {"n": 2, "mean": 2.0}, "b": {"n": 1, "mean": 4.0}}
    assert list(result) == ["a", "b"]


def test_mean_of_nothing_is_none():
    assert metrics.mean([]) is None
