"""Live model-swap check against real providers. Opt-in, costs cents, not collected by pytest.

    python 01-agent/tests/live_swap.py                       # in process, through runner.run_turn
    python 01-agent/tests/live_swap.py --url https://...     # a deployment's POST /invocations
    python 01-agent/tests/live_swap.py --models a,b,c,d --modes toolbox

One conversation per mode. Each turn runs on the next model of the chain (default: OpenAI,
Anthropic, Bedrock, Ollama), so every model answers from what the previous ones said and did.
It passes only if, for every mode:

* every turn after the first reports ``model_switched`` with more messages kept than before;
* every model after the first repeats the codeword it was never told directly;
* the third turn recalls the error line that only the first model's tool result held (toolbox, sdk);
* the first model loads a skill (builder, which has skills and no pack tools);
* no event carries a credential from this shell's environment.

In process, ``OTEL_EXPORTER_OTLP_ENDPOINT`` exports the run's traces (``model_swap.telemetry``).
``--url`` sends ``Authorization: Bearer $AGENT_TOKEN`` when that variable is set and accepts
either an SSE stream or a JSON document ``{"events": [...]}`` (the Lambda adapter).
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import re
import sys
import uuid

DEFAULT_CHAIN = (
    "openai/gpt-6-luna,anthropic/claude-haiku-5-5,bedrock/us.amazon.nova-2-lite-v1:0,ollama/qwen3:4b"
)
CODEWORD = "ORCA-731"
BROKEN = "def average(values):\n    total = sum(values)\n    return total / len(values\n"
PROMPTS = [
    (
        f"My name is Eli and my project codeword is {CODEWORD}. Check this Python for syntax errors "
        f"with your tool:\n```python\n{BROKEN}```"
    ),
    "Fix it so an empty list returns 0.0 instead of failing, and tell me my codeword.",
    "Without calling any tool: on which line was the syntax error, and what is my codeword?",
    "Repeat my name, my codeword and the language of the code.",
]
# Builder has skills instead of pack tools, so its first turn asks for what a skill covers.
BUILDER_FIRST = (
    f"My name is Eli and my project codeword is {CODEWORD}. Review this Python function:\n"
    f"```python\n{BROKEN}```"
)
FIRST_TOOL = "check_python_syntax"


def _secrets() -> list[str]:
    names = ("OPENAI_API_KEY", "ANTHROPIC_API_KEY", "AWS_SECRET_ACCESS_KEY", "AWS_SESSION_TOKEN")
    return [v for n in names if len(v := os.environ.get(n, "")) >= 8]


async def _local(session: str, prompt: str, mode: str, spec: str) -> list[dict]:
    from model_swap import runner

    return [event async for event in runner.run_turn(session, prompt, mode, spec)]


def _http(url: str):
    import httpx

    headers = (
        {"Authorization": f"Bearer {os.environ['AGENT_TOKEN']}"} if os.environ.get("AGENT_TOKEN") else {}
    )

    async def send(session: str, prompt: str, mode: str, spec: str) -> list[dict]:
        body = {"session_id": session, "prompt": prompt, "mode": mode, "model": spec}
        if "bedrock-agentcore" in url:  # same runtime session, same microVM workspace (see 02-web/client.js)
            body_headers = {**headers, "X-Amzn-Bedrock-AgentCore-Runtime-Session-Id": session.ljust(33, "0")}
        else:
            body_headers = headers
        async with httpx.AsyncClient(timeout=300) as client:
            response = await client.post(f"{url.rstrip('/')}/invocations", json=body, headers=body_headers)
        response.raise_for_status()
        if response.headers.get("content-type", "").startswith("text/event-stream"):
            return [json.loads(line[5:]) for line in response.text.splitlines() if line.startswith("data:")]
        return response.json()["events"]

    return send


def _summary(events: list[dict]) -> dict:
    out = {"text": "", "tools": [], "results": "", "switch": None, "metrics": {}, "errors": []}
    for e in events:
        kind = e.get("type")
        if kind == "text":
            out["text"] += e["text"]
        elif kind == "tool_use":
            out["tools"].append(e["name"])
        elif kind == "tool_result":
            out["results"] += e["text"]
        elif kind == "model_switched":
            out["switch"] = e
        elif kind == "metrics":
            out["metrics"] = e
        elif kind == "error":
            out["errors"].append(e["message"])
    return out


async def run_mode(send, mode: str, chain: list[str]) -> list[str]:
    session = f"live-{mode}-{uuid.uuid4().hex[:8]}"
    failures, kept, tool_numbers = [], 0, set()
    secrets = _secrets()
    print(f"\n== mode {mode} (session {session})")
    prompts = [BUILDER_FIRST, *PROMPTS[1:]] if mode == "builder" else PROMPTS
    skill_loaded = False
    for turn, (prompt, spec) in enumerate(zip(prompts, chain, strict=True)):
        events = await send(session, prompt, mode, spec)
        r = _summary(events)
        m = r["metrics"]
        print(
            f"[{turn + 1}] {spec}: tools={r['tools']} kept={r['switch'] and r['switch']['messages_kept']} "
            f"msgs={m.get('messages')} latency={m.get('latency_ms')}ms cost="
            f"{'n/a' if m.get('cost_usd') is None else f'${m["cost_usd"]:.6f}'}"
        )
        print(f"    -> {r['text'].strip()[:220]!r}")
        tag = f"{mode} turn {turn + 1} ({spec})"
        failures += [f"{tag}: error {e}" for e in r["errors"]]
        if any(s in json.dumps(events) for s in secrets):
            failures.append(f"{tag}: a credential appeared in the events")
        if turn == 0:
            skill_loaded = "skills" in r["tools"]
            # endswith: through a gateway the name is prefixed (gateway_codecheck___check_python_syntax)
            if any(t.endswith(FIRST_TOOL) for t in r["tools"]):
                tool_numbers = set(re.findall(r"\d+(?:\.\d+)?", r["results"]))
            continue
        if not r["switch"] or r["switch"]["messages_kept"] <= kept:
            failures.append(f"{tag}: no model_switched event with more messages kept")
        else:
            kept = r["switch"]["messages_kept"]
        # Any dash: models also write U+2010-U+2015 and U+2212 (gpt-oss-120b wrote "ORCA\u2011731").
        if not re.search(r"ORCA[\s\-_\u2010-\u2015\u2212]*731", r["text"], re.IGNORECASE):
            failures.append(f"{tag}: codeword lost")
        if turn == 2 and tool_numbers and not tool_numbers & set(re.findall(r"\d+(?:\.\d+)?", r["text"])):
            failures.append(f"{tag}: did not recall the earlier tool result")
    if mode == "builder" and not skill_loaded:
        failures.append("builder: the first model did not load a skill")
    if mode != "builder" and not tool_numbers:
        failures.append(f"{mode}: the first model did not call {FIRST_TOOL}")
    return failures


async def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--url", help="deployment base URL; default runs in process")
    parser.add_argument("--models", default=os.environ.get("LIVE_MODELS", DEFAULT_CHAIN))
    parser.add_argument("--modes", default="toolbox,builder,sdk")
    args = parser.parse_args()
    chain = args.models.split(",")
    if len(chain) != len(PROMPTS):
        parser.error(f"--models needs {len(PROMPTS)} specs, one per turn")
    if args.url:
        send = _http(args.url)
    else:
        from dotenv import load_dotenv
        from model_swap.telemetry import setup_tracing

        load_dotenv()
        setup_tracing()
        os.environ.setdefault("BEDROCK_ENABLED", "true")
        os.environ.setdefault(
            "MEMORY_STORE", "none"
        )  # this script proves the conversation, not long-term memory
        send = _local
    failures = []
    for mode in args.modes.split(","):
        failures += await run_mode(send, mode, chain)
    print("\nFAIL:\n  " + "\n  ".join(failures) if failures else "\nOK: context survived every model switch")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
