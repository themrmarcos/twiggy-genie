"""Per-request metrics and optional event sink, no global customer data."""
import os
from contextvars import ContextVar
from dataclasses import dataclass, field
from typing import Any

@dataclass
class ChatMetrics:
    tool_calls: int = 0
    model_calls: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    usage_reported: bool = False
    events: Any = None
    trace: list = field(default_factory=list)

current_metrics: ContextVar[ChatMetrics | None] = ContextVar("chat_metrics", default=None)

def emit(kind, payload):
    m = current_metrics.get()
    if m is not None and m.events is not None:
        m.events.put_nowait({"type":kind, **payload})

def model_usage(data):
    m=current_metrics.get()
    if m is None: return
    usage=data.get("usage") or {}
    if usage:
        m.usage_reported=True
        m.input_tokens += int(usage.get("prompt_tokens") or 0)
        m.output_tokens += int(usage.get("completion_tokens") or 0)

def summary(m):
    local = os.getenv("GENIE_INFERENCE_MODE", "local").lower() == "local"
    return {"tool_calls":m.tool_calls,"model_calls":m.model_calls,
            "input_tokens":m.input_tokens if m.usage_reported else None,
            "output_tokens":m.output_tokens if m.usage_reported else None,
            "local_model":local,"api_cost_usd":0.0 if local else None,
            "cost_note":("Local LM Studio inference; API usage fee only, excludes compute/electricity." if local else "Hosted inference cost is not measured by this application; consult provider usage reports.")}
