"""AgentCore Runtime entrypoint: the documented BedrockAgentCoreApp around ``model_swap.api.handle``.

The SDK serves ``POST /invocations`` and ``GET /ping`` on port 8080; an async generator is returned
as Server-Sent Events, which is the streaming form of docs/API.md. The conversation itself lives in
DynamoDB (SESSION_STORE), keyed by the body's ``session_id``, so it does not depend on which runtime
session (microVM) serves a request.

https://strandsagents.com/docs/user-guide/sdk/deploy/deploy_to_bedrock_agentcore/python/
"""

import os
from pathlib import Path

# The pack sits next to this file in the code zip; set before model_swap reads it.
os.environ.setdefault("AGENT_PACK_DIR", str(Path(__file__).resolve().parent / "pack"))

from bedrock_agentcore.runtime import BedrockAgentCoreApp
from model_swap import api, secrets

secrets.install_log_redaction()
app = BedrockAgentCoreApp()


# BOX=on: turns run inside Strands Box (box_runner.py). Without it the agent runs in this process.
BOX = os.environ.get("BOX", "off") == "on"
# Development only: BOX_PROBE=on lets an authenticated caller read facts about the runtime.
PROBE = os.environ.get("BOX_PROBE", "off") == "on"


@app.entrypoint
async def invoke(payload):
    if BOX and isinstance(payload, dict) and payload.get("action", "turn") in ("turn", "agent"):
        from box_runner import run

        async for event in run(payload):
            yield event
        return
    if PROBE and isinstance(payload, dict) and payload.get("action") == "box_probe":
        from box_runner import probe

        yield {"type": "probe", **probe()}
        return
    async for event in api.handle(payload):
        yield event


if __name__ == "__main__":
    app.run()
