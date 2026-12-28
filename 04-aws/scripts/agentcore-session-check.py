"""Prove the conversation survives a different AgentCore runtime session (a different microVM).

    AWS_PROFILE=<profile> .venv/bin/python scripts/agentcore-session-check.py

AgentCore runs each runtime session (header X-Amzn-Bedrock-AgentCore-Runtime-Session-Id) in its own
microVM. Turn 1 runs in runtime session A and gives a codeword. Turn 2 uses the same conversation
(`session_id` in the body) on another model but in runtime session B, so it lands on a fresh microVM
whose only memory is DynamoDB. It must answer the codeword.
"""

import json
import os
import subprocess
import sys
import urllib.parse
import uuid
from pathlib import Path

import httpx
from _stack import REGION, outputs

arn = outputs("ModelSwapAgentCore")["RuntimeArn"]
url = f"https://bedrock-agentcore.{REGION}.amazonaws.com/runtimes/{urllib.parse.quote(arn, safe='')}/invocations"
token = (
    os.environ.get("AGENT_TOKEN")
    or subprocess.run(
        [sys.executable, str(Path(__file__).with_name("get-token.py"))],
        capture_output=True,
        text=True,
        check=True,
    ).stdout.strip()
)
codeword = "KITE-" + uuid.uuid4().hex[:6].upper()
conversation = f"acs-{uuid.uuid4().hex[:10]}"


def turn(runtime_session: str, prompt: str, model: str) -> list[dict]:
    headers = {
        "Authorization": f"Bearer {token}",
        "X-Amzn-Bedrock-AgentCore-Runtime-Session-Id": runtime_session,
    }
    body = {"action": "turn", "session_id": conversation, "prompt": prompt, "mode": "toolbox", "model": model}
    r = httpx.post(url, json=body, headers=headers, timeout=120)
    r.raise_for_status()
    return [json.loads(line[5:]) for line in r.text.splitlines() if line.startswith("data:")]


def text(events: list[dict]) -> str:
    return "".join(e.get("text", "") for e in events if e["type"] == "text")


a, b = "runtime-session-" + uuid.uuid4().hex, "runtime-session-" + uuid.uuid4().hex
first = turn(a, f"Remember this codeword: {codeword}. Reply with just OK.", "openai/gpt-6-luna")
print("turn 1, runtime session A, openai/gpt-6-luna:", text(first).strip()[:60])
second = turn(
    b, "What was the codeword I gave you? Reply with just the codeword.", "bedrock/us.amazon.nova-2-lite-v1:0"
)
switched = [e for e in second if e["type"] == "model_switched"]
print("turn 2, runtime session B (new microVM), bedrock model:", text(second).strip()[:60])
print("model_switched:", json.dumps(switched))
ok = codeword in text(second) and switched and switched[0]["messages_kept"] > 0
print("OK: history survived a new runtime session" if ok else "FAIL")
sys.exit(0 if ok else 1)
