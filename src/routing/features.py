"""
询盘特征提取（规则，不调用模型）。

输出 InquiryFeatures，由 Router 纯函数判定任务类型。
车型、零件、折扣、客户编号的规则复用第一阶段 src/agent/inquiry_rules.py；
车型关键词与第一阶段 llm_service 的降级提取保持一致，并补充 fj60（已知非标改装车型）。
"""

import re
from typing import Dict, List, Optional

from pydantic import BaseModel, ConfigDict

from src.agent import inquiry_rules

# 品牌与型号关键词（小写匹配）。canonical 名称与第一阶段 VehicleParams 的取值一致
MAKE_KEYWORDS: Dict[str, List[str]] = {
    "toyota": ["toyota", "丰田", "land cruiser"],
    "ford": ["ford", "福特"],
    "chevy": ["chevy", "chevrolet", "雪佛兰"],
    "jeep": ["jeep", "吉普"],
    "dodge": ["dodge", "道奇"],
}

MODEL_KEYWORDS: Dict[str, List[str]] = {
    "fj40": ["fj40", "fj 40", "fj-40"],
    "fj60": ["fj60", "fj 60", "fj-60"],
    "mustang": ["mustang"],
    "k10": ["k10", "k 10", "k-10"],
    "wrangler_yj": ["wrangler"],
    "charger": ["charger"],
}

# 只识别到型号时，由型号推出品牌
MODEL_MAKE: Dict[str, str] = {
    "fj40": "toyota",
    "fj60": "toyota",
    "mustang": "ford",
    "k10": "chevy",
    "wrangler_yj": "jeep",
    "charger": "dodge",
}

# 客户分析与报告的意图关键词
ANALYSIS_KEYWORDS: List[str] = ["分析", "报告", "报表", "analy", "report"]

# 非标改装关键词。注意不能用 "conversion"：brake_conversion 是标准刹车改装套件（见 knowledge.py）。
# 泛化的"改装"已移除：它会匹配标准套件名"刹车改装套件"，把标准件询盘误判为非标改装。
# 改用表示车辆已被改装的明确表述。
NONSTANDARD_KEYWORDS: List[str] = [
    "非标", "定制", "改造", "换装", "加装",
    "改装车", "改装过", "已改装", "改装了",
    "swap", "custom", "modified", "ls3",
]

# 发动机信息：排量（2.3T、5.0L）、EcoBoost、V6/V8、或直接提到"排量"。
# Router 与工作流的参数提取共用此规则，保证两边对"是否已说明发动机"的判断一致。
ENGINE_PATTERN = re.compile(r"\d\.\d\s*[lt]\b|ecoboost|\bv[68]\b|排量", re.IGNORECASE)


class InquiryFeatures(BaseModel):
    """从询盘文本中规则提取的特征。字段为空或为 False 表示未识别到。"""

    model_config = ConfigDict(frozen=True)

    analysis_intent: bool
    customer_id: Optional[str]
    is_repurchase: bool
    make: Optional[str]
    model: Optional[str]
    part_types: List[str]
    engine_stated: bool
    nonstandard_hits: List[str]
    requested_discount: float
    missing_fields: List[str]


def extract_engine_text(inquiry_text: str) -> Optional[str]:
    """返回询盘中说明发动机的片段（如 "2.3T"、"EcoBoost"），没有则返回 None。"""
    match = ENGINE_PATTERN.search(inquiry_text or "")
    return match.group(0) if match else None


def _first_match(lower_text: str, keywords: Dict[str, List[str]]) -> Optional[str]:
    for canonical, words in keywords.items():
        if any(word in lower_text for word in words):
            return canonical
    return None


def _missing_fields(
    make: Optional[str],
    model: Optional[str],
    part_types: List[str],
    engine_stated: bool,
    is_repurchase: bool,
) -> List[str]:
    """与第一阶段 check_missing_critical_fields 的规则一致。复购按历史订单报价，不要求车辆参数。"""
    if is_repurchase:
        return []
    missing = []
    if make is None:
        missing.append("车辆品牌")
    if model is None:
        missing.append("车辆型号")
    if not part_types:
        missing.append("零件类型")
    elif "exhaust" in part_types and not engine_stated:
        missing.append("发动机型号")
    return missing


def extract_features(inquiry_text: str) -> InquiryFeatures:
    """规则提取询盘特征。相同文本总是得到相同结果。"""
    text = (inquiry_text or "").strip()
    lower = text.lower()

    customer_id = inquiry_rules.extract_customer_id(text)
    is_repurchase = customer_id is not None and inquiry_rules.is_repurchase(text)
    make = _first_match(lower, MAKE_KEYWORDS)
    model = _first_match(lower, MODEL_KEYWORDS)
    if make is None and model is not None:
        make = MODEL_MAKE[model]
    part_types = inquiry_rules.extract_part_types(text)
    engine_stated = extract_engine_text(text) is not None

    return InquiryFeatures(
        analysis_intent=any(word in lower for word in ANALYSIS_KEYWORDS),
        customer_id=customer_id,
        is_repurchase=is_repurchase,
        make=make,
        model=model,
        part_types=part_types,
        engine_stated=engine_stated,
        nonstandard_hits=[word for word in NONSTANDARD_KEYWORDS if word in lower],
        requested_discount=inquiry_rules.extract_requested_discount(text),
        missing_fields=_missing_fields(make, model, part_types, engine_stated, is_repurchase),
    )
