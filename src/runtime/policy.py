"""Limits and tool allowlists for the Agent_Subgraph (Requirements 2.2, 2.3, 6.1).

Defaults: 6 tool calls per run (the 4 planned lookups plus 2 spare), 10 s per tool call, 45 s per run,
30 s per model call, and up to 2 retries on timeout or 5xx.
"""

import os
from dataclasses import dataclass

from src.routing.router import TaskType

# Tools the agent may call, per task type. Tools not listed here are never executed.
ALLOWED_TOOLS: dict[str, tuple[str, ...]] = {
    TaskType.NONSTANDARD_REVIEW.value: (
        "fitment_lookup",
        "install_rules_lookup",
        "modification_lookup",
        "manual_search",
    ),
    TaskType.ANALYSIS_REPORT.value: (
        "customer_history",
        "sales_analysis",
        "report_generation",
    ),
}


def allowed_tools_for(task_type: str) -> tuple[str, ...]:
    try:
        return ALLOWED_TOOLS[task_type]
    except KeyError as exc:
        raise ValueError(f"task type {task_type!r} has no agent tool allowlist") from exc


class RunDeadlineExceeded(Exception):
    """The whole-run time limit has passed. Raised before a model or tool call would start."""


@dataclass(frozen=True)
class AgentPolicy:
    max_tool_calls: int = 6
    tool_timeout_s: float = 10.0
    run_timeout_s: float = 45.0
    model_timeout_s: float = 30.0
    model_max_retries: int = 2
    # Retry delays: backoff_base_s, then 2 * backoff_base_s. The spec does not fix the base.
    backoff_base_s: float = 1.0

    def __post_init__(self) -> None:
        if self.max_tool_calls < 1:
            raise ValueError("max_tool_calls must be at least 1")
        for name in ("tool_timeout_s", "run_timeout_s", "model_timeout_s"):
            if getattr(self, name) <= 0:
                raise ValueError(f"{name} must be positive")
        if self.model_max_retries < 0 or self.backoff_base_s < 0:
            raise ValueError("model_max_retries and backoff_base_s must not be negative")

    @classmethod
    def from_env(cls) -> "AgentPolicy":
        """Read AGENT_MAX_TOOL_CALLS when set. The other limits are fixed by the spec."""
        raw = os.getenv("AGENT_MAX_TOOL_CALLS")
        return cls(max_tool_calls=int(raw)) if raw else cls()
