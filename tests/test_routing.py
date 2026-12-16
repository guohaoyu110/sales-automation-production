"""
Router 表驱动测试（任务 3.1、3.2）与规则特征提取测试。

Validates: Requirements 1.1, 1.2, 1.3, 1.5
"""

from collections import Counter

import pytest

from src.routing import MODE_BY_TASK, TaskType, classify, extract_features, route

STANDARD = TaskType.STANDARD_QUOTE
FOLLOWUP = TaskType.FOLLOWUP
MULTI = TaskType.MULTI_PART
DISCOUNT = TaskType.DISCOUNT_APPROVAL
NONSTANDARD = TaskType.NONSTANDARD_REVIEW
ANALYSIS = TaskType.ANALYSIS_REPORT

# 每类任务至少 3 条（不含优先级冲突用例之外的普通用例）
TABLE = [
    # 标准报价
    ("丰田FJ40的车身面板，1978年的，要2套", STANDARD),
    ("Jeep Wrangler的悬挂套件，要升高4寸的", STANDARD),
    ("Chevy K10的刹车系统", STANDARD),
    ("福特Mustang的排气系统，2.3T EcoBoost发动机", STANDARD),
    ("B204 上次的同样的零件", STANDARD),
    # 参数缺失追问
    ("", FOLLOWUP),
    ("我想买一些零件", FOLLOWUP),
    ("福特Mustang的排气系统", FOLLOWUP),
    # 多件组合报价
    ("丰田FJ40 悬挂套件和刹车系统，1978年", MULTI),
    ("丰田FJ40 车身面板和悬挂套件，1978年", MULTI),
    ("Chevy K10 刹车和散热器", MULTI),
    ("1995年的Jeep Wrangler YJ，想同时买刹车改装套件和4寸升高套件，各1套", MULTI),  # 案例 11：标准套件名含"改装"，不是非标
    # 折扣审批
    ("丰田FJ40的车身面板，1978年，要2套，额外8%折扣", DISCOUNT),
    ("Chevy K10的刹车系统，再打9折", DISCOUNT),
    ("Jeep Wrangler的悬挂套件，extra 5% off", DISCOUNT),
    ("丰田FJ40的车身面板，改装 LS3 发动机", NONSTANDARD),
    ("丰田FJ40的车身面板，非标定制，1978年", NONSTANDARD),
    ("Jeep Wrangler的悬挂套件，加装 custom 支架", NONSTANDARD),
    ("我的丰田Land Cruiser FJ60（1985年）已经换装了LS3 V8发动机，想买一个标准散热器，能直接装上吗？", NONSTANDARD),  # 案例 9
    ("1972年道奇Charger，想做一套定制宽体套件", NONSTANDARD),  # 案例 10
    ("我的1978年丰田FJ40换装了5.0L V8发动机，车身面板还能直接装吗？", NONSTANDARD),  # 案例 20
    ("2021年福特Mustang加装了涡轮增压器，想买2.3T EcoBoost专用排气系统，能直接装上吗？", NONSTANDARD),  # 案例 21
    # 客户分析与报告
    ("请分析客户 B204 的采购情况", ANALYSIS),
    ("给 cust_001 出一份采购报告", ANALYSIS),
    ("B204 最近的订单报表", ANALYSIS),
    # 优先级冲突：较高优先级的类型胜出
    ("帮我分析一下这个", ANALYSIS),                       # 客户分析 > 参数缺失
    ("请分析 B204 的改装记录", ANALYSIS),                  # 客户分析 > 非标改装
    ("请分析 B204 的采购，额外8%折扣", ANALYSIS),          # 客户分析 > 折扣审批
    ("丰田FJ40 换装 LS3", FOLLOWUP),                      # 参数缺失 > 非标改装（缺零件类型）
    ("丰田FJ40 车身面板和悬挂套件 已改装", NONSTANDARD),    # 非标改装 > 多件组合（原输入为泛化的"改装"，该词已移除）
    ("丰田FJ40的车身面板，已改装，额外8%折扣", NONSTANDARD),  # 非标改装 > 折扣审批（原输入为泛化的"改装"，该词已移除）
    ("丰田FJ40 车身面板和悬挂套件，额外8%折扣", MULTI),     # 多件组合 > 折扣审批
    ("丰田FJ40的车身面板，1978年，要2套，额外8%折扣", DISCOUNT),  # 折扣审批 > 标准报价
]


@pytest.mark.parametrize("inquiry, expected", TABLE)
def test_route_table(inquiry, expected):
    decision = route(inquiry)

    assert decision.task_type == expected
    assert decision.mode == MODE_BY_TASK[expected]
    assert decision.reasons, "every decision must carry at least one reason"


