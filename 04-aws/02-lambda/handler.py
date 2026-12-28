"""AWS Lambda adapter behind Amazon API Gateway (REST API, Lambda proxy integration).

The shape of the Strands guide, a plain ``def handler(event, context)``
(https://strandsagents.com/docs/user-guide/sdk/deploy/deploy_to_aws_lambda/): it only parses the request and
serializes what ``model_swap.api.handle`` yields (docs/API.md). Managed Python runtimes cannot stream and the
guide does not stream either, so the answer is one JSON document ``{"events": [...]}``.

The user is the Cognito ``sub`` that API Gateway's Cognito authorizer puts in
``event["requestContext"]["authorizer"]["claims"]`` (Lambda proxy input format,
https://docs.aws.amazon.com/apigateway/latest/developerguide/set-up-lambda-proxy-integrations.html). The body
cannot set it.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
from typing import Any

import boto3
from model_swap import api, secrets

secrets.install_log_redaction()
# The root logger's level, as the Lambda Python logging guide sets it
# (https://docs.aws.amazon.com/lambda/latest/dg/python-logging.html).
logging.getLogger().setLevel(logging.INFO)


def _load_gateway_credentials() -> None:
    """Put the gateway's client id and secret in the environment, where the ``${VAR}`` of mcp.gateway.json reads them.

    They come from Secrets Manager once per execution environment and never from the function's configuration;
    ``get_secret`` registers the secret for log redaction.
    """
    arn = os.environ.get("GATEWAY_SECRET")
    if not arn:
        return
    blob = json.loads(boto3.client("secretsmanager").get_secret_value(SecretId=arn)["SecretString"])
    os.environ["GATEWAY_CLIENT_ID"] = blob["client_id"]
    os.environ["GATEWAY_CLIENT_SECRET"] = blob["client_secret"]
    secrets.get_secret("GATEWAY_CLIENT_SECRET")


_load_gateway_credentials()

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


def _user_id(event: dict[str, Any]) -> str | None:
    """The authenticated user: the ``sub`` claim of the validated Cognito token."""
    claims = ((event.get("requestContext") or {}).get("authorizer") or {}).get("claims") or {}
    return claims.get("sub")


async def _collect(body: Any, user_id: str) -> list[dict[str, Any]]:
    return [event async for event in api.handle(body, user_id)]


def handler(event: dict[str, Any], context: Any) -> dict[str, Any]:
    if event.get("httpMethod") == "GET":  # API Gateway routes only GET /ping and POST /invocations
        return _response(200, {"status": "healthy"})

    user_id = _user_id(event)
    if (
        not user_id
    ):  # the authorizer rejects unauthenticated calls before this; never fall back to a shared user
        return _response(401, {"error": "unauthenticated"})

    raw = event.get("body") or ""  # no binary media types are configured, so the body is never base64
    if len(raw.encode()) > MAX_BODY_BYTES:
        return _response(413, {"error": "request body too large"})
    try:
        body = json.loads(raw)
    except ValueError:
        return _response(422, {"error": "body must be JSON"})

    events = _LOOP.run_until_complete(_collect(body, user_id))
    return _response(200, {"events": events})
