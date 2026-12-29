"""Offline checks of the synthesized CDK templates: no AWS call, no build needed.

    04-aws/.venv/bin/python 04-aws/scripts/check-synth.py

Exits 1 if one of these comes back:
- the AgentCore runtime role holds an AgentCore Identity token action (GetWorkloadAccessToken*) or the same
  statement twice (agentcore_stack.py, CONSTRUCT_SIDS);
- the CLI app client has an OAuth flow, a callback URL or a flow other than ADMIN_USER_PASSWORD_AUTH
  (base_stack.py, CliClient);
- the agent Lambda has no reserved concurrency (lambda_stack.py, RESERVED_CONCURRENCY).

The asset folders are replaced by an empty temporary folder, and EMAIL_SENDER and OTEL_LAYER_ARN by placeholders,
so the check runs on a fresh clone.
"""

import importlib
import json
import os
import sys
import tempfile
from pathlib import Path

import aws_cdk as cdk
from aws_cdk.assertions import Template

ROOT = Path(__file__).resolve().parents[1]
os.environ.setdefault("EMAIL_SENDER", "sender@example.invalid")
os.environ.setdefault("OTEL_LAYER_ARN", "arn:aws:lambda:us-east-1:111111111111:layer:placeholder:1")
ENV = cdk.Environment(account="111111111111", region="us-east-1")
failures = 0


def check(name: str, ok: bool, detail: str = "") -> None:
    global failures
    print(("ok   " if ok else "FAIL ") + name + (f" ({detail})" if detail and not ok else ""))
    failures += not ok


def load(folder: str, module: str):
    sys.path.insert(0, str(ROOT / folder))
    return importlib.import_module(module)


def resources(template: Template, kind: str) -> dict:
    return template.find_resources(kind)


with tempfile.TemporaryDirectory() as empty:
    agentcore = load("03-agentcore", "agentcore_stack")
    agentcore.BUILD = Path(empty)
    app = cdk.App()
    t = Template.from_stack(agentcore.AgentCoreStack(app, "ModelSwapAgentCore", env=ENV))
    statements = [
        s
        for p in resources(t, "AWS::IAM::Policy").values()
        for s in p["Properties"]["PolicyDocument"]["Statement"]
    ]
    actions = [
        a for s in statements for a in (s["Action"] if isinstance(s["Action"], list) else [s["Action"]])
    ]
    identity = sorted({a for a in actions if a.startswith("bedrock-agentcore:GetWorkloadAccessToken")})
    check("AgentCore role: no GetWorkloadAccessToken* action", not identity, ", ".join(identity))
    telemetry = [a for a in actions if a.split(":")[0] in ("logs", "xray", "cloudwatch")]
    repeated = sorted({a for a in telemetry if telemetry.count(a) > 1})
    check("AgentCore role: logs, X-Ray and metrics statements once", not repeated, ", ".join(repeated))
    sids = sorted({s["Sid"] for s in statements if s.get("Sid") in agentcore.CONSTRUCT_SIDS})
    check("AgentCore role: none of the Runtime construct's default statements", not sids, ", ".join(sids))
    check("AgentCore role: code asset read kept", "s3:GetObject*" in actions)
    check(
        "AgentCore role: Bedrock, DynamoDB and secrets kept",
        {"bedrock:InvokeModel", "dynamodb:Query", "secretsmanager:GetSecretValue"} <= set(actions),
    )

    base = load("01-base", "base_stack")
    app = cdk.App()
    t = Template.from_stack(base.BaseStack(app, "ModelSwapBase", env=ENV))
    clients = {k: v["Properties"] for k, v in resources(t, "AWS::Cognito::UserPoolClient").items()}
    cli = [p for k, p in clients.items() if k.startswith("UsersCliClient")]
    check("CLI client found", len(cli) == 1, str(list(clients)))
    if cli:
        p = cli[0]
        check(
            "CLI client: OAuth off",
            not p.get("AllowedOAuthFlowsUserPoolClient") and not p.get("AllowedOAuthFlows"),
            json.dumps({k: p.get(k) for k in ("AllowedOAuthFlowsUserPoolClient", "AllowedOAuthFlows")}),
        )
        check("CLI client: no callback or logout URL", not p.get("CallbackURLs") and not p.get("LogoutURLs"))
        check(
            "CLI client: admin password auth only",
            set(p.get("ExplicitAuthFlows", []))
            == {"ALLOW_ADMIN_USER_PASSWORD_AUTH", "ALLOW_REFRESH_TOKEN_AUTH"},
            str(p.get("ExplicitAuthFlows")),
        )
        check("CLI client: no secret", not p.get("GenerateSecret"))

    lam = load("02-lambda", "lambda_stack")
    lam.BUILD = Path(empty)
    app = cdk.App()
    t = Template.from_stack(lam.LambdaStack(app, "ModelSwapLambda", env=ENV))
    fns = [
        f["Properties"]
        for f in resources(t, "AWS::Lambda::Function").values()
        if f["Properties"].get("Handler") == "handler.handler"
    ]
    check("agent Lambda found", len(fns) == 1)
    if fns:
        rc = fns[0].get("ReservedConcurrentExecutions")
        check("agent Lambda: reserved concurrency set", isinstance(rc, int) and 0 < rc <= 10, str(rc))

sys.exit(1 if failures else 0)
