# Amazon Bedrock AgentCore Gateway: One Tool Endpoint for the Agent on AWS (CDK)

![Cognito and Secrets Manager give a client-credentials token to the Lambda agent and the AgentCore Runtime with Strands Box. Both call the Amazon Bedrock AgentCore Gateway, which forwards to the AWS Knowledge, DeepWiki and Context7 MCP servers and to the check_python_syntax Lambda target](images/architecture.png)

`ModelSwapGateway` puts every tool of the AWS track behind one Amazon Bedrock AgentCore Gateway. The agent on AWS Lambda ([`02-lambda`](../02-lambda/)) and on AgentCore Runtime ([`03-agentcore`](../03-agentcore/)) connects to this one MCP (Model Context Protocol) endpoint and loads no tool of its own. The laptop keeps the pack's tools and `mcp.json` as they are.

## What does this stack create?

`gateway_stack.py` imports the user pool from `ModelSwapBase` and adds:

| Resource | Settings |
|----------|----------|
| Gateway `model-swap-gateway` | `aws_cdk.aws_bedrockagentcore.Gateway` (stable L2 in `aws-cdk-lib` 2.279), MCP versions 2025-06-18 and 2025-03-26, no semantic search (no extra tool, no indexing charge). |
| Inbound auth | `GatewayAuthorizer.using_cognito` limited to one client and the scope `model-swap-gateway/invoke`. A signed-in user's token is refused (403). |
| Cognito resource server and machine client | On the existing pool: scope `invoke`, client with a secret and only the client-credentials grant, one-hour access tokens. |
| Secret | `client_id` and `client_secret` of that client in AWS Secrets Manager. CDK writes it; no manual step. |
| MCP-server targets | `awsdocs` (AWS Knowledge, `https://knowledge-mcp.global.api.aws`), `deepwiki`, `context7`. Public servers, no outbound credential. |
| Lambda target `codecheck` | Tool `check_python_syntax`, a 128 MB arm64 function. Its code is `tool/handler.py` plus the pack's own `01-agent/packs/coding/tools/_syntax.py`, copied at synth time, so the check exists once. |

## What does it output?

All are CloudFormation exports read by `02-lambda` and `03-agentcore`: `Url` (the MCP endpoint), `Host`, `Issuer`, `Scope`, `TokenEndpoint`, `ClientSecretArn`. `GatewayId` is used by `scripts/check-gateway.py`.

## How does the gateway work?

```mermaid
flowchart LR
  lam["Lambda agent: Strands auth block"] -->|"client-credentials token"| gw["AgentCore Gateway /mcp"]
  rt["AgentCore runtime: token outside the box"] --> box["Strands Box egress route adds Bearer"] --> gw
  gw -->|"awsdocs___*"| k["AWS Knowledge MCP"]
  gw -->|"deepwiki___*"| d["DeepWiki MCP"]
  gw -->|"context7___*"| c["Context7 MCP"]
  gw -->|"codecheck___check_python_syntax"| f["Lambda: _syntax.py"]
```

