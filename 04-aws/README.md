# Strands Agent on AWS: Deploy to Lambda or AgentCore with CDK

An agent that switches between OpenAI, Anthropic and Amazon Bedrock models loses the thread when its history lives in a process that a cold start throws away. These three AWS CDK (Cloud Development Kit) apps deploy the agent (a Strands Agents harness agent) to AWS Lambda behind Amazon API Gateway, or to Amazon Bedrock AgentCore Runtime. The conversation and a per-user memory live in Amazon DynamoDB, so a model switch, a cold start or a new AgentCore session keeps the context.

![All three stacks of the AWS track (each stack README covers its own part): a browser or script signs in with Amazon Cognito, loads the UI from CloudFront and S3, and calls either API Gateway with a Lambda function or the AgentCore Runtime; both store the conversation in DynamoDB, read provider keys from Secrets Manager, call OpenAI, Anthropic and Amazon Bedrock models, and send logs and traces to CloudWatch](images/architecture.png)

The same patterns (session state outside the process, one authenticated user per conversation, a deadline per turn) carry over to other agent frameworks.

## What are the three CDK apps?

| Stack | Folder | What it creates | Services |
|-------|--------|-----------------|----------|
| `ModelSwapBase` | [`01-base`](./01-base/) | Amazon Cognito user pool and two app clients, private Amazon S3 bucket behind Amazon CloudFront for the UI, two AWS Secrets Manager secrets (provider keys, test user) | ![CDK](https://img.shields.io/badge/AWS-CDK-232F3E?logo=amazonaws&logoColor=white) ![Cognito](https://img.shields.io/badge/Amazon-Cognito-DD344C) ![CloudFront](https://img.shields.io/badge/Amazon-CloudFront-8C4FFF) |
| `ModelSwapLambda` | [`02-lambda`](./02-lambda/) | REST API with a Cognito authorizer, one buffered Lambda function (Python 3.13, arm64, zip), DynamoDB table for sessions and memory, OpenTelemetry traces through the ADOT layer | ![Lambda](https://img.shields.io/badge/AWS-Lambda-ED7100?logo=awslambda&logoColor=white) ![API Gateway](https://img.shields.io/badge/Amazon-API%20Gateway-E7157B) ![DynamoDB](https://img.shields.io/badge/Amazon-DynamoDB-C925D1) |
| `ModelSwapAgentCore` | [`03-agentcore`](./03-agentcore/) | AgentCore Runtime (direct code deployment) with its own execution role and a JWT authorizer on the same Cognito pool, DynamoDB table, every turn inside Strands Box | ![AgentCore](https://img.shields.io/badge/Amazon-Bedrock%20AgentCore-01A88D) ![Python](https://img.shields.io/badge/Python-3.13-3776AB?logo=python&logoColor=white) |

The agent is the one in [`../01-agent`](../01-agent) with its default pack, `coding` (the folder of instructions, tools, skills and MCP servers the agent loads; MCP is the Model Context Protocol). The region is `us-east-1` and the profile comes from `AWS_PROFILE`. The three apps are independent CDK apps, but `02-lambda` and `03-agentcore` import the exports of `01-base`: deploy `01-base` first and destroy it last. Why each service exists: [docs/ARCHITECTURE.md](../docs/ARCHITECTURE.md#5-aws-track). The agent code ships as a zip, so the track needs neither FastAPI nor Docker.

## What are the prerequisites?

- An AWS account, a profile for it in `AWS_PROFILE`, and Amazon Bedrock access to the models in [`01-agent/model_swap/models.json`](../01-agent/model_swap/models.json) in `us-east-1`.
- An OpenAI API key and an Anthropic API key (stored in Secrets Manager by a script, never in code).
- Python 3.13, [`uv`](https://docs.astral.sh/uv/), Node.js with the AWS CDK CLI (`cdk`), the AWS CLI (`deploy-ui.sh` uses `aws s3 sync`), `curl` and `shasum`.
- The repo environment, because `build-lambda-zip.sh` imports the core package from `.venv/bin/python` at the repo root: run `uv sync --extra dev --extra aws --extra server` once from the repo root.
- A CDK bootstrapped account (`cdk bootstrap`, see [bootstrapping](https://docs.aws.amazon.com/cdk/v2/guide/bootstrapping.html?trk=87c4c426-cddf-4799-a299-273337552ad8&sc_channel=el)). Do not export `AWS_ACCESS_KEY_ID` of another account.
- For traces on AgentCore: CloudWatch [Transaction Search](https://docs.aws.amazon.com/AmazonCloudWatch/latest/monitoring/CloudWatch-Transaction-Search.html?trk=87c4c426-cddf-4799-a299-273337552ad8&sc_channel=el) turned on in the account (AgentCore traces need it).

## How do I deploy it?

Set up the CDK environment once:

```bash
uv venv --python 3.13 04-aws/.venv && uv pip install --python 04-aws/.venv/bin/python -r 04-aws/requirements.txt
export AWS_PROFILE=<your-profile> AWS_REGION=us-east-1
```

Deploy in this order:

```bash
(cd 04-aws/01-base && cdk deploy)                                   # Cognito, S3, CloudFront, secrets
OPENAI_API_KEY=<your-openai-key> ANTHROPIC_API_KEY=<your-anthropic-key> 04-aws/.venv/bin/python 04-aws/scripts/set-provider-keys.py
04-aws/.venv/bin/python 04-aws/scripts/create-test-user.py          # password comes from Secrets Manager
bash 04-aws/scripts/build-lambda-zip.sh                             # Lambda package
export OTEL_LAYER_ARN=<adot-python-layer-arn>                       # see the note below
(cd 04-aws/02-lambda && cdk deploy)
bash 04-aws/scripts/build-lambda-zip.sh --agentcore                 # AgentCore package
(cd 04-aws/03-agentcore && cdk deploy)
bash 04-aws/scripts/deploy-ui.sh lambda                             # or: agentcore
```

`OTEL_LAYER_ARN` is the ARN of the AWS Distro for OpenTelemetry (ADOT) Python Lambda layer for your Region. You give it at deploy time and it is never committed: take it from the "layer ARNs" table in [Send AI agent telemetry to CloudWatch](https://docs.aws.amazon.com/AmazonCloudWatch/latest/monitoring/omni-send-ai-agent-telemetry.html?trk=87c4c426-cddf-4799-a299-273337552ad8&sc_channel=el). `02-lambda/lambda_stack.py` exits with a message when the variable is empty.

The provider keys are read from your shell and written straight to Secrets Manager. They are not in CDK code, CloudFormation, the zip or the logs. Each package contains the pack that `model_swap.agent.pack_dir()` resolves (`AGENT_PACK_DIR`, else `packs/$AGENT_PACK`, default `coding`), copied whole with its `mcp.json`.
Set those variables before building to ship another pack.

### How big are the packages?

| Package | Unzipped | Limit |
|---------|----------|-------|
| Lambda | 124 MB | 250 MB unzipped including the layer (CDK uploads through S3) |
| AgentCore, with Strands Box | 251 MB | 750 MB unzipped, 250 MB zipped ([direct code deployment](https://docs.aws.amazon.com/bedrock-agentcore/latest/devguide/runtime-code-deploy-common-issues.html?trk=87c4c426-cddf-4799-a299-273337552ad8&sc_channel=el)) |

Sizes are for the `coding` pack. Zipped sizes of an earlier build are in [`2026-12-24-aws-coding.md`](../05-evals/runs/2026-12-24-aws-coding.md); the zipped size of the AgentCore package with Box was not measured. Strands Box is a sandbox that runs the agent under a policy for files, shell and network; how `build-lambda-zip.sh --agentcore` fetches it is in [`03-agentcore`](./03-agentcore/#how-do-i-deploy-and-destroy-it).

### How do I publish the UI again?

After editing `02-web/`, run `bash 04-aws/scripts/deploy-ui.sh [lambda|agentcore]`.

- It syncs `index.html`, `app.js`, `style.css` and a generated `config.json` to S3 and invalidates CloudFront. The README and the demo recorder of `02-web/` are not published.
- `config.json` holds the issuer, client id, scope, redirect and logout endpoint (public values). The page finds the authorize and token endpoints through OIDC (OpenID Connect) discovery and always sends the access token.
- The UI talks to one deployment at a time. Run the command with the other target to switch.

Sign in at the CloudFront URL (`UiUrl` output of `ModelSwapBase`) as `model-swap-test`. Its password exists only in Secrets Manager: `create-test-user.py` applies it and `get-token.py` reads it. To add another user, use the Cognito console or `admin-create-user`.

## How do I test a deployment?

Get an access token (valid one hour), then call the deployment you want.

```bash
export AGENT_TOKEN=$(04-aws/.venv/bin/python 04-aws/scripts/get-token.py)
```

Lambda (the answer is one JSON document `{"events": [...]}`):

```bash
URL=$(04-aws/.venv/bin/python -c "import sys; sys.path.insert(0,'04-aws/scripts'); from _stack import outputs; print(outputs('ModelSwapLambda')['ApiUrl'])")
```

AgentCore (the runtime ARN is URL-encoded into the path):

```bash
ARN=$(04-aws/.venv/bin/python -c "import sys; sys.path.insert(0,'04-aws/scripts'); from _stack import outputs; print(outputs('ModelSwapAgentCore')['RuntimeArn'])")
URL=https://bedrock-agentcore.us-east-1.amazonaws.com/runtimes/$(04-aws/.venv/bin/python -c "import urllib.parse,sys;print(urllib.parse.quote(sys.argv[1],safe=''))" "$ARN")
```

Then, with either `URL`:

```bash
curl -s -o /dev/null -w '%{http_code}\n' -X POST $URL/invocations -d '{"action":"models"}'   # no token: 401
.venv/bin/python 01-agent/tests/live_swap.py --url $URL \
  --models openai/gpt-6-luna,anthropic/claude-haiku-5-5,bedrock/us.amazon.nova-2-lite-v1:0,bedrock/openai.gpt-oss-120b-1:0
```

Extra checks in `04-aws/scripts/`:

| Script | What it proves |
|--------|----------------|
| `cold-start-check.py` | Lambda: the history survives a new execution environment. It adds then removes a harmless environment variable on the function to force one. |
| `agentcore-session-check.py` | AgentCore: the history survives a new runtime session. |
| `check-logs.py --since-minutes 30 <log-group> ...` | Credentials in logs: prints counts only, exits 1 on a hit. |
| `browser-check.py <dir> [name] [toolbox\|builder]` | Chrome through Cognito sign-in, with screenshots saved in `<dir>` (needs Playwright). |

## How is access secured?

Every call needs a Cognito access token (JWT, JSON Web Token). Nothing in this track is reachable without one except the CORS preflight.

| Layer | What it does |
|-------|--------------|
| Lambda API | The API Gateway Cognito authorizer validates the token and requires the scope `aws.cognito.signin.user.admin`, which ID tokens do not carry. The handler reads the user from the verified `sub` claim, never from the body. |
| Lambda function | No Function URL. The only invoke permission is the one CDK's API Gateway integration adds. |
| AgentCore | The runtime's JWT authorizer (`using_cognito`) accepts the two Cognito app clients and the same scope. `entrypoint.py` decodes the already validated token only to read `sub`. Never switch the runtime to IAM inbound auth without changing how the user is read. |
| Per-user data | Sessions are stored under `sessions/<sub>/` and memory in the store `user-<sub>`; one user cannot read another's. |
| Credentials | Provider keys live in Secrets Manager. On AgentCore they stay outside the Box sandbox (details in [`03-agentcore`](./03-agentcore/)). Logs and tool output are redacted. |
| CORS | The Lambda API allows the CloudFront origin only, for preflight and gateway errors. AgentCore answers preflight with `*`, see [its CORS note](./03-agentcore/#why-is-it-built-this-way). |
| Account-wide setting | `cloud_watch_role=True` on the REST API changes an account-wide API Gateway setting, see [`02-lambda`](./02-lambda/#why-is-it-built-this-way). |

## How does memory work?

Each user gets a long-term memory store `user-<sub>` in the sessions table, next to the conversations under `sessions/<sub>/`. Items expire 30 days after their last write (`STATE_TTL_DAYS=30`, TTL (time to live) attribute `expireAt`). Set `MEMORY_STORE=none` on the function or runtime to turn memory off; only the history is then stored. Per-user memory ran locally with file storage only ([`2026-12-27-core-local.md`](../05-evals/runs/2026-12-27-core-local.md)). It was not run on AWS.

## Which environment variables do the stacks set?

| Variable | Lambda | AgentCore | Meaning |
|----------|--------|-----------|---------|
| `SESSION_STORE` | `dynamodb` | `dynamodb` | Where conversations are stored. |
| `MEMORY_STORE` | `dynamodb` | `dynamodb` | Long-term memory per user; `none` turns it off. |
| `MEMORY_EXTRACTOR_MODEL` | default chat model | default chat model | Model that extracts memories. |
| `STATE_DYNAMODB_TABLE` | table name | table name | The sessions table. |
| `STATE_TTL_DAYS` | `30` | `30` | Item lifetime, written to `expireAt`. |
| `PROVIDER_KEYS_SECRET` | secret ARN | secret ARN | Secrets Manager secret with the OpenAI and Anthropic keys. |
| `BEDROCK_ENABLED` | `true` | `true` | Offers the Bedrock models. |
| `TURN_DEADLINE_SECONDS` | `25` | `270` | The agent ends a longer turn as `cancelled`. |
| `OTEL_PYTHON_DISABLED_INSTRUMENTATIONS` | `botocore` | `botocore` | Keeps the role's temporary access key id out of spans. |
| Stack-specific | `ALLOWED_ORIGIN`, `AGENT_PACK_DIR`, OpenTelemetry settings | `BOX=on`, `OTEL_SERVICE_NAME` | See each stack README. |

## What was verified live?

Both compute stacks, the base stack and the UI were deployed to `us-east-1` on 2026-12-27 and checked with live model calls. Evidence: [`05-evals/runs/2026-12-27-all-tracks.md`](../05-evals/runs/2026-12-27-all-tracks.md).

| Target | Check | Result |
|--------|-------|--------|
| Lambda | no token | 401 |
| Lambda | `live_swap.py --url`, toolbox, builder and sdk modes, OpenAI, Anthropic, Bedrock Nova and gpt-oss-120b | context kept across every switch (after two fixes found by these runs, see the evidence file) |
| Lambda | `cold-start-check.py` | history survived a new execution environment |
| AgentCore (Box on) | no token | 401 |
| AgentCore | `live_swap.py --url`, three modes | context kept; builder mode used `shell` inside Box |
| AgentCore | `agentcore-session-check.py` | history survived a new runtime session (`model_switched`, 2 messages kept) |
| Lambda and AgentCore | `check-logs.py`, last 120 minutes | 0 credential hits in the Lambda and AgentCore log groups (the count per stack was not recorded). |

The runs exposed one defect: the SDK tool executor overwrites `invocation_state["model"]`, so every turn with a tool call failed until the sample used the key `model_spec`. Both packages were rebuilt and redeployed after the fix.

Not verified:

- Browser sign-in against the Cognito managed login with the current UI (`browser-check.py` needs Playwright, which was not installed for the run).
- The 25 s cancel on Lambda (a turn that would pass the 29 s API Gateway limit ends as `cancelled`): not tested live.
- Box cancellation, timeout and forced-termination cleanup.
- The CloudFront response headers on the deployed UI, and DynamoDB memory on AWS.

## What does it cost to run?

It is pay per use. These are estimates from list prices, not a bill.

| Item | Estimate |
|------|----------|
| Idle | about 0.03 USD per day (two Secrets Manager secrets, DynamoDB point-in-time recovery, log storage) |
| One turn | the model price shown in the UI, plus well under 0.01 USD of Lambda, API Gateway or AgentCore time |
| CloudFront, Cognito (one user), S3, DynamoDB on demand | inside their free tiers at this volume |
| Box on AgentCore | no idle cost; adds time per request and spans in CloudWatch `aws/spans` ([overhead](./03-agentcore/#how-does-strands-box-run-inside-agentcore)) |

Measured model cost of the full three-mode run (12 turns): 0.034808 USD on AgentCore and 0.034927 USD on Lambda ([evidence](../05-evals/runs/2026-12-24-aws-coding.md)).

Official prices: [Lambda](https://aws.amazon.com/lambda/pricing/?trk=87c4c426-cddf-4799-a299-273337552ad8&sc_channel=el), [API Gateway](https://aws.amazon.com/api-gateway/pricing/?trk=87c4c426-cddf-4799-a299-273337552ad8&sc_channel=el), [AgentCore](https://aws.amazon.com/bedrock/agentcore/pricing/?trk=87c4c426-cddf-4799-a299-273337552ad8&sc_channel=el), [DynamoDB on demand](https://aws.amazon.com/dynamodb/pricing/on-demand/?trk=87c4c426-cddf-4799-a299-273337552ad8&sc_channel=el), [Secrets Manager](https://aws.amazon.com/secrets-manager/pricing/?trk=87c4c426-cddf-4799-a299-273337552ad8&sc_channel=el), [CloudFront](https://aws.amazon.com/cloudfront/pricing/?trk=87c4c426-cddf-4799-a299-273337552ad8&sc_channel=el), [Cognito](https://aws.amazon.com/cognito/pricing/?trk=87c4c426-cddf-4799-a299-273337552ad8&sc_channel=el), [CloudWatch](https://aws.amazon.com/cloudwatch/pricing/?trk=87c4c426-cddf-4799-a299-273337552ad8&sc_channel=el).

## How do I destroy it?

```bash
export OTEL_LAYER_ARN=<adot-python-layer-arn>   # the 02-lambda app reads it at synth, also for destroy
(cd 04-aws/03-agentcore && cdk destroy -f); (cd 04-aws/02-lambda && cdk destroy -f); (cd 04-aws/01-base && cdk destroy -f)
```

Buckets, tables and secrets have `DESTROY` removal policies. `ModelSwapBase` cannot be deleted while the other two stacks import its CloudFormation exports.

## Which documentation backs each decision?

| Decision | Source |
|---|---|
| REST API with a Cognito authorizer and a Lambda proxy integration; the authorizer puts the verified claims (`sub`) in the event. | [Lambda proxy input format](https://docs.aws.amazon.com/apigateway/latest/developerguide/set-up-lambda-proxy-integrations.html?trk=87c4c426-cddf-4799-a299-273337552ad8&sc_channel=el), [Cognito authorizer](https://docs.aws.amazon.com/apigateway/latest/developerguide/apigateway-integrate-with-cognito.html?trk=87c4c426-cddf-4799-a299-273337552ad8&sc_channel=el) |
| Lambda is buffered: a plain `def handler(event, context)` returns one JSON document, as in the Strands Lambda guide. Timeouts: [`02-lambda`](./02-lambda/#why-is-it-built-this-way). | [Strands Lambda guide](https://strandsagents.com/docs/user-guide/sdk/deploy/deploy_to_aws_lambda/?trk=87c4c426-cddf-4799-a299-273337552ad8&sc_channel=el), [API Gateway quotas](https://docs.aws.amazon.com/apigateway/latest/developerguide/limits.html?trk=87c4c426-cddf-4799-a299-273337552ad8&sc_channel=el) |
| The Cognito authorizer accepts the access token through the scope `aws.cognito.signin.user.admin`; AgentCore's JWT authorizer checks the client id allow list and the same scope. | [Cognito authorizer](https://docs.aws.amazon.com/apigateway/latest/developerguide/apigateway-integrate-with-cognito.html?trk=87c4c426-cddf-4799-a299-273337552ad8&sc_channel=el), [AgentCore inbound auth](https://docs.aws.amazon.com/bedrock-agentcore/latest/devguide/runtime-oauth.html?trk=87c4c426-cddf-4799-a299-273337552ad8&sc_channel=el) |
| Own AgentCore execution role: the statements of the "direct deploy execution role" page plus the trust policy conditions. | [Runtime permissions](https://docs.aws.amazon.com/bedrock-agentcore/latest/devguide/runtime-permissions.html?trk=87c4c426-cddf-4799-a299-273337552ad8&sc_channel=el) |
| Grants: five DynamoDB actions (`GetItem`, `PutItem`, `UpdateItem`, `DeleteItem`, `Query`, the calls `strands-dynamodb-storage` makes) and `secretsmanager:GetSecretValue` on one secret. | [strands-dynamodb-storage](https://github.com/aws/strands-dynamodb-storage#provisioning-and-permissions) |
| CloudFront response headers: a custom policy, stricter than the managed `SecurityHeadersPolicy`. | [MDN frame-ancestors](https://developer.mozilla.org/en-US/docs/Web/HTTP/Reference/Headers/Content-Security-Policy/frame-ancestors) |
| Lambda traces: the ADOT Lambda layer plus the documented environment variables, spans to a log group through the X-Ray OTLP endpoint; no account-wide setting. | [Send AI agent telemetry](https://docs.aws.amazon.com/AmazonCloudWatch/latest/monitoring/omni-send-ai-agent-telemetry.html?trk=87c4c426-cddf-4799-a299-273337552ad8&sc_channel=el) |
| AgentCore traces: `aws-opentelemetry-distro` in the zip and `entryPoint: ["opentelemetry-instrument", "entrypoint.py"]`. | [Strands agents on AgentCore Runtime](https://docs.aws.amazon.com/bedrock-agentcore/latest/devguide/acv-strands-on-runtime.html?trk=87c4c426-cddf-4799-a299-273337552ad8&sc_channel=el) |
| AgentCore entrypoint: `BedrockAgentCoreApp` with an async generator (SSE). Runtime construct: `aws_cdk.aws_bedrockagentcore.Runtime` (L2, `aws-cdk-lib` 2.279) with `from_code_asset` and `using_cognito`. | [Strands on AgentCore (Python)](https://strandsagents.com/docs/user-guide/sdk/deploy/deploy_to_bedrock_agentcore/python/?trk=87c4c426-cddf-4799-a299-273337552ad8&sc_channel=el) |
| Box on AgentCore Runtime. | [Deploy to AgentCore Runtime](https://strandsagents.com/docs/user-guide/box/guides/deploy-to-agentcore-runtime/?trk=87c4c426-cddf-4799-a299-273337552ad8&sc_channel=el) |

## What behaves in a way I may not expect?

| Behavior | Detail |
|----------|--------|
| AgentCore sessions | Each runtime session (header `X-Amzn-Bedrock-AgentCore-Runtime-Session-Id`) has its own workspace. The UI and `live_swap.py` send it, padded to 33 characters, so a conversation keeps its workspace. Without it the next request can land elsewhere; the conversation still continues because it lives in DynamoDB under the body's `session_id`. |
| Last model saved with the session | The runner stores it in `agent.state` (`01-agent/model_swap/runner.py`). Without it a new process cannot tell that the model changed, and `model_switched` is missing after a cold start. |
| Lambda and the 29 s limit | A turn cannot pass 29 s; the agent cancels at 25 s. Details and the alternative for long turns: [`02-lambda`](./02-lambda/#why-is-it-built-this-way). |
| Provider-keys placeholder | `ModelSwapBase` creates the secret with `REPLACE_ME` values and `set-provider-keys.py` writes the real ones. Why the placeholder stays: [`01-base`](./01-base/#why-is-it-built-this-way). |
| OpenTelemetry packages | The Lambda zip ships none (the layer provides them). The AgentCore zip resolves them with `aws-opentelemetry-distro`, not from `uv.lock`; pins in [`03-agentcore`](./03-agentcore/#how-do-i-deploy-and-destroy-it). |
| Credentials in spans | The botocore instrumentation writes the role's temporary access key id to a span attribute, so both stacks disable it with `OTEL_PYTHON_DISABLED_INSTRUMENTATIONS=botocore`. |
| Token validity | The Cognito app clients keep the default one hour for access and ID tokens. The UI uses the access token only. |

## Troubleshooting

| Symptom | Resolution |
|---------|------------|
| `cdk deploy` or `cdk destroy` in `02-lambda` exits with "set OTEL_LAYER_ARN" | Export the ADOT Python layer ARN for your Region before any `cdk` command in that folder. |
| `cdk` in `02-lambda` or `03-agentcore` exits with "run `bash 04-aws/scripts/build-lambda-zip.sh` first" | Build the package for that stack (`--agentcore` for AgentCore), then run `cdk` again. |
| `build-lambda-zip.sh` fails on `.venv/bin/python` | Run `uv sync --extra dev --extra aws --extra server` from the repo root. |
| Every request returns 401 | The token is missing, expired (one hour) or an ID token. Run `get-token.py` again and send it as `Authorization: Bearer`. |
| OpenAI or Anthropic models are missing or fail | The provider-keys secret may still hold `REPLACE_ME`. Run `set-provider-keys.py`. |
| Lambda answers `stop_reason: "cancelled"` | The turn hit the 25 s deadline. Use the AgentCore deployment. |
| `cdk destroy` of `ModelSwapBase` is refused | The other two stacks import its exports. Destroy `03-agentcore` and `02-lambda` first. |
| The UI shows the old deployment | `deploy-ui.sh` publishes one target at a time. Run it with the target you want. |
| AgentCore returns `the sandbox exited with status N; see the runtime log` | Box refused or failed; read the runtime log group in CloudWatch. See [`03-agentcore`](./03-agentcore/). |

## FAQ

### Should I use the Lambda or the AgentCore version?

Use Lambda for short turns (under 25 s) behind a plain REST API. Use AgentCore for longer turns (the agent cancels at 270 s) and for builder mode, where the model can write and run code inside Box. Both serve the same contract, [docs/API.md](../docs/API.md).

### Why does Lambda not stream?

The Strands Lambda guide uses a buffered handler, and the REST API integration is buffered. The Lambda answer is one JSON document `{"events": [...]}`. AgentCore streams SSE (Server-Sent Events).

### Where does the conversation live, and how long?

In one DynamoDB table per compute stack, under the authenticated user's `sub`. Items expire 30 days after their last write ([memory](#how-does-memory-work)).

### Can I use another pack or another model?

Yes. Set `AGENT_PACK` or `AGENT_PACK_DIR` before building. Models come from the allowlist `models.json`; the Bedrock grants cover only the Bedrock models listed there.

### Does this track need Docker?

No. Both packages are zips built with prebuilt Linux arm64 wheels, so Docker is not used.

---

## Security

See [Security](../README.md#security) in the root README.

---

## License

MIT-0. See [LICENSE](../LICENSE).
