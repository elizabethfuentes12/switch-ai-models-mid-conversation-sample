"""The request contract shared by every deployment (docs/API.md).

AgentCore Runtime exposes only ``POST /invocations`` and ``GET /ping``, so the other targets use
the same two routes: the body's ``action`` picks the operation. Every adapter (FastAPI, the Lambda
handler, the AgentCore entrypoint) passes the parsed JSON body to ``handle`` and only serializes
the events it yields: SSE where the target streams, one JSON document where it does not.
"""

from __future__ import annotations

import logging
from collections.abc import AsyncIterator
from typing import Any

from . import registry
from .runner import describe_agent, run_turn
from .secrets import redact

logger = logging.getLogger(__name__)

ACTIONS = ("turn", "models", "agent")


def _field(body: dict[str, Any], name: str, default: str | None = None) -> str:
    value = body.get(name, default)
    if not isinstance(value, str):
        raise TypeError(f"{name} must be a string")
    return value


async def handle(body: Any, user_id: str = "local") -> AsyncIterator[dict[str, Any]]:
    """Yield the wire events for one request. Any failure is one ``error`` event, never an exception.

    Bad input gets its own message; a server-side failure (a missing pack, a storage setting, a provider
    error) gets a generic one and is logged, so configuration and AWS details stay out of the browser.

    ``user_id`` comes from the adapter's authentication (Cognito ``sub``, the MicroVM's owner, ``local`` on a
    laptop). The body cannot set it: conversations and memory are scoped to it.
    """
    try:
        if not isinstance(body, dict):
            raise TypeError("body must be a JSON object")
        action = _field(body, "action", "turn")
        if action == "models":
            yield {"type": "models", "default": registry.default_spec(), "models": registry.public_listing()}
        elif action == "agent":
            yield {"type": "agent", **describe_agent(_field(body, "mode", "toolbox"))}
        elif action == "turn":
            args = (_field(body, "session_id"), _field(body, "prompt"), _field(body, "mode", "toolbox"))
            async for event in run_turn(*args, _field(body, "model", registry.default_spec()), user_id):
                yield event
        else:
            raise ValueError(f"action must be one of {ACTIONS}")
    except (TypeError, ValueError, registry.ModelUnavailable) as error:
        yield {"type": "error", "message": redact(str(error))}
    except Exception:
        logger.exception("request failed")
        yield {
            "type": "error",
            "message": "the server could not handle this request; the details are in its log",
        }
