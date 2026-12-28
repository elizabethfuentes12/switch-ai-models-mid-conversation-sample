"""Broker: gives the signed-in user a short-lived token for their own Lambda MicroVM.

Behind an API Gateway HTTP API whose JWT authorizer validates the Amazon Cognito access token, so this code
never sees a password and never checks one. The user is the token's ``sub``, read from the authorizer's
claims (``requestContext.authorizer.jwt.claims.sub``); the request body is ignored.

1. Look up ``sub`` in the DynamoDB table (one item per user: their MicroVM id). The table is the only way
   to name a MicroVM, keyed by the caller, so a user can never reach another user's MicroVM.
2. If that MicroVM is gone (terminated, or older than this image), run a new one with the user id in the
   ``/run`` hook payload and record it with a conditional write (two parallel calls cannot both win).
3. Return its endpoint and an auth token valid for ``TOKEN_MINUTES`` (15-30 minutes, best practices) for
   the app port only; the hooks port is never in a token.

Lambda MicroVMs API: run-microvm, get-microvm, create-microvm-auth-token ("Running and using MicroVMs").
"""

from __future__ import annotations

import json
import logging
import os
import re
import time

import boto3
from botocore.exceptions import ClientError

log = logging.getLogger()
log.setLevel(logging.INFO)

IMAGE_ARN = os.environ["IMAGE_ARN"]
TABLE = boto3.resource("dynamodb").Table(os.environ["TABLE_NAME"])
MVM = boto3.client("lambda-microvms")
APP_PORT = int(os.environ.get("APP_PORT", "8080"))
TOKEN_MINUTES = int(os.environ.get("TOKEN_MINUTES", "30"))
CONNECTOR = "arn:aws:lambda:{region}:aws:network-connector:aws-network-connector:{name}"
LIVE = {"PENDING", "RUNNING", "SUSPENDING", "SUSPENDED"}
SUB = re.compile(r"^[A-Za-z0-9_-]{1,128}$")  # same rule as model_swap.state.USER_ID


def _answer(status: int, body: dict) -> dict:
    return {
        "statusCode": status,
        "headers": {"Content-Type": "application/json", "Cache-Control": "no-store"},
        "body": json.dumps(body),
    }


def _current(sub: str) -> dict | None:
    item = TABLE.get_item(Key={"sub": sub}, ConsistentRead=True).get("Item")
    if not item:
        return None
    try:
        vm = MVM.get_microvm(microvmIdentifier=item["microvm_id"])
    except ClientError as error:
        if error.response["Error"]["Code"] == "ResourceNotFoundException":
            return {"stale": item["microvm_id"]}
        raise
    # Ownership: the id came from this user's own item, and it must be a MicroVM of this image.
    if vm["state"] in LIVE and vm.get("imageArn") == IMAGE_ARN:
        return vm
    return {"stale": item["microvm_id"]}


def _run(sub: str, stale: str | None) -> dict:
    region = os.environ["AWS_REGION"]
    vm = MVM.run_microvm(
        imageIdentifier=IMAGE_ARN,
        executionRoleArn=os.environ["EXECUTION_ROLE_ARN"],
        ingressNetworkConnectors=[CONNECTOR.format(region=region, name="HTTP_INGRESS")],
        egressNetworkConnectors=[CONNECTOR.format(region=region, name="INTERNET_EGRESS")],
        idlePolicy={
            "autoResumeEnabled": True,
            "maxIdleDurationSeconds": int(os.environ["MAX_IDLE_SECONDS"]),
            "suspendedDurationSeconds": int(os.environ["SUSPENDED_SECONDS"]),
        },
        maximumDurationInSeconds=int(os.environ["MAX_DURATION_SECONDS"]),
        runHookPayload=json.dumps({"user_id": sub}),
    )
    condition = {"ConditionExpression": "attribute_not_exists(#s)", "ExpressionAttributeNames": {"#s": "sub"}}
    if stale:
        condition = {
            "ConditionExpression": "microvm_id = :old",
            "ExpressionAttributeValues": {":old": stale},
        }
    try:
        TABLE.put_item(
            Item={"sub": sub, "microvm_id": vm["microvmId"], "started": int(time.time())}, **condition
        )
    except ClientError as error:
        if error.response["Error"]["Code"] != "ConditionalCheckFailedException":
            raise
        # Another request recorded a MicroVM for this user first: keep theirs, drop this one.
        MVM.terminate_microvm(microvmIdentifier=vm["microvmId"])
        return _current(sub) or {}
    log.info("ran a new MicroVM for a user")
    return vm


def handler(event: dict, _context: object) -> dict:
    sub = (
        event.get("requestContext", {}).get("authorizer", {}).get("jwt", {}).get("claims", {}).get("sub", "")
    )
    if not SUB.match(sub):
        return _answer(401, {"message": "unauthorized"})  # unreachable behind the JWT authorizer
    try:
        vm = _current(sub)
        if vm is None or "stale" in vm:
            vm = _run(sub, vm["stale"] if vm else None)
        # The token can be issued while the MicroVM starts; a request waits until /run returned.
        deadline = time.monotonic() + 20
        while vm.get("state") == "PENDING" and time.monotonic() < deadline:
            time.sleep(1)
            vm = MVM.get_microvm(microvmIdentifier=vm["microvmId"])
        if vm.get("state") not in LIVE:
            return _answer(503, {"message": "your MicroVM is not ready, try again"})
        token = MVM.create_microvm_auth_token(
            microvmIdentifier=vm["microvmId"],
            expirationInMinutes=TOKEN_MINUTES,
            allowedPorts=[{"port": APP_PORT}],
        )["authToken"]["X-aws-proxy-auth"]
    except ClientError as error:
        # The log (never the caller) gets the operation and AWS's message, which names the denied action.
        log.error(
            "microvm call failed: %s %s: %s",
            error.operation_name,
            error.response["Error"]["Code"],
            error.response["Error"].get("Message", ""),
        )
        return _answer(502, {"message": "could not reach your MicroVM, try again"})
    return _answer(
        200,
        {
            "endpoint": f"https://{vm['endpoint']}",
            "token": token,
            "expires_in": TOKEN_MINUTES * 60,
            "state": vm["state"],
        },
    )
