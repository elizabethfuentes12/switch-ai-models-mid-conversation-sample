"""One conversation turn as a stream of wire events.

``run_turn`` is the function the adapters (FastAPI in the open-source track, the Lambda handler
behind API Gateway and the AgentCore entrypoint in the AWS track) call for a turn; ``describe_agent``
feeds the UI's tools and skills panel. ``run_turn`` does four things the SDK does not do for us:

1. validates input at the trust boundary (session id, prompt length, mode, model allowlist, user id);
2. keeps one agent per (user, session) in process, rebuilt from the session store on a cache miss;
3. names the model for the turn in ``invocation_state`` (the agent's ``ModelRouter`` serves it, the messages
   stay on the agent) and reports a change from the model that answered last;
4. turns SDK stream events into small JSON-safe dicts and adds the numbers the UI shows.

Every turn has execution limits, as the production guide asks of every agent
(https://strandsagents.com/docs/user-guide/sdk/deploy/operating-agents-in-production/, "Execution Limits"):
a turn limit (``limits``) and, where the host has a deadline, a wall-clock one (``cancel_signal``).

Wire events (``type``): ``model_switched``, ``text``, ``tool_use``, ``tool_result``, ``result``,
``metrics``, ``error``.
"""

from __future__ import annotations

import logging
import os
import re
import threading
import time
from collections import OrderedDict
from collections.abc import AsyncIterator
from dataclasses import dataclass
from functools import cache
from typing import Any

from strands import Agent
from strands.hooks import AfterModelCallEvent
from strands.types.exceptions import ConcurrencyException
from strands.vended_plugins.cost_estimator import GenAIPricesEstimator
from strands.vended_plugins.skills import Skill

from . import state
from .agent import MODES, build_agent, pack_dir
from .registry import INVOCATION_KEY, ModelNotAllowed, ModelUnavailable, get_info, is_available
from .secrets import redact, redact_value

logger = logging.getLogger(__name__)

_SESSION_ID = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
_TOOL_RESULT_CHARS = 2000
_LAST_MODEL_KEY = "last_model_spec"
# One estimator for the process, as in the cost estimator guide (it holds no per-request state):
# https://strandsagents.com/docs/user-guide/sdk/plugins/genai-prices-estimator/ "Estimate a Request"
_ESTIMATOR = GenAIPricesEstimator()


def _max_prompt_chars() -> int:
    return int(os.environ.get("MAX_PROMPT_CHARS", "4000"))


def _max_cached_sessions() -> int:
    return int(os.environ.get("MAX_CACHED_SESSIONS", "32"))


def _limits() -> dict[str, int]:
    """Turn limit for one invocation (``limits``, agent loop guide "Invocation Limits")."""
    return {"turns": int(os.environ.get("AGENT_MAX_TURNS", "25"))}


def _deadline_seconds() -> float | None:
    """``TURN_DEADLINE_SECONDS``: cancel the turn after this long (the host's own timeout minus a margin)."""
    value = os.environ.get("TURN_DEADLINE_SECONDS")
    return float(value) if value else None


class ModeMismatch(ValueError):
    """The session id already runs in another mode; a mode change needs a new session id."""


@dataclass
class _Entry:
    mode: str
    agent: Agent
    busy: int = 0  # turns running on this agent; a busy agent is never evicted


# Bounded: a miss is cheap because the conversation is rebuilt from the session store. Keyed by (user, session).
_CACHE: OrderedDict[tuple[str, str], _Entry] = OrderedDict()


def reset_cache() -> None:
    """Forget cached agents and descriptions (tests, or after changing the pack)."""
    _CACHE.clear()
    describe_agent.cache_clear()


def _record_model(event: AfterModelCallEvent) -> None:
    """Keep, in agent state, the model that just answered (only a model call that succeeded).

    A hook on the documented ``AfterModelCallEvent`` (https://strandsagents.com/docs/user-guide/sdk/agents/hooks/),
    so a failed turn never records the model that failed; the session manager saves agent state with the
    messages, so a new process (a Lambda cold start, another AgentCore session) still knows it.
    """
    if event.exception is None and event.stop_response is not None:
        event.agent.state.set(_LAST_MODEL_KEY, event.invocation_state.get(INVOCATION_KEY))


async def _evict() -> None:
    """Drop the least recently used idle agents beyond the bound, writing their pending memory first."""
    idle = [key for key, entry in _CACHE.items() if entry.busy == 0]
    while len(_CACHE) > _max_cached_sessions() and idle:
        entry = _CACHE.pop(idle.pop(0))
        # shutdown_async writes pending memory extraction (harness memory doc, "Flush before a short run exits")
        await entry.agent.shutdown_async()


async def get_agent(session_id: str, mode: str, user_id: str = "local") -> _Entry:
    """Return the session's entry: the cached agent, or a new one whose history comes from the session store."""
    key = (user_id, session_id)
    entry = _CACHE.get(key)
    if entry is None:
        agent = build_agent(mode, session_id, user_id)
        agent.add_hook(_record_model, AfterModelCallEvent)
        _CACHE[key] = entry = _Entry(mode, agent)
    _CACHE.move_to_end(key)
    if entry.mode != mode:
        raise ModeMismatch(f"session runs in mode {entry.mode!r}; use a new session id for {mode!r}")
    await _evict()
    return entry