- The gateway names each tool `<target>___<tool>` ([Call a tool](https://docs.aws.amazon.com/bedrock-agentcore/latest/devguide/gateway-using-mcp-call.html?trk=87c4c426-cddf-4799-a299-273337552ad8&sc_channel=el)). The agent's servers file calls the gateway `gateway`, and Strands adds that as a prefix, so the model sees `gateway_codecheck___check_python_syntax` and `gateway_awsdocs___aws___search_documentation`.
- Target names use only letters and digits: a hyphen would end up in every tool name and `programmatic_tool_caller` exposes tools as Python functions ([programmatic tool calling](https://strandsagents.com/docs/user-guide/harness/tools/programmatic-tool-calling/?trk=87c4c426-cddf-4799-a299-273337552ad8&sc_channel=el)).
- AWS Knowledge offers more tools than the pack uses. The servers files ([`../gateway/`](../gateway/)) keep `tool_filters.allowed` to the pattern `awsdocs___aws___(search|read)_documentation$` for this target (the other targets use their `<target>___` prefix). The filter is client side; a gateway policy engine would enforce it server side and bill per authorization.
- Lambda: the Strands `MCPClient` `auth` block (`client_id`, `client_secret`, `issuer`, `scopes`) runs the OAuth client-credentials grant and refreshes the token ([MCP transports, OAuth](https://strandsagents.com/docs/user-guide/sdk/tools/mcp-transports/?trk=87c4c426-cddf-4799-a299-273337552ad8&sc_channel=el)). `handler.py` reads the secret once per execution environment into the two `${VAR}` the file names.
- AgentCore: the client secret never enters Strands Box. `box_runner.py` gets the token from the Cognito [token endpoint](https://docs.aws.amazon.com/cognito/latest/developerguide/token-endpoint.html?trk=87c4c426-cddf-4799-a299-273337552ad8&sc_channel=el) and passes it to an `env://` egress route; the workload's file sends a placeholder ([Box network and credentials](https://strandsagents.com/docs/user-guide/box/guides/network-and-credentials/?trk=87c4c426-cddf-4799-a299-273337552ad8&sc_channel=el)). Box cannot SigV4-sign a gateway host, which is why inbound auth is a JWT and not IAM.
- `"continue_on_error": false`: if the gateway or its variables are missing, the agent build fails instead of running with no tools.
- The Lambda target receives the tool arguments as the event ([Lambda targets](https://docs.aws.amazon.com/bedrock-agentcore/latest/devguide/gateway-add-target-lambda.html?trk=87c4c426-cddf-4799-a299-273337552ad8&sc_channel=el)); the gateway's role may invoke only that function (CDK grants it).

## How do I deploy and destroy it?

After `01-base`, before `02-lambda` and `03-agentcore`:

```bash
(cd 04-aws/04-gateway && cdk deploy)
01-agent/.venv/bin/python 04-aws/scripts/check-gateway.py     # targets READY, 401/403 checks, two tool calls
```

Destroy it after the two compute stacks and before `01-base`: `(cd 04-aws/04-gateway && cdk destroy -f)`. The resource server and the client leave the pool; the pool stays.

## How do I remove it?

The compute stacks import this stack's exports, so they change first:

1. In `02-lambda/lambda_stack.py` and `03-agentcore/agentcore_stack.py`, delete the `GatewayClientSecret` import, its `keys_access` grant and the `AGENT_PACK_TOOLS`, `AGENT_MCP_CONFIG`, `MCP_GATEWAY_URL`, `GATEWAY_*` variables.
2. In `scripts/build-lambda-zip.sh`, stop copying `mcp.gateway.json`. Without that file `box_runner.py` reads the pack's `mcp.json` and the box permits its hosts again; the agent loads the pack's tools.
3. Rebuild and `cdk deploy` both compute stacks, then `(cd 04-aws/04-gateway && cdk destroy -f)`.

To remove the whole track, destroy in the order of [`../README.md`](../README.md#how-do-i-destroy-it).

## How do I add a tool (a Lambda target)?

1. Put the logic in a pack helper without the `strands` import (like `_syntax.py`) and keep the pack's `@tool` wrapper calling it, so the laptop and AWS share one copy.
2. Copy the helper next to a handler in `stage_tool_asset()` and add a `lambda_.Function` plus `GatewayTarget.for_lambda(..., gateway_target_name="<lettersdigits>", tool_schema=ToolSchema.from_inline([ToolDefinition(...)]))` in `gateway_stack.py`. The handler gets the arguments as `event`; with several tools in one target, read `context.client_context.custom["bedrockAgentCoreToolName"]`.
3. Add `"<target>___"` to `tool_filters.allowed` in both files of [`../gateway/`](../gateway/).
4. `cdk deploy` here, then rebuild and redeploy `02-lambda` and `03-agentcore` (the servers file is in their zips). Run `check-gateway.py`.

## How do I add an MCP server (a target)?

1. Add `"<name>": ("https://<server>/mcp", "<description>")` to `MCP_TARGETS` in `gateway_stack.py`. The endpoint must be HTTPS ([MCP server targets](https://docs.aws.amazon.com/bedrock-agentcore/latest/devguide/gateway-target-MCPservers.html?trk=87c4c426-cddf-4799-a299-273337552ad8&sc_channel=el)). A server that needs a key needs an outbound credential provider (`GatewayCredentialProvider.from_api_key_identity` or `from_oauth_identity`) instead of the empty list.
2. Add `"<name>___"` to `tool_filters.allowed` in both files of [`../gateway/`](../gateway/), rebuild and redeploy `02-lambda` and `03-agentcore`.
3. `cdk deploy`, then `check-gateway.py`: the new target must be READY. When the server adds tools later, synchronize the target (`SynchronizeGatewayTargets`); the gateway lists tools at create and update time.

Box needs no change: the box only reaches the gateway host.

## What does it cost?

At 500 turns a month with two tool calls each (estimates from list prices, us-east-1):

| Item | Rate | Month |
|------|------|-------|
| Gateway tool calls | 5 USD per million InvokeTool calls ([AgentCore pricing](https://aws.amazon.com/bedrock/agentcore/pricing/?trk=87c4c426-cddf-4799-a299-273337552ad8&sc_channel=el)) | under 0.01 USD |
| Cognito client-credentials tokens | per token request ([Cognito pricing](https://aws.amazon.com/cognito/pricing/?trk=87c4c426-cddf-4799-a299-273337552ad8&sc_channel=el)); Lambda refreshes about hourly per execution environment, the AgentCore runtime caches the token per process | under 1 USD |
| Secrets Manager secret | one secret ([pricing](https://aws.amazon.com/secrets-manager/pricing/?trk=87c4c426-cddf-4799-a299-273337552ad8&sc_channel=el)) | 0.40 USD |
| `codecheck` Lambda | 128 MB, a few milliseconds per call | under 0.01 USD |

Idle cost is the secret. Semantic search is off, so there is no indexing charge.

## Troubleshooting

| Symptom | Resolution |
|---------|------------|
| `check-gateway.py` shows a target not READY | The upstream server failed the gateway's handshake. Read `statusReasons` (`aws bedrock-agentcore-control get-gateway-target`), fix the endpoint, redeploy. |
| Agent turn fails with `MCP_GATEWAY_URL` | The compute stack was deployed without this stack's exports, or the zip is old. Deploy here, rebuild, redeploy. |
| AgentCore turn answers `the tool gateway is unavailable` | The runtime could not get a token (secret or token endpoint). The runtime log has the exception type. |
| A new MCP server's tools are missing | Its name is not in `tool_filters.allowed`, or the target needs synchronizing. |

## Security

- The gateway is reachable on the internet and needs a token of the machine client with the `invoke` scope. A leaked client secret lets a caller list and call these public documentation tools and the syntax check, nothing else. Rotate it by replacing the client (change its construct id and deploy).
- Never put the client secret in code, a servers file or a Lambda environment block: it lives in Secrets Manager only.

## License

See the repository [LICENSE](../../LICENSE).
