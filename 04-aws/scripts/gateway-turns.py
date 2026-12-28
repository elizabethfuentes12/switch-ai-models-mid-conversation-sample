"""Prove a deployment reaches its tools through the gateway: one turn per question, tool names and results printed.

    AGENT_TOKEN=$(04-aws/.venv/bin/python 04-aws/scripts/get-token.py) \\
      01-agent/.venv/bin/python 04-aws/scripts/gateway-turns.py $URL [model]

* toolbox: an MCP tool (AWS docs search) and the Lambda target `check_python_syntax`.
* builder: a gateway tool called from `programmatic_tool_caller`.
Exits 1 if a turn shows no gateway tool or an error.
"""

import asyncio
import json
import os
import sys
import uuid

import httpx

url = sys.argv[1].rstrip("/")
model = sys.argv[2] if len(sys.argv) > 2 else "anthropic/claude-haiku-5-5"
TURNS = [
    (
        "toolbox",
        "Search the AWS documentation for 'Lambda function timeout' with your tool and name the first page title.",
        "awsdocs",
    ),
    ("toolbox", "Check this Python with your syntax tool: def f(:\\n  pass", "codecheck"),
    (
        "builder",
        (
            "Use programmatic_tool_caller to call the awsdocs search tool (the one whose name ends in "
            "aws___search_documentation) with search_phrase 'S3 bucket naming' and limit 1, and print only "
            "the first 200 characters of str(result). Do not index into it."
        ),
        "programmatic_tool_caller",
    ),
]


async def turn(mode: str, prompt: str) -> list[dict]:
    headers = {"Authorization": f"Bearer {os.environ['AGENT_TOKEN']}"}
    session = f"gw-{mode}-{uuid.uuid4().hex[:8]}"
    if "bedrock-agentcore" in url:
        headers["X-Amzn-Bedrock-AgentCore-Runtime-Session-Id"] = session.ljust(33, "0")
    body = {"session_id": session, "prompt": prompt, "mode": mode, "model": model}
    async with httpx.AsyncClient(timeout=300) as client:
        r = await client.post(f"{url}/invocations", json=body, headers=headers)
    r.raise_for_status()
    if r.headers.get("content-type", "").startswith("text/event-stream"):
        return [json.loads(x[5:]) for x in r.text.splitlines() if x.startswith("data:")]
    return r.json()["events"]


async def main() -> int:
    bad = 0
    for mode, prompt, expect in TURNS:
        events = await turn(mode, prompt)
        names = [e["name"] for e in events if e.get("type") == "tool_use"]
        errors = [e["message"] for e in events if e.get("type") == "error"]
        results = " ".join(e["text"] for e in events if e.get("type") == "tool_result")
        text = "".join(e["text"] for e in events if e.get("type") == "text")
        ok = any(expect in n for n in names) and not errors
        bad += not ok
        print(f"{'ok  ' if ok else 'FAIL'} {mode}: tools={names} errors={errors}")
        print(f"     result: {results[:160]!r}\n     answer: {text.strip()[:160]!r}")
    return 1 if bad else 0


sys.exit(asyncio.run(main()))
