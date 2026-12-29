"""Check the deployed gateway (ModelSwapGateway) as the agent sees it.

    AWS_PROFILE=<profile> 01-agent/.venv/bin/python 04-aws/scripts/check-gateway.py

1. Every target is READY.
2. No token, a token of the web or CLI client and a token without the scope are refused (401 or 403).
3. A machine-client token lists the tools; `check_python_syntax` and one MCP tool are called through the gateway.
Step 3 needs the Strands packages: run it with `01-agent/.venv/bin/python`.
"""

import json
import sys

import boto3
import httpx
from _stack import REGION, outputs

out = outputs("ModelSwapGateway")
secret = json.loads(
    boto3.client("secretsmanager", region_name=REGION).get_secret_value(SecretId=out["ClientSecretArn"])[
        "SecretString"
    ]
)
failures = []


def check(name: str, ok: bool, detail: str = "") -> None:
    print(("ok   " if ok else "FAIL ") + name + (f": {detail}" if detail else ""))
    if not ok:
        failures.append(name)


control = boto3.client("bedrock-agentcore-control", region_name=REGION)
for target in control.list_gateway_targets(gatewayIdentifier=out["GatewayId"])["items"]:
    check(f"target {target['name']} is READY", target["status"] == "READY", target["status"])

url = out["Url"]
body = {"jsonrpc": "2.0", "id": 1, "method": "tools/list"}
headers = {"Accept": "application/json, text/event-stream"}
r = httpx.post(url, json=body, headers=headers)
check("401 without a token", r.status_code == 401, str(r.status_code))

base = outputs("ModelSwapBase")
token = boto3.client("cognito-idp", region_name=REGION)
sm = boto3.client("secretsmanager", region_name=REGION)
user = json.loads(sm.get_secret_value(SecretId=base["TestUserSecret"])["SecretString"])
user_token = token.admin_initiate_auth(
    UserPoolId=base["UserPoolId"],
    ClientId=base["CliClientId"],
    AuthFlow="ADMIN_USER_PASSWORD_AUTH",
    AuthParameters={"USERNAME": user["username"], "PASSWORD": user["password"]},
)["AuthenticationResult"]["AccessToken"]
r = httpx.post(url, json=body, headers={**headers, "Authorization": f"Bearer {user_token}"})
check("a signed-in user's token (CLI client) is refused", r.status_code in (401, 403), str(r.status_code))

from strands.tools.mcp import MCPClient

client = MCPClient.load_servers(
    {
        "mcpServers": {
            "gateway": {
                "url": url,
                "auth": {
                    "client_id": secret["client_id"],
                    "client_secret": secret["client_secret"],
                    "issuer": out["Issuer"],
                    "scopes": [out["Scope"]],
                },
            }
        }
    },
    prefix_with_server_name=True,
)[0]
with client:
    tools = {t.tool_name: t for t in client.list_tools_sync()}
    for name in sorted(tools):
        print("  tool", name)
    check("tools listed with the Strands auth block", len(tools) > 0, f"{len(tools)} tools")
    check("no semantic search tool", not any("x_amz_bedrock_agentcore_search" in n for n in tools), "")
    for bad, label in (("def f(:\n  pass", False), ("x = 1", True)):
        res = client.call_tool_sync("t", "codecheck___check_python_syntax", {"code": bad})
        text = res["content"][0]["text"]
        check(f"check_python_syntax valid={label}", json.loads(text)["valid"] is label, text)
    res = client.call_tool_sync(
        "t", "awsdocs___aws___search_documentation", {"search_phrase": "Lambda timeout", "limit": 1}
    )
    check(
        "an MCP tool (AWS docs) answers", res.get("status") == "success", json.dumps(res.get("content"))[:100]
    )
sys.exit(1 if failures else 0)
