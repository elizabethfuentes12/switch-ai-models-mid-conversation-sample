"""Opt-in smoke test against the real OpenAI API (costs a few cents). Not collected by pytest.

    OPENAI_API_KEY=... python 01-agent/tests/smoke_openai.py [anthropic]

Switches model mid-conversation, prints tools used, messages kept, context size, tokens per
model and cost, and fails if the model after the switch has lost the conversation. With ``anthropic`` and
``ANTHROPIC_API_KEY`` set it also switches across providers.
"""

import asyncio
import os
import sys
import uuid

from model_swap import runner
from model_swap.secrets import load_env

load_env()
os.environ.setdefault("MEMORY_STORE", "none")

A, B = "openai/gpt-4.1-mini", "openai/gpt-5.1"
CROSS = "anthropic/claude-haiku-4-5-20251001"


async def turn(session: str, prompt: str, spec: str) -> dict:
    out = {"text": "", "tools": [], "switch": None, "metrics": None, "error": None}
    async for event in runner.run_turn(session, prompt, "toolbox", spec):
        kind = event["type"]
        if kind == "text":
            out["text"] += event["text"]
        elif kind == "tool_use":
            out["tools"].append(event["name"])
        elif kind == "model_switched":
            out["switch"] = event
        elif kind == "metrics":
            out["metrics"] = event
        elif kind == "error":
            out["error"] = event["message"]
    return out


async def main() -> int:
    if not os.environ.get("OPENAI_API_KEY"):
        print("OPENAI_API_KEY not set: nothing to smoke-test")
        return 2
    session = f"smoke-{uuid.uuid4().hex[:8]}"
    steps = [
        ("My name is Eli and I am planning Lisbon in June. What is the weather like?", A),
        ("What is my name and which city am I planning?", B),
    ]
    if "anthropic" in sys.argv:
        steps.append(("Say my name and the city once more.", CROSS))
    failures = []
    for prompt, spec in steps:
        r = await turn(session, prompt, spec)
        m = r["metrics"] or {}
        print(
            f"{spec}: tools={r['tools']} switch={bool(r['switch'])} msgs={m.get('messages')} "
            f"context={m.get('context_size')} usage={m.get('usage_by_model')} cost=${m.get('cost_usd')}"
        )
        print(f"  -> {r['text'][:160]!r}")
        if r["error"]:
            failures.append(f"{spec}: {r['error']}")
    final = await turn(session, "Repeat my name and city.", B)
    if not ("Eli" in final["text"] and "Lisbon" in final["text"]):
        failures.append("the model after the switch lost the conversation")
    print("FAIL: " + "; ".join(failures) if failures else "OK: context survived the model switches")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
