"""Prove the conversation survives a new Lambda execution environment.

    AWS_PROFILE=<profile> .venv/bin/python scripts/cold-start-check.py

1. Turn 1 on model A tells the agent a codeword.
2. A harmless environment variable is changed, which makes Lambda start a new execution
   environment (the in-process cache is gone; only DynamoDB remembers the session).
3. Turn 2 on model B asks for the codeword. It must answer it, and the turn's `metrics.messages`
   must count the earlier turn (history read back from DynamoDB).
The variable is removed again at the end.
"""

import json
import os
import subprocess
import sys
import time
import uuid
from pathlib import Path

import boto3
import httpx
from _stack import REGION, outputs

CODEWORD = "KITE-" + uuid.uuid4().hex[:6].upper()
lam = boto3.client("lambda", region_name=REGION)
out = outputs("ModelSwapLambda")
fn, url = out["FunctionName"], out["ApiUrl"]
token = (
    os.environ.get("AGENT_TOKEN")
    or subprocess.run(
        [sys.executable, str(Path(__file__).with_name("get-token.py"))],
        capture_output=True,
        text=True,
        check=True,
    ).stdout.strip()
)
session = f"cold-{uuid.uuid4().hex[:10]}"


def turn(prompt: str, model: str) -> list[dict]:
    body = {"action": "turn", "session_id": session, "prompt": prompt, "mode": "toolbox", "model": model}
    r = httpx.post(f"{url}/invocations", json=body, headers={"Authorization": f"Bearer {token}"}, timeout=90)
    r.raise_for_status()
    # The Lambda answers one JSON document {"events": [...]} (handler.py); a streaming target would send SSE.
    if r.headers.get("content-type", "").startswith("text/event-stream"):
        return [json.loads(line[5:]) for line in r.text.splitlines() if line.startswith("data:")]
    return r.json()["events"]


def text(events: list[dict]) -> str:
    return "".join(e.get("text", "") for e in events if e["type"] == "text")


def set_nonce(value: str | None) -> None:
    env = lam.get_function_configuration(FunctionName=fn)["Environment"]["Variables"]
    env.pop("COLD_START_NONCE", None)
    if value:
        env["COLD_START_NONCE"] = value
    lam.update_function_configuration(FunctionName=fn, Environment={"Variables": env})
    lam.get_waiter("function_updated_v2").wait(FunctionName=fn)


first = turn(f"Remember this codeword: {CODEWORD}. Reply with just OK.", "openai/gpt-6-luna")
print("turn 1 on openai/gpt-6-luna:", text(first).strip()[:80])
set_nonce(uuid.uuid4().hex)
time.sleep(2)
t0 = time.time()
second = turn(
    "What was the codeword I gave you? Reply with just the codeword.", "bedrock/us.amazon.nova-2-lite-v1:0"
)
elapsed = time.time() - t0
set_nonce(None)
metrics = next(e for e in second if e["type"] == "metrics")
answer = text(second)
print(f"turn 2 on a new environment, bedrock model ({elapsed:.1f}s):", answer.strip()[:80])
print("metrics.messages:", metrics["messages"], "model:", metrics["model"])
ok = CODEWORD in answer and metrics["messages"] >= 4
print("OK: history survived a cold start" if ok else "FAIL: history lost")
sys.exit(0 if ok else 1)
