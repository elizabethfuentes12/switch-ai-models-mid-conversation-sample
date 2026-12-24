"""AWS Lambda adapter behind Amazon API Gateway (REST API, Lambda proxy integration).

It only parses the request and serializes what ``model_swap.api.handle`` yields, as docs/API.md
says. The Strands Lambda guide does not stream, and Lambda managed Python runtimes cannot stream
a response, so a request returns one JSON document ``{"events": [...]}``.

https://strandsagents.com/docs/user-guide/sdk/deploy/deploy_to_aws_lambda/
"""

from __future__ import annotations

import asyncio
import base64
import json
import logging
import os
from typing import Any

from model_swap import api, secrets

secrets.install_log_redaction()
logger = logging.getLogger(__name__)
logger.setLevel(logging.INFO)

MAX_BODY_BYTES = 16 * 1024  # same limit as the FastAPI adapter
_ALLOWED_ORIGIN = os.environ.get("ALLOWED_ORIGIN", "")

# One event loop for the life of the execution environment: the cached agent keeps HTTP clients
# that are tied to the loop that created them, so a new loop per invocation would break them.
_LOOP = asyncio.new_event_loop()
asyncio.set_event_loop(_LOOP)


def _response(status: int, body: dict[str, Any]) -> dict[str, Any]:
    headers = {"Content-Type": "application/json", "Cache-Control": "no-store"}
    if _ALLOWED_ORIGIN:
        headers["Access-Control-Allow-Origin"] = _ALLOWED_ORIGIN
    return {"statusCode": status, "headers": headers, "body": json.dumps(body)}


async def _collect(body: Any) -> list[dict[str, Any]]:
    return [event async for event in api.handle(body)]


def handler(event: dict[str, Any], context: Any) -> dict[str, Any]:
    method = event.get("httpMethod")
    path = event.get("path", "")
    if method == "GET" and path == "/ping":
        return _response(200, {"status": "healthy"})
    if method != "POST" or path != "/invocations":
        return _response(404, {"error": "not found"})

    raw = event.get("body") or ""
    if event.get("isBase64Encoded"):
        raw = base64.b64decode(raw).decode("utf-8", "replace")
    if len(raw.encode()) > MAX_BODY_BYTES:
        return _response(413, {"error": "request body too large"})
    try:
        body = json.loads(raw)
    except ValueError:
        return _response(422, {"error": "body must be JSON"})

    events = _LOOP.run_until_complete(_collect(body))
    return _response(200, {"events": events})
