"""Run turns of the sample's agent through its request contract (model_swap.api) for the experiments.

Each turn returns the answer text and the names of the tools the model called, the trajectory format the
Strands Evals ``ToolCalled`` evaluator accepts (a list of tool names).
"""

from __future__ import annotations

import asyncio
import os
import uuid

from dotenv import load_dotenv

load_dotenv()
os.environ.setdefault(
    "MEMORY_STORE", "none"
)  # no long-term memory: a case must pass on the conversation alone

from model_swap import api


async def _turn(session_id: str, mode: str, model: str, prompt: str) -> tuple[str, list[str]]:
    body = {"action": "turn", "session_id": session_id, "mode": mode, "model": model, "prompt": prompt}
    text, tools = [], []
    async for event in api.handle(body):
        if event["type"] == "text":
            text.append(event["text"])
        elif event["type"] == "tool_use":
            tools.append(event["name"])
        elif event["type"] == "error":
            raise RuntimeError(event["message"])
    return "".join(text), tools


def conversation(mode: str, turns: list[tuple[str, str]]) -> tuple[str, list[str]]:
    """Run ``turns`` (model, prompt) in one new session. Returns the last answer and every tool called."""
    session_id = f"eval-{uuid.uuid4().hex[:12]}"
    answer, tools = "", []
    for model, prompt in turns:
        answer, called = asyncio.run(_turn(session_id, mode, model, prompt))
        tools += called
    return answer, tools