def _validate(session_id: str, prompt: str, mode: str, model_spec: str) -> None:
    if not _SESSION_ID.match(session_id):
        raise ValueError("session_id must be 1-64 characters of letters, digits, '-' or '_'")
    if not prompt.strip():
        raise ValueError("prompt is empty")
    if len(prompt) > _max_prompt_chars():
        raise ValueError(f"prompt is longer than {_max_prompt_chars()} characters")
    if mode not in MODES:
        raise ValueError(f"mode must be one of {MODES}")
    if not is_available(get_info(model_spec)):  # raises ModelNotAllowed
        raise ModelUnavailable(f"{model_spec!r} has no credential or host here")


def _blocks(message: dict[str, Any]) -> list[dict[str, Any]]:
    """Wire events for the tool blocks of one SDK message. Inputs and results are redacted, then cut."""
    events: list[dict[str, Any]] = []
    for block in message.get("content", []):
        if "toolUse" in block:
            use = block["toolUse"]
            events.append(
                {
                    "type": "tool_use",
                    "id": use["toolUseId"],
                    "name": use["name"],
                    "input": redact_value(use.get("input", {})),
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
                    "text": redact(text)[:_TOOL_RESULT_CHARS],
                }
            )
    return events


class _TextRedactor:
    """Redact streamed text without letting a key split across two chunks through.

    Keys contain no whitespace, so the text after the last whitespace (and a ``Bearer`` word just before
    it) waits for the next chunk; everything before it is redacted and sent.
    """

    def __init__(self) -> None:
        self._pending = ""

    def feed(self, chunk: str) -> str:
        text = self._pending + chunk
        cut = max(text.rfind(" "), text.rfind("\n"), text.rfind("\t"))
        if cut >= 0 and text[:cut].rstrip().endswith("Bearer"):
            cut = text[:cut].rstrip().rfind("Bearer") - 1
        if cut < 0:
            self._pending = text
            return ""
        self._pending = text[cut + 1 :]
        return redact(text[: cut + 1])

    def flush(self) -> str:
        text, self._pending = self._pending, ""
        return redact(text)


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
        event["cost_usd"] = _ESTIMATOR.estimate(result).total_usd
    return event


async def run_turn(
    session_id: str, prompt: str, mode: str, model_spec: str, user_id: str = "local"
) -> AsyncIterator[dict[str, Any]]:
    """Run one turn for ``user_id`` (set by the adapter from its authentication, never from the body).

    Errors become one ``error`` event, never an exception. Input errors carry their own message (written
    here); an error during the turn carries only its type, and the details go to the server log, so provider
    and AWS error text (ARNs, request ids, URLs) never reaches the browser.
    """
    try:
        _validate(session_id, prompt, mode, model_spec)
        state.check_user(user_id)
        entry = await get_agent(session_id, mode, user_id)
    except (ValueError, ModelNotAllowed, ModelUnavailable, state.BackendConfigError) as error:
        yield {"type": "error", "message": redact(str(error))}
        return
    agent = entry.agent

    previous = agent.state.get(_LAST_MODEL_KEY)
    if previous and previous != model_spec:
        yield {
            "type": "model_switched",
            "from": previous,
            "to": model_spec,
            "messages_kept": len(agent.messages),
        }

    cancel = threading.Event()
    deadline = _deadline_seconds()
    timer = threading.Timer(deadline, cancel.set) if deadline else None
    started, result, text = time.perf_counter(), None, _TextRedactor()
    entry.busy += 1
    try:
        if timer:
            timer.start()
        async for event in agent.stream_async(
            prompt, invocation_state={INVOCATION_KEY: model_spec}, limits=_limits(), cancel_signal=cancel
        ):
            if "data" in event:
                if out := text.feed(event["data"]):
                    yield {"type": "text", "text": out}
            elif "message" in event:
                if out := text.flush():
                    yield {"type": "text", "text": out}
                for wire in _blocks(event["message"]):
                    yield wire
            elif "result" in event:
                result = event["result"]
        if out := text.flush():
            yield {"type": "text", "text": out}
        yield {"type": "result", "stop_reason": result.stop_reason}
        yield _metrics(agent, result, model_spec, started)
    except ConcurrencyException:
        yield {"type": "error", "message": "this session is already running a turn; wait for it to finish"}
    except ModelUnavailable as error:  # raised by the routing strategy, with a message written here
        yield {"type": "error", "message": redact(str(error))}
    except Exception as error:
        logger.exception("turn failed: session=%s model=%s", session_id, model_spec)
        yield {
            "type": "error",
            "message": f"{model_spec} failed ({type(error).__name__}); the details are in the server log",
        }
    finally:
        entry.busy -= 1
        if timer:
            timer.cancel()


@cache
def describe_agent(mode: str) -> dict[str, Any]:
    """What the model is given in ``mode``: the live agent's tools and the pack's skills.

    Tools come from a real agent built for the mode (no session), so harness built-ins show up as
    they do in a turn. Skills are read with the SDK's own loader from the folder builder mode uses.
    Cached: the pack is read once per process (no hot reload). The agent is only inspected, never invoked.
    """
    if mode not in MODES:
        raise ValueError(f"mode must be one of {MODES}")
    agent = build_agent(mode, None)
    specs = agent.tool_registry.get_all_tool_specs()
    skills = Skill.from_directory(pack_dir() / "skills") if mode == "builder" else []
    return {
        "mode": mode,
        "tools": [{"name": s["name"], "description": s.get("description", "")} for s in specs],
        "skills": [{"name": s.name, "description": s.description} for s in skills],
    }
