"""In-memory trace of one run (Requirement 8).

A Tracer appends events to a list, in order. Every event is a dict of JSON types, so the
list can live in AgentState and in agent_output, and it survives a JSON round trip. Nothing
is written to MySQL or Redis here. Persistence is deferred (task 6).

Event kinds and their fields (every event also has "at", an ISO time in UTC):

    node_enter   node
    node_exit    node, status ("ok" | "failed"), duration_ms, reason
    transition   from (None for the first node), to, reason
    model_call   node, purpose, model, attempt, status ("ok" | "error"),
                 prompt_tokens, completion_tokens, latency_ms, error_type
    tool_call    node, tool, args_summary (<= 200 chars, no sensitive keys), ok,
                 error_type, duration_ms
    failure      node, error_type, message (<= 300 chars); extraction_mode is also set when
                 parameter extraction fell back to rules after an LLM failure (task 4.13)
    route        task_type, mode, reasons
    run_end      status

call_node wraps one node function. It records the transition into the node, the node entry,
the node exit, and a failure event when the node raises or returns a failure. A failure
that was already recorded during the node's call is not recorded twice.
"""

import time
from datetime import datetime, timezone
from typing import Any, Callable, Optional

from src.tracing.redact import scrub_error

MESSAGE_LIMIT = 300


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


def _ms(started: float) -> float:
    return round((time.monotonic() - started) * 1000, 1)


def _events_in(result: Any, fallback: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The event list of a node result when it carries one (workflow state), else the fallback.

    A node may return a copy of the state, so its exit is written to the copy the next node will see.
    """
    if isinstance(result, dict) and isinstance(result.get("trace_events"), list):
        return result["trace_events"]
    return fallback


def _failure_fields(failure: Any) -> tuple[str, str]:
    if isinstance(failure, dict):
        return str(failure.get("error_type") or "unknown"), str(failure.get("message") or "")
    return "NodeFailure", str(failure)


class Tracer:
    def __init__(self, events: Optional[list[dict[str, Any]]] = None) -> None:
        self._events: list[dict[str, Any]] = [] if events is None else events

    @property
    def events(self) -> list[dict[str, Any]]:
        return self._events

    def current_node(self) -> Optional[str]:
        """The node of the most recent node_enter event, or None before any node has run."""
        for event in reversed(self._events):
            if event["kind"] == "node_enter":
                return event["node"]
        return None

    def node_enter(self, node: str) -> None:
        self._add({"kind": "node_enter", "node": node})

    def node_exit(self, node: str, started: float, status: str, reason: str) -> None:
        self._add({"kind": "node_exit", "node": node, "status": status,
                   "duration_ms": _ms(started), "reason": reason})

    def transition(self, source: Optional[str], target: str, reason: str) -> None:
        self._add({"kind": "transition", "from": source, "to": target, "reason": reason})

    def model_call(self, *, node: str, purpose: str, model: str, attempt: int, status: str,
                   prompt_tokens: Optional[int], completion_tokens: Optional[int],
                   latency_ms: Optional[float], error_type: Optional[str]) -> None:
        self._add({"kind": "model_call", "node": node, "purpose": purpose, "model": model,
                   "attempt": attempt, "status": status, "prompt_tokens": prompt_tokens,
                   "completion_tokens": completion_tokens, "latency_ms": latency_ms,
                   "error_type": error_type})

    def tool_call(self, *, node: str, tool: str, args_summary: str, ok: bool,
                  error_type: Optional[str], duration_ms: float) -> None:
        self._add({"kind": "tool_call", "node": node, "tool": tool, "args_summary": args_summary,
                   "ok": ok, "error_type": error_type, "duration_ms": duration_ms})

    def tool_reused(self, *, node: str, tool: str, args_summary: str) -> None:
        """A repeat of an earlier successful call. Its stored result was returned; nothing was executed."""
        self._add({"kind": "tool_reused", "node": node, "tool": tool, "args_summary": args_summary})

    def failure(self, *, node: str, error_type: str, message: str,
                extraction_mode: Optional[str] = None) -> None:
        event: dict[str, Any] = {"kind": "failure", "node": node, "error_type": error_type,
                                 "message": scrub_error(message)[:MESSAGE_LIMIT]}
        if extraction_mode is not None:
            event["extraction_mode"] = extraction_mode
        self._add(event)

    def route(self, *, task_type: str, mode: str, reasons: list[str]) -> None:
        self._add({"kind": "route", "task_type": task_type, "mode": mode, "reasons": list(reasons)})

    def run_end(self, status: str) -> None:
        self._add({"kind": "run_end", "status": status})

    def call_node(self, name: str, node: Callable[[Any], Any], state: Any, *,
                  reason_of: Callable[[Any], str], start_reason: str = "run_started") -> Any:
        """Run one node and record its transition, entry, exit and failure.

        reason_of reads the reason for leaving the node from its result. start_reason is the
        reason for the first transition, when no node has exited yet.
        """
        previous = self._last_exit()
        source = previous["node"] if previous else None
        self.transition(source, name, previous["reason"] if previous else start_reason)
        self.node_enter(name)

        started = time.monotonic()
        mark = len(self._events)
        try:
            result = node(state)
        except Exception as exc:
            self.failure(node=name, error_type=type(exc).__name__, message=str(exc))
            self.node_exit(name, started, "failed", "")
            raise

        sink = Tracer(_events_in(result, self._events))
        failure = result.get("failure") if isinstance(result, dict) else None
        if failure:
            error_type, message = _failure_fields(failure)
            recorded = {event["error_type"] for event in self._events[mark:] if event["kind"] == "failure"}
            if error_type not in recorded:
                sink.failure(node=name, error_type=error_type, message=message)
        sink.node_exit(name, started, "failed" if failure else "ok", reason_of(result))
        return result

    def _last_exit(self) -> Optional[dict[str, Any]]:
        for event in reversed(self._events):
            if event["kind"] == "node_exit":
                return event
        return None

    def _add(self, fields: dict[str, Any]) -> None:
        self._events.append({**fields, "at": _now()})
