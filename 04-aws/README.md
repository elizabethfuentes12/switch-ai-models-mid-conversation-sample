# Plan 4: AWS

Everything here is AWS services deployed with the AWS CDK (Python). No FastAPI, no Docker: the agent
code is a zip. The agent is the one in [`../01-agent`](../01-agent). Region `us-east-1`, profile in
`AWS_PROFILE`. Verified on 2026-12-24; evidence in [`../05-evals/runs`](../05-evals/runs).

| Stack | Folder | What it adds | Status |
|-------|--------|--------------|--------|
| `ModelSwapBase` | [`01-base`](./01-base) | Cognito (user pool, public PKCE web client, token client, hosted login), private S3 + CloudFront (OAC) for the UI, Secrets Manager secrets (provider keys, test user) | deployed, verified |
| `ModelSwapLambda` | [`02-lambda`](./02-lambda) | REST API + Cognito authorizer, Lambda (Python 3.13, arm64, zip), DynamoDB sessions, ADOT traces | deployed, gate green |
| `ModelSwapAgentCore` | [`03-agentcore`](./03-agentcore) | AgentCore Runtime (direct code deployment), JWT authorizer from the same Cognito, DynamoDB sessions | deployed, gate green |

Why each service exists: [docs/ARCHITECTURE.md](../docs/ARCHITECTURE.md#5-aws-track).

## Setup (once)

```bash
uv venv --python 3.13 04-aws/.venv && uv pip install --python 04-aws/.venv/bin/python -r 04-aws/requirements.txt
export AWS_PROFILE=<your-profile> AWS_REGION=us-east-1
```

CDK needs the account bootstrapped once (`cdk bootstrap`). Do not export `AWS_ACCESS_KEY_ID` of another account.

## Deploy

```bash
(cd 04-aws/01-base && cdk deploy)                                   # Cognito, S3, CloudFront, secrets
OPENAI_API_KEY=... ANTHROPIC_API_KEY=... 04-aws/.venv/bin/python 04-aws/scripts/set-provider-keys.py
04-aws/.venv/bin/python 04-aws/scripts/create-test-user.py          # password comes from Secrets Manager
bash 04-aws/scripts/build-lambda-zip.sh                             # Lambda package
(cd 04-aws/02-lambda && cdk deploy)
bash 04-aws/scripts/build-lambda-zip.sh --agentcore                 # AgentCore package
(cd 04-aws/03-agentcore && cdk deploy)
bash 04-aws/scripts/deploy-ui.sh lambda                             # or: agentcore
```

The keys are read from your shell and written straight to Secrets Manager; they are not in CDK code,
CloudFormation, the zip or the logs. The packages contain the pack that `model_swap.agent.pack_dir()`
resolves (`AGENT_PACK_DIR`, else `packs/$AGENT_PACK`); set those variables before building to ship another pack.

**Publish the UI again** after editing `02-web/`: `bash 04-aws/scripts/deploy-ui.sh [lambda|agentcore]`
(sync to S3, write `config.json` for the chosen target, invalidate CloudFront). The UI talks to one
deployment at a time; run the command with the other target to switch.

## Get a token and test

```bash
export AGENT_TOKEN=$(04-aws/.venv/bin/python 04-aws/scripts/get-token.py)   # access token, 1 hour
# Lambda:
URL=$(04-aws/.venv/bin/python -c "import sys; sys.path.insert(0,'04-aws/scripts'); from _stack import outputs; print(outputs('ModelSwapLambda')['ApiUrl'])")
# AgentCore (the runtime ARN is url-encoded into the path):
ARN=$(04-aws/.venv/bin/python -c "import sys; sys.path.insert(0,'04-aws/scripts'); from _stack import outputs; print(outputs('ModelSwapAgentCore')['RuntimeArn'])")
URL=https://bedrock-agentcore.us-east-1.amazonaws.com/runtimes/$(python3 -c "import urllib.parse,sys;print(urllib.parse.quote(sys.argv[1],safe=''))" "$ARN")

curl -s -o /dev/null -w '%{http_code}\n' -X POST $URL/invocations -d '{"action":"models"}'   # no token: 401
python 01-agent/tests/live_swap.py --url $URL \
  --models openai/gpt-6-luna,anthropic/claude-haiku-5-5,bedrock/us.amazon.nova-2-lite-v1:0,bedrock/openai.gpt-oss-120b-1:0

04-aws/.venv/bin/python 04-aws/scripts/cold-start-check.py             # Lambda: history survives a new execution environment
04-aws/.venv/bin/python 04-aws/scripts/agentcore-session-check.py      # AgentCore: history survives a new runtime session
04-aws/.venv/bin/python 04-aws/scripts/check-logs.py --since-minutes 30 <log-group> ...   # credentials in logs: counts only
python 04-aws/scripts/browser-check.py <dir>                           # real Chrome through Cognito sign-in (needs playwright)
```

Sign in to the UI at the CloudFront URL (`UiUrl` output of `ModelSwapBase`) as `model-swap-test`; its
password exists only in Secrets Manager (`create-test-user.py` applies it, `get-token.py` reads it).
For a real user, add one in the Cognito console or with `admin-create-user`.

## Destroy

```bash
(cd 04-aws/03-agentcore && cdk destroy -f); (cd 04-aws/02-lambda && cdk destroy -f); (cd 04-aws/01-base && cdk destroy -f)
```

Buckets, tables and secrets have `DESTROY` removal policies. The CloudFormation exports of `ModelSwapBase`
keep it from being deleted while the other two exist.

## Cost left running

Everything is pay per use. Idle: about $0.03 per day (two Secrets Manager secrets, DynamoDB point-in-time
recovery, log storage). A turn costs the model price shown in the UI plus fractions of a cent of Lambda,
API Gateway or AgentCore time. CloudFront, Cognito (one user), S3 and DynamoDB on demand stay inside free tiers
at this volume. These are estimates from the list prices, not a bill.

## Decisions and the pages they come from (all read 2026-12-24)

| Decision | Source |
|---|---|
| REST API, not HTTP API: Regional REST APIs can raise the integration timeout above 29 s (quota request) and stream up to 15 minutes. HTTP APIs cap at 30 s. A turn took at most 15 s here, so the default 29 s is enough; the Lambda returns one JSON document. | [Integration timeout](https://docs.aws.amazon.com/apigateway/latest/developerguide/api-gateway-integration-settings-integration-timeout.html), [Response transfer mode](https://docs.aws.amazon.com/apigateway/latest/developerguide/response-transfer-mode.html) |
| No response streaming on Lambda: managed Python runtimes cannot stream (Node.js only), and the Strands Lambda guide does not stream. SSE is served by AgentCore. | [Lambda response streaming](https://docs.aws.amazon.com/lambda/latest/dg/configuration-response-streaming.html), [Strands on Lambda](https://strandsagents.com/docs/user-guide/sdk/deploy/deploy_to_aws_lambda/index.md) |
| Cognito authorizer accepts the **access** token through the scope `aws.cognito.signin.user.admin`; the same token works for AgentCore's JWT authorizer (`client_id` allow list). | [API Gateway Cognito authorizer](https://docs.aws.amazon.com/apigateway/latest/developerguide/apigateway-integrate-with-cognito.html) |
| CORS: Lambda API allows the CloudFront origin only (preflight and gateway errors). **AgentCore answers preflight itself with `Access-Control-Allow-Origin: *`**; the origin cannot be restricted, the call still needs the bearer token (no cookies). | observed with `curl -X OPTIONS` on the runtime endpoint |
| Traces on Lambda: AWS Lambda Layer for OpenTelemetry (Python, layer 35) plus the documented environment variables, spans to a log group through the X-Ray OTLP endpoint; no account-wide setting. | [Send AI agent telemetry](https://docs.aws.amazon.com/AmazonCloudWatch/latest/monitoring/omni-send-ai-agent-telemetry.html), [Sending spans to your own log group](https://docs.aws.amazon.com/AmazonCloudWatch/latest/monitoring/CloudWatch-Transaction-Search-custom-log-group.html), [ADOT Lambda layer ARNs](https://aws-otel.github.io/docs/getting-started/lambda) |
| Traces on AgentCore: `aws-opentelemetry-distro` in the zip and `entryPoint: ["opentelemetry-instrument", "entrypoint.py"]`; the runtime injects the OpenTelemetry variables; Transaction Search must be on in the account (it was). | [Strands agents on AgentCore Runtime](https://docs.aws.amazon.com/bedrock-agentcore/latest/devguide/acv-strands-on-runtime.html) |
| AgentCore entrypoint: `BedrockAgentCoreApp` with an async generator (SSE). Runtime construct: `aws_cdk.aws_bedrockagentcore.Runtime` (L2, in `aws-cdk-lib` 2.279) with `AgentRuntimeArtifact.from_code_asset` and `RuntimeAuthorizerConfiguration.using_jwt`. | [Strands on AgentCore (Python)](https://strandsagents.com/docs/user-guide/sdk/deploy/deploy_to_bedrock_agentcore/python/index.md), [CfnRuntime](https://constructs.dev/packages/aws-cdk-lib/v/2.279.0/api/CfnRuntime?lang=typescript&submodule=aws_bedrockagentcore) |
| Zip limits and Linux arm64 wheels for AgentCore code deploy: 250 MB zipped, 750 MB unzipped. | [Direct code deployment](https://docs.aws.amazon.com/bedrock-agentcore/latest/devguide/runtime-code-deploy-common-issues.html) |
| Session store DynamoDB (`strands-dynamodb-storage`, `pk`/`sk`). | `01-agent/model_swap/state.py` |

## Things that behave in a way you may not expect

- **AgentCore sessions.** Each runtime session (header `X-Amzn-Bedrock-AgentCore-Runtime-Session-Id`) is its own
  microVM. `live_swap.py` and the UI do not send it, so every request may land on a new microVM; the conversation
  still continues because it lives in DynamoDB under the body's `session_id`. Sending a stable runtime session id
  would also keep the in-process agent warm.
- **The last model is saved with the session.** Without it a new process cannot tell that the model changed, and
  `model_switched` is missing after a cold start. The proposal is in [`core-patch-last-model.diff`](./core-patch-last-model.diff)
  (a change to `01-agent/model_swap/runner.py`); the deployed stacks were built with it.
- **OpenTelemetry versions.** The Lambda zip ships no `opentelemetry*` package: the layer's copy is used, because a
  second copy in `/var/task` breaks the distro. The AgentCore zip resolves OpenTelemetry (and `protobuf`, `pyyaml`)
  together with `aws-opentelemetry-distro==0.24.0`, not from `uv.lock`.
- **Credentials in spans.** The botocore instrumentation writes the role's temporary access key id to a span
  attribute; both stacks disable it (`OTEL_PYTHON_DISABLED_INSTRUMENTATIONS=botocore`).
- **Memory store.** Both stacks run with `MEMORY_STORE=none`; only the conversation history is persisted.
- **uvicorn.** The Lambda zip has no `fastapi` or `uvicorn`. The AgentCore zip has no `fastapi`; `uvicorn` is there
  because `bedrock-agentcore` serves with it.
- `cold-start-check.py` adds then removes a harmless environment variable on the function to force a new environment.
