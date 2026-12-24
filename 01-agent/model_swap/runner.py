"""One conversation turn as a stream of wire events.

``run_turn`` is the only function the adapters (FastAPI SSE, Lambda, AgentCore) call. It does
four things the SDK does not do for us:

1. validates input at the trust boundary (session id, prompt length, mode, model allowlist);
2. keeps one agent per session in process, rebuilt from the session store on a cache miss;
3. switches the model by assigning ``agent.model`` (the messages stay where they are);
4. turns SDK stream events into small JSON-safe dicts and adds the numbers the UI shows.

Wire events (``type``): ``model_switched``, ``text``, ``tool_use``, ``tool_result``, ``result``,
``metrics``, ``memory``, ``error``.
"""

from __future__ import annotations

import logging
import os
import re
import time
from collections import OrderedDict
from collections.abc import AsyncIterator
from dataclasses import dataclass
from typing import Any

from strands import Agent
from strands.vended_plugins.cost_estimator import GenAIPricesEstimator

from . import state
from .agent import MODES, build_agent
from .registry import ModelNotAllowed, ModelUnavailable, build_model, get_info
from .secrets import redact

logger = logging.getLogger(__name__)

_SESSION_ID = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
_TOOL_RESULT_CHARS = 2000


def _max_prompt_chars() -> int:
    return int(os.environ.get("MAX_PROMPT_CHARS", "4000"))


def _max_cached_sessions() -> int:
    return int(os.environ.get("MAX_CACHED_SESSIONS", "32"))


class ModeMismatch(ValueError):
    """The session id already runs in another mode; a mode change needs a new session id."""


@dataclass
class _Entry:
    mode: str
    spec: str
    agent: Agent


# Bounded: a miss is cheap because the conversation is rebuilt from the session store.
_CACHE: OrderedDict[str, _Entry] = OrderedDict()


def reset_cache() -> None:
    """Forget cached agents (tests, or after changing the pack)."""
    _CACHE.clear()


def get_agent(session_id: str, mode: str, model_spec: str) -> tuple[Agent, str | None]:
    """Return the session's agent on ``model_spec`` and the previous spec if the model changed.

    The model switch is the whole feature: ``agent.model`` is read on every model call, so
    assigning it keeps ``agent.messages``, tools, skills and memory untouched.
    """
    entry = _CACHE.get(session_id)
    if entry is None:
        entry = _Entry(mode, model_spec, build_agent(mode, model_spec, session_id))
        _CACHE[session_id] = entry
        while len(_CACHE) > _max_cached_sessions():
            _CACHE.popitem(last=False)
        return entry.agent, None
    _CACHE.move_to_end(session_id)
    if entry.mode != mode:
        raise ModeMismatch(f"session runs in mode {entry.mode!r}; use a new session id for {mode!r}")
    previous = None
    if entry.spec != model_spec:
        entry.agent.model = build_model(model_spec)  # build first: a failure leaves the old model
        previous, entry.spec = entry.spec, model_spec
    return entry.agent, previous


def _validate(session_id: str, prompt: str, mode: str, model_spec: str) -> None:
    if not _SESSION_ID.match(session_id):
        raise ValueError("session_id must be 1-64 characters of letters, digits, '-' or '_'")
    if not prompt.strip():
        raise ValueError("prompt is empty")
    if len(prompt) > _max_prompt_chars():
        raise ValueError(f"prompt is longer than {_max_prompt_chars()} characters")
    if mode not in MODES:
        raise ValueError(f"mode must be one of {MODES}")
    get_info(model_spec)  # raises ModelNotAllowed


def _blocks(message: dict[str, Any]) -> list[dict[str, Any]]:
    """Wire events for the tool blocks of one SDK message."""
    events: list[dict[str, Any]] = []
    for block in message.get("content", []):
        if "toolUse" in block:
            use = block["toolUse"]
            events.append(
                {
                    "type": "tool_use",
                    "id": use["toolUseId"],
                    "name": use["name"],
                    "input": use.get("input", {}),
                }
            )
        elif "toolResult" in block:
            res = block["toolResult"]
            text = " ".join(str(c.get("text", c)) for c in res.get("content", []))
            events.append(
                {
                    "type": "tool_result",
                    "id": res["toolUseId"],
                    "status": res.get("status", "success"),
                    "text": redact(text[:_TOOL_RESULT_CHARS]),
                }
            )
    return events


def _metrics(agent: Agent, result: Any, spec: str, started: float) -> dict[str, Any]:
    info = get_info(spec)
    event: dict[str, Any] = {
        "type": "metrics",
        "model": spec,
        "show_tokens": info.show_tokens,
        "latency_ms": round((time.perf_counter() - started) * 1000),
        "messages": len(agent.messages),
        "context_size": result.context_size,
    }
    if info.show_tokens:
        # Per invocation: the UI sums these per model across turns.
        event["usage_by_model"] = [
            {"model": f"{u.provider_name}/{u.model_id}", **u.usage}
            for u in result.invocation_context.usage_by_model
        ]
        cost = GenAIPricesEstimator().estimate(result)
        event["cost_usd"] = cost.total_usd
    return event


async def run_turn(session_id: str, prompt: str, mode: str, model_spec: str) -> AsyncIterator[dict[str, Any]]:
    """Run one turn and yield wire events. Errors become one ``error`` event, never an exception."""
    try:
        _validate(session_id, prompt, mode, model_spec)
        agent, previous = get_agent(session_id, mode, model_spec)
    except (ValueError, ModelNotAllowed, ModelUnavailable, state.BackendConfigError) as error:
        yield {"type": "error", "message": redact(str(error))}
        return

    if previous:
        yield {
            "type": "model_switched",
            "from": previous,
            "to": model_spec,
            "messages_kept": len(agent.messages),
        }

    started, result = time.perf_counter(), None
    try:
        async for event in agent.stream_async(prompt):
            if "data" in event:
                yield {"type": "text", "text": redact(event["data"])}
            elif "message" in event:
                for wire in _blocks(event["message"]):
                    yield wire
            elif "result" in event:
                result = event["result"]
        yield {"type": "result", "stop_reason": result.stop_reason}
        yield _metrics(agent, result, model_spec, started)
        yield {"type": "memory", **state.describe()}
    except Exception as error:
        logger.exception("turn failed")
        yield {"type": "error", "message": redact(f"{type(error).__name__}: {error}")}