def test_table_has_at_least_three_cases_per_task_type():
    counts = Counter(expected for _, expected in TABLE)

    for task_type in TaskType:
        assert counts[task_type] >= 3, f"{task_type.value} has only {counts[task_type]} cases"


def test_modes_follow_requirement_1_3():
    assert {t for t, m in MODE_BY_TASK.items() if m == "agent"} == {NONSTANDARD, ANALYSIS}
    assert {t for t, m in MODE_BY_TASK.items() if m == "workflow"} == {STANDARD, FOLLOWUP, MULTI, DISCOUNT}


@pytest.mark.parametrize("inquiry, expected", TABLE)
def test_same_input_gives_same_decision_on_repeated_runs(inquiry, expected):
    """P1: the Router is a pure function, so repeated runs on the same input return the same decision."""
    first = route(inquiry)

    for _ in range(25):
        assert route(inquiry) == first
        assert classify(extract_features(inquiry)) == first


def test_losing_rules_are_recorded_in_reasons():
    decision = route("请分析客户 B204 的采购情况，额外8%折扣")

    assert decision.task_type == ANALYSIS
    assert decision.reasons[0].startswith("客户分析与报告")
    assert any("未采用" in reason and "折扣审批" in reason for reason in decision.reasons)


def test_missing_vehicle_and_part_is_followup_with_missing_fields():
    features = extract_features("我想买一些零件")

    assert features.missing_fields == ["车辆品牌", "车辆型号", "零件类型"]
    assert route("我想买一些零件").task_type == FOLLOWUP


def test_exhaust_without_engine_is_followup_with_engine_field():
    features = extract_features("福特Mustang的排气系统")

    assert features.make == "ford"
    assert features.model == "mustang"
    assert features.missing_fields == ["发动机型号"]


@pytest.mark.parametrize("inquiry", ["2.3T EcoBoost", "5.0L V8", "发动机 2.3T"])
def test_engine_statement_clears_exhaust_engine_requirement(inquiry):
    features = extract_features(f"福特Mustang的排气系统，{inquiry}")

    assert features.engine_stated is True
    assert "发动机型号" not in features.missing_fields


def test_model_without_brand_infers_brand():
    features = extract_features("Mustang 的车身面板")

    assert features.make == "ford"
    assert features.missing_fields == []


def test_repurchase_with_customer_id_needs_no_vehicle_fields():
    features = extract_features("B204 上次的同样的零件")

    assert features.customer_id == "B204"
    assert features.is_repurchase is True
    assert features.missing_fields == []


def test_repurchase_without_customer_id_is_not_repurchase():
    features = extract_features("上次的同样的零件")

    assert features.is_repurchase is False
    assert features.missing_fields == ["车辆品牌", "车辆型号", "零件类型"]


def test_brake_conversion_kit_is_not_nonstandard():
    """'brake_conversion' is a standard brake kit (see knowledge.py), so it must not trigger the non-standard rule."""
    features = extract_features("Chevy K10 brake_conversion 刹车套件")

    assert features.nonstandard_hits == []
    assert route("Chevy K10 brake_conversion 刹车套件").task_type == STANDARD


def test_discount_percentage_is_extracted_as_fraction():
    features = extract_features("丰田FJ40的车身面板，额外8%折扣")

    assert features.requested_discount == pytest.approx(0.08)


def test_case_10_dodge_charger_wide_body_is_nonstandard_review_with_no_missing_fields():
    text = "1972年道奇Charger，想做一套定制宽体套件"
    features = extract_features(text)

    assert features.make == "dodge"
    assert features.model == "charger"
    assert features.part_types == ["body_panels"]
    assert features.missing_fields == []
    decision = route(text)
    assert decision.task_type == NONSTANDARD
    assert decision.mode == "agent"


def test_case_11_brake_kit_name_does_not_trigger_nonstandard_and_routes_to_multi_part():
    text = "1995年的Jeep Wrangler YJ，想同时买刹车改装套件和4寸升高套件，各1套"
    features = extract_features(text)

    assert features.part_types == ["brake", "suspension"]
    assert features.nonstandard_hits == []
    decision = route(text)
    assert decision.task_type == MULTI
    assert all("非标改装复核" not in reason for reason in decision.reasons)


@pytest.mark.parametrize("inquiry", ["刹车改装套件", "Chevy K10 刹车改装套件"])
def test_standard_kit_name_containing_gaizhuang_adds_no_nonstandard_hit(inquiry):
    assert extract_features(inquiry).nonstandard_hits == []


@pytest.mark.parametrize("phrase", ["改装车", "改装过", "已改装", "改装了"])
def test_explicit_modified_phrases_each_produce_a_nonstandard_hit(phrase):
    features = extract_features(f"丰田FJ40的车身面板，{phrase}")

    assert phrase in features.nonstandard_hits
    assert route(f"丰田FJ40的车身面板，{phrase}").task_type == NONSTANDARD
