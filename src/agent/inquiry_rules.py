"""
询盘规则解析
用确定性规则从询盘原文中识别：客户编号、额外折扣要求、复购意图、多个零件类别。
这些信息直接决定路由（审批/复购/多SKU），不依赖LLM输出，保证演示结果稳定。
"""

import re
from typing import List, Optional

# 零件类别关键词（顺序即多SKU报价中的行顺序）
PART_TYPE_KEYWORDS = {
    "body_panels": ["车身面板", "车身", "面板", "body panel", "宽体"],
    "exhaust": ["排气", "exhaust"],
    "brake": ["刹车", "制动", "brake"],
    "suspension": ["悬挂", "悬架", "避震", "升高", "lift kit", "suspension"],
    "radiator": ["散热器", "水箱", "radiator"],
}

REPURCHASE_KEYWORDS = [
    "复购", "上次", "上一次", "再订", "再来一批", "同样的", "一样的", "按历史",
    "reorder", "re-order", "same as last", "last order",
]


CUSTOMER_ID_PATTERN = re.compile(r"(?<![A-Za-z0-9])([A-Z]\d{3}|cust_\d{3})(?![A-Za-z0-9])")


def extract_customer_id(text: str) -> Optional[str]:
    """客户编号格式：1个大写字母+3位数字（如 B204），或 cust_ 加3位数字（如 cust_001）。
    前后不能紧跟字母或数字。"""
    match = CUSTOMER_ID_PATTERN.search(text)
    return match.group(1) if match else None


def extract_requested_discount(text: str) -> float:
    """
    识别客户在报价基础上额外要求的折扣，返回小数（8% → 0.08），没有则返回0.0。
    支持："额外8%折扣"、"再给8%"、"再便宜8%"、"extra 8%"、"8% extra/additional"、"再打9折"
    """
    lower = text.lower()
    patterns = [
        r"(?:额外|另外|再)(?:给|打|优惠|便宜|多给|让)?\s*(\d+(?:\.\d+)?)\s*%",
        r"(?:extra|additional)\s*(\d+(?:\.\d+)?)\s*%",
        r"(\d+(?:\.\d+)?)\s*%\s*(?:extra|additional|more)",
    ]
    for pattern in patterns:
        match = re.search(pattern, lower)
        if match:
            value = float(match.group(1)) / 100
            if 0 < value < 1:
                return value

    # "再打9折" / "额外打9.5折" → 10% / 5%
    match = re.search(r"(?:额外|另外|再)打\s*(\d(?:\.\d)?)\s*折", text)
    if match:
        value = 1 - float(match.group(1)) / 10
        if 0 < value < 1:
            return round(value, 4)
    return 0.0


def is_repurchase(text: str) -> bool:
    lower = text.lower()
    return any(keyword in lower for keyword in REPURCHASE_KEYWORDS)


def extract_part_types(text: str) -> List[str]:
    """按关键词找出询盘提到的所有零件类别（去重，保持固定顺序）"""
    lower = text.lower()
    return [
        part_type
        for part_type, keywords in PART_TYPE_KEYWORDS.items()
        if any(keyword in lower for keyword in keywords)
    ]
