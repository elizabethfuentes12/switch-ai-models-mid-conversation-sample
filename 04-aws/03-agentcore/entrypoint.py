"""AgentCore Runtime entrypoint: the documented BedrockAgentCoreApp around ``model_swap.api.handle``.

The SDK serves ``POST /invocations`` and ``GET /ping`` on port 8080; an async generator is returned
as Server-Sent Events, which is the streaming form of docs/API.md. The conversation itself lives in
DynamoDB (SESSION_STORE), keyed by the body's ``session_id``, so it does not depend on which runtime
session (microVM) serves a request.

The user is the ``sub`` of the Cognito access token. The runtime already validated the JWT (authorizer), so
the token is only decoded here, as the docs show, from the ``Authorization`` header the runtime forwards
because the stack lists it in its request header allowlist:
https://docs.aws.amazon.com/bedrock-agentcore/latest/devguide/runtime-oauth.html (Step 7) and
https://docs.aws.amazon.com/bedrock-agentcore/latest/devguide/runtime-header-allowlist.html

https://strandsagents.com/docs/user-guide/sdk/deploy/deploy_to_bedrock_agentcore/python/
"""

import os
from pathlib import Path

# The pack sits next to this file in the code zip; set before model_swap reads it.
os.environ.setdefault("AGENT_PACK_DIR", str(Path(__file__).resolve().parent / "pack"))

import jwt
from bedrock_agentcore.runtime import BedrockAgentCoreApp
from model_swap import api, secrets

secrets.install_log_redaction()
app = BedrockAgentCoreApp()


# BOX=on: turns run inside Strands Box (box_runner.py). Without it the agent runs in this process.
BOX = os.environ.get("BOX", "off") == "on"


def user_id_from(context) -> str | None:
    """The ``sub`` claim of the caller's JWT, or None. The signature was checked by the runtime's authorizer."""
    header = (getattr(context, "request_headers", None) or {}).get("Authorization")
    if not header:
        return None
    try:
        claims = jwt.decode(header.removeprefix("Bearer "), options={"verify_signature": False})
    except jwt.InvalidTokenError:
        return None
    sub = claims.get("sub")
    return sub if isinstance(sub, str) else None


@app.entrypoint
async def invoke(payload, context):
    user_id = user_id_from(context)
    if not user_id:  # the authorizer lets only signed-in callers through; never fall back to a shared user
        yield {"type": "error", "message": "unauthenticated"}
        return
    if BOX and isinstance(payload, dict) and payload.get("action", "turn") in ("turn", "agent"):
        from box_runner import run

        async for event in run(payload, user_id):
            yield event
        return
    async for event in api.handle(payload, user_id):
        yield event


if __name__ == "__main__":
    app.run()
