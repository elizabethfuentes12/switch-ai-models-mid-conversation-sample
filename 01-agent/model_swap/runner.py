"""One conversation turn as a stream of wire events.

``run_turn`` is the function the adapters (FastAPI in the open-source track, the Lambda handler
behind API Gateway and the AgentCore entrypoint in the AWS track) call for a turn; ``describe_agent``
feeds the UI's tools and skills panel. ``run_turn`` does four things the SDK does not do for us:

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
from functools import cache
from typing import Any

from strands import Agent
from strands.vended_plugins.cost_estimator import GenAIPricesEstimator
from strands.vended_plugins.skills import Skill

from . import state
from .agent import MODES, build_agent, pack_dir
from .registry import ModelNotAllowed, ModelUnavailable, build_model, default_spec, get_info
from .secrets import redact

logger = logging.getLogger(__name__)

_SESSION_ID = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
_TOOL_RESULT_CHARS = 2000
_LAST_MODEL_KEY = "last_model_spec"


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
    """Forget cached agents and descriptions (tests, or after changing the pack)."""
    _CACHE.clear()
    describe_agent.cache_clear()


def get_agent(session_id: str, mode: str, model_spec: str) -> tuple[Agent, str | None]:
    """Return the session's agent on ``model_spec`` and the previous spec if the model changed.

    The model switch is the whole feature: ``agent.model`` is read on every model call, so
    assigning it keeps ``agent.messages``, tools, skills and memory untouched.
    """
    entry = _CACHE.get(session_id)
    if entry is None:
        agent = build_agent(mode, model_spec, session_id)
        # The last model is saved with the session (agent.state), so a new process (cold start, another
        # runtime session) still knows which model answered the previous turn.
        last = agent.state.get(_LAST_MODEL_KEY)
        agent.state.set(_LAST_MODEL_KEY, model_spec)
        entry = _Entry(mode, model_spec, agent)
        _CACHE[session_id] = entry
        while len(_CACHE) > _max_cached_sessions():
            _CACHE.popitem(last=False)
        return agent, (last if last and last != model_spec else None)
    _CACHE.move_to_end(session_id)
    if entry.mode != mode:
        raise ModeMismatch(f"session runs in mode {entry.mode!r}; use a new session id for {mode!r}")
    previous = None
    if entry.spec != model_spec:
        entry.agent.model = build_model(model_spec)  # build first: a failure leaves the old model
        previous, entry.spec = entry.spec, model_spec
        entry.agent.state.set(_LAST_MODEL_KEY, model_spec)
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


@cache
def describe_agent(mode: str) -> dict[str, Any]:
    """What the model is given in ``mode``: the live agent's tools and the pack's skills.

    Tools come from a real agent built for the mode (no session), so harness built-ins show up as
    they do in a turn. Skills are read with the SDK's own loader from the folder builder mode uses.
    Cached: the pack is read once per process (no hot reload).
    """
    if mode not in MODES:
        raise ValueError(f"mode must be one of {MODES}")
    agent = build_agent(mode, default_spec(), None)
    specs = agent.tool_registry.get_all_tool_specs()
    skills = Skill.from_directory(pack_dir() / "skills") if mode == "builder" else []
    return {
        "mode": mode,
        "tools": [{"name": s["name"], "description": s.get("description", "")} for s in specs],
        "skills": [{"name": s.name, "description": s.description} for s in skills],
    }
