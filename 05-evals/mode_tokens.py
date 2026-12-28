"""Opt-in: measure the tokens each mode uses for the same questions. Not collected by pytest. Costs cents.

    AWS_PROFILE=<your-profile> AWS_REGION=us-east-1 OLLAMA_HOST=http://127.0.0.1:9 \\
        01-agent/.venv/bin/python 05-evals/mode_tokens.py [--models a,b] [--runs 3]

Every run is a new session with one turn, so no history is counted. The table shows the median per mode and model of
input tokens (including cached reads and writes), output tokens, tool calls and the static part each mode sends on
every request: the system prompt size and the number of tool definitions.
"""

import argparse
import asyncio
import os
import statistics
import uuid

from dotenv import load_dotenv

load_dotenv()
os.environ.setdefault("MEMORY_STORE", "none")

from model_swap import api
from model_swap.agent import MODES, build_agent

QUESTIONS = {
    "no tool needed": "In one sentence: what does Python's enumerate() return?",
    "tool helps": "Is this Python valid? Answer yes or no and why, in two sentences.\n\ndef avg(xs):\n    return sum(xs) / len(xs",
}


async def one(mode: str, model: str, prompt: str) -> dict:
    body = {
        "action": "turn",
        "session_id": f"tokens-{uuid.uuid4().hex[:12]}",
        "mode": mode,
        "model": model,
        "prompt": prompt,
    }
    tools, usage = 0, {}
    async for ev in api.handle(body):
        if ev.get("type") == "tool_use":
            tools += 1
        if ev.get("type") == "metrics":
            for u in ev.get("usage_by_model", []):
                for k, v in u.items():
                    if isinstance(v, int):
                        usage[k] = usage.get(k, 0) + v
        if ev.get("type") == "error":
            raise RuntimeError(ev.get("message"))
    inp = (
        usage.get("inputTokens", 0)
        + usage.get("cacheReadInputTokens", 0)
        + usage.get("cacheWriteInputTokens", 0)
    )
    return {"in": inp, "out": usage.get("outputTokens", 0), "tools": tools}


async def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--models", default="openai/gpt-6-luna,anthropic/claude-haiku-5-5")
    parser.add_argument("--runs", type=int, default=3)
    args = parser.parse_args()
    print("| Mode | System prompt (chars) | Tool definitions |\n|---|---|---|")
    for mode in MODES:
        agent = build_agent(mode, None)
        print(
            f"| {mode} | {len(agent.system_prompt or ''):,} | {len(agent.tool_registry.get_all_tools_config())} |"
        )
    print(
        "\n| Question | Model | Mode | Input tokens | Output tokens | Tool calls |\n|---|---|---|---|---|---|"
    )
    for qname, prompt in QUESTIONS.items():
        for model in args.models.split(","):
            for mode in MODES:
                rows = [await one(mode, model, prompt) for _ in range(args.runs)]
                med = {k: statistics.median(r[k] for r in rows) for k in ("in", "out", "tools")}
                print(
                    f"| {qname} | `{model}` | {mode} | {med['in']:,.0f} | {med['out']:,.0f} | {med['tools']:.0f} |",
                    flush=True,
                )


if __name__ == "__main__":
    asyncio.run(main())
