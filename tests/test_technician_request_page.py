"""Threshold text on the technician review request page (task 4.15).

technician_request_texts in src/agent/output_display.py builds the warning and the metric delta. It uses
review_reason_text, the same rule as the work order, and reads the configured confidence threshold.

Validates: Requirements 6.2, 8.3
"""

from src.agent.output_display import technician_request_texts
from src.utils.config_manager import get_config


def _result(task_type: str, confidence: float) -> dict:
    return {"task_type": task_type, "confidence_score": confidence}


def test_forced_review_at_high_confidence_does_not_say_below_threshold(monkeypatch):
    monkeypatch.setattr(get_config().business, "confidence_threshold", 0.7)

    warning, delta = technician_request_texts(_result("nonstandard_review", 0.9))

    assert "低于" not in warning
    assert "非标改装，按规则需技师复核；匹配置信度 **90%**（阈值 70%）" in warning
    assert delta == "20% vs 阈值70%"


def test_low_confidence_review_says_below_the_configured_threshold(monkeypatch):
    monkeypatch.setattr(get_config().business, "confidence_threshold", 0.7)

    warning, delta = technician_request_texts(_result("standard_quote", 0.5))

    assert warning.startswith("🔧 匹配置信度 **50%**，低于 70% 阈值：系统不提供自动兼容性承诺")
    assert delta == "-20% vs 阈值70%"


def test_changed_configured_threshold_is_reflected_in_the_warning_and_delta(monkeypatch):
    monkeypatch.setattr(get_config().business, "confidence_threshold", 0.6)

    warning, delta = technician_request_texts(_result("standard_quote", 0.5))

    assert "低于 60% 阈值" in warning
    assert delta == "-10% vs 阈值60%"
    assert "70%" not in warning + delta
