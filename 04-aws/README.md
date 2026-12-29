# Strands Agent on AWS: Deploy to Lambda or AgentCore with CDK

Four AWS CDK (Cloud Development Kit) apps deploy the agent to AWS Lambda behind Amazon API Gateway, or to Amazon Bedrock AgentCore Runtime. The conversation and a per-user memory live in Amazon DynamoDB, so a cold start or a new AgentCore session keeps the context. Every tool and MCP server reaches the agent through one Amazon Bedrock AgentCore Gateway.

![AWS architecture of four CDK stacks. The base stack holds two CloudFront and S3 UI sites, one for Lambda and one for AgentCore, each with a config.json that names only its own API, and Cognito, which emails a one-time code through Amazon SES. The browser calls API Gateway with Lambda, or AgentCore Runtime with Strands Box. Both agents get their tools from the AgentCore Gateway](images/architecture.png)

## What are the four CDK apps?

| Stack | Folder | What it creates | Services |
|-------|--------|-----------------|----------|
| `ModelSwapBase` | [`01-base`](./01-base/) | Amazon Cognito user pool (email one-time code sign-in through Amazon SES) and two app clients, two UI sites (each a private Amazon S3 bucket behind Amazon CloudFront), two AWS Secrets Manager secrets (provider keys, test user) | ![CDK](https://img.shields.io/badge/AWS-CDK-232F3E?logo=amazonaws&logoColor=white) ![Cognito](https://img.shields.io/badge/Amazon-Cognito-DD344C) ![CloudFront](https://img.shields.io/badge/Amazon-CloudFront-8C4FFF) |
| `ModelSwapGateway` | [`04-gateway`](./04-gateway/) | AgentCore Gateway with three MCP-server targets (AWS Knowledge, DeepWiki, Context7) and one Lambda target (`check_python_syntax`), a Cognito resource server and machine client on the `01-base` pool, its secret | ![AgentCore](https://img.shields.io/badge/Amazon-Bedrock%20AgentCore%20Gateway-01A88D) ![Lambda](https://img.shields.io/badge/AWS-Lambda-ED7100?logo=awslambda&logoColor=white) |
| `ModelSwapLambda` | [`02-lambda`](./02-lambda/) | REST API with a Cognito authorizer, one buffered Lambda function (Python 3.13, arm64, zip), DynamoDB table for sessions and memory, OpenTelemetry traces through the ADOT layer | ![Lambda](https://img.shields.io/badge/AWS-Lambda-ED7100?logo=awslambda&logoColor=white) ![API Gateway](https://img.shields.io/badge/Amazon-API%20Gateway-E7157B) ![DynamoDB](https://img.shields.io/badge/Amazon-DynamoDB-C925D1) |
| `ModelSwapAgentCore` | [`03-agentcore`](./03-agentcore/) | AgentCore Runtime (direct code deployment) with its own execution role and a JWT authorizer on the same Cognito pool, DynamoDB table, every turn inside Strands Box | ![AgentCore](https://img.shields.io/badge/Amazon-Bedrock%20AgentCore-01A88D) ![Python](https://img.shields.io/badge/Python-3.13-3776AB?logo=python&logoColor=white) |

- The agent is the one in [`../01-agent`](../01-agent) with the default `coding` pack (the folder of instructions, tools, skills and Model Context Protocol (MCP) servers the agent loads). On AWS it loads the pack's instructions and skills; its tools and MCP servers come from the gateway ([How does the gateway work?](#how-does-the-gateway-work)). The folder number is not the deploy order.
- Region: `us-east-1`. Profile: `AWS_PROFILE`.
- `04-gateway`, `02-lambda` and `03-agentcore` import exports of `01-base` (`02-lambda` and `03-agentcore` also those of `04-gateway`): deploy `01-base`, then `04-gateway`, then the compute stacks; destroy in the reverse order.
- Lambda and AgentCore are two separate applications, each with its own UI URL (`LambdaUiUrl`, `AgentCoreUiUrl` outputs of `ModelSwapBase`) and its own API.
- Why each service exists: [docs/ARCHITECTURE.md](../docs/ARCHITECTURE.md#5-aws-track).
- The agent code ships as a zip, so the track needs no FastAPI and no Docker.
- The stacks run the cdk-nag AwsSolutions checks; each suppression has a reason in the code.

## What are the prerequisites?

- An AWS account, a profile for it in `AWS_PROFILE`, and Amazon Bedrock access to the models in [`01-agent/model_swap/models.json`](../01-agent/model_swap/models.json) in `us-east-1`.
- An OpenAI API key and an Anthropic API key (stored in Secrets Manager by a script, never in code).
- An email address for sign-in codes: an [Amazon SES](https://docs.aws.amazon.com/ses/latest/dg/creating-identities.html?trk=87c4c426-cddf-4799-a299-273337552ad8&sc_channel=el) identity, set as `EMAIL_SENDER`. A new SES account is in the [sandbox](https://docs.aws.amazon.com/ses/latest/dg/request-production-access.html?trk=87c4c426-cddf-4799-a299-273337552ad8&sc_channel=el), which sends only to verified addresses: verify each person's address, or request production access.
- Python 3.13, [`uv`](https://docs.astral.sh/uv/), Node.js with the AWS CDK CLI (`cdk`), the AWS CLI (`deploy-ui.sh` uses `aws s3 sync`), `curl` and `shasum`.
- The repo environment, because `build-lambda-zip.sh` imports the core package from `01-agent/.venv/bin/python` at the repo root: run `uv sync --project 01-agent --extra dev --extra aws --extra server` once from the repo root.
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
export EMAIL_SENDER=<sender-address>                                # Cognito sends sign-in codes from it (SES)
(cd 04-aws/01-base && cdk deploy -c sesOnly=true)                   # new account only: creates the SES identity; click the link SES emails
(cd 04-aws/01-base && cdk deploy)                                   # Cognito, two UI sites, secrets (-c sesIdentity=existing reuses an identity already verified in the account)
OPENAI_API_KEY=<your-openai-key> ANTHROPIC_API_KEY=<your-anthropic-key> 04-aws/.venv/bin/python 04-aws/scripts/set-provider-keys.py
04-aws/.venv/bin/python 04-aws/scripts/create-test-user.py          # password comes from Secrets Manager
04-aws/scripts/users.sh add <you@example.com>                       # a person: no password, signs in with an emailed code
(cd 04-aws/04-gateway && cdk deploy)                                # AgentCore Gateway, its Cognito client and secret
bash 04-aws/scripts/build-lambda-zip.sh                             # Lambda package
export OTEL_LAYER_ARN=<adot-python-layer-arn>                       # see the note below
(cd 04-aws/02-lambda && cdk deploy)
bash 04-aws/scripts/build-lambda-zip.sh --agentcore                 # AgentCore package
(cd 04-aws/03-agentcore && cdk deploy)
bash 04-aws/scripts/deploy-ui.sh lambda                             # Lambda site
bash 04-aws/scripts/deploy-ui.sh agentcore                          # AgentCore site
```

`OTEL_LAYER_ARN` is the ARN of the AWS Distro for OpenTelemetry (ADOT) Python Lambda layer for your Region. Export it before `cdk deploy`; it is not committed. Take it from the "layer ARNs" table in [Send AI agent telemetry to CloudWatch](https://docs.aws.amazon.com/AmazonCloudWatch/latest/monitoring/omni-send-ai-agent-telemetry.html?trk=87c4c426-cddf-4799-a299-273337552ad8&sc_channel=el). `02-lambda/lambda_stack.py` exits with a message when the variable is empty.

The provider keys are read from your shell and written straight to Secrets Manager. They are not in CDK code, CloudFormation, the zip or the logs. Each package contains one pack, copied whole with its `mcp.json`: `AGENT_PACK_DIR`, else `packs/$AGENT_PACK` (default `coding`). Set `AGENT_PACK` or `AGENT_PACK_DIR` before building to ship another pack.

### How big are the packages?

| Package | Unzipped | Limit |
|---------|----------|-------|
| Lambda | 153 MB (includes the 32 MB `bin/monty` of `programmatic_tool_caller`) | 250 MB unzipped including the layer (CDK uploads through S3) |
| AgentCore, with Strands Box | 250 MB | 750 MB unzipped, 250 MB zipped ([direct code deployment](https://docs.aws.amazon.com/bedrock-agentcore/latest/devguide/runtime-code-deploy-common-issues.html?trk=87c4c426-cddf-4799-a299-273337552ad8&sc_channel=el)) |

Sizes are for the `coding` pack. The zipped size of the AgentCore package with Box is not measured. These two numbers come from `du -sm 04-aws/build/<target>` after the build and are the only place they are written. Strands Box is a sandbox that runs the agent under a policy for files, shell and network; how `build-lambda-zip.sh --agentcore` fetches it is in [`03-agentcore`](./03-agentcore/#how-do-i-deploy-and-destroy-it).

### How do I publish the UI again?

After editing `02-web/`, run `bash 04-aws/scripts/deploy-ui.sh lambda` and `bash 04-aws/scripts/deploy-ui.sh agentcore`.

- It syncs the page files (`index.html`, `compare.html`, their scripts and `style.css`) and a generated `config.json` to S3 and invalidates CloudFront. The README and the demo recorder of `02-web/` are not published.
- `config.json` holds the issuer, client id, scope, redirect and logout endpoint (public values). The page finds the authorize and token endpoints through OIDC (OpenID Connect) discovery and always sends the access token.
- Each target has its own site and its own `config.json` pointing at its own API; there is nothing to switch. The Cognito web client lists both site URLs as callback and logout URLs.

Open the CloudFront URL of the deployment (`LambdaUiUrl` or `AgentCoreUiUrl` output of `ModelSwapBase`), choose sign in, type your email and then the one-time code Cognito emails you. Add a person with `users.sh add <email>` ([How do I sign in?](./01-base/README.md#how-do-i-sign-in)). The scripted user `model-swap-test` signs in with a password that exists only in Secrets Manager: `create-test-user.py` applies it and `get-token.py` reads it.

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
01-agent/.venv/bin/python 01-agent/tests/live_swap.py --url $URL \
  --models openai/gpt-6-luna,anthropic/claude-haiku-5-5,bedrock/us.amazon.nova-2-lite-v1:0,bedrock/openai.gpt-oss-120b-1:0
```

Extra checks in `04-aws/scripts/`:

| Script | What it proves |
|--------|----------------|
| `cold-start-check.py` | Lambda: the history survives a new execution environment. It adds then removes a harmless environment variable on the function to force one. |
| `agentcore-session-check.py` | AgentCore: the history survives a new runtime session. |
| `check-logs.py --since-minutes 30 <log-group> ...` | Credentials in logs (provider keys, the gateway client secret, key shapes, JWTs): prints counts only, exits 1 on a hit. |
| `check-gateway.py` (run with `01-agent/.venv/bin/python`) | Gateway: every target READY, 401 without a token, 403 with a user's token, tools listed through the Strands `auth` block, `check_python_syntax` and an AWS docs tool called. |
| `gateway-turns.py <URL> [model]` | A deployment: one toolbox turn calls an MCP tool and one calls `check_python_syntax` through the gateway, one builder turn calls a gateway tool from `programmatic_tool_caller`. |
| `browser-check.py <dir> lambda\|agentcore [name] [toolbox\|builder]` | Chrome on that target's UI, signing in as the test user on the managed login page (username, then password), with a screenshot saved in `<dir>` (needs Playwright). |
| `users.sh add\|delete <email>` | Adds or removes a person in the Cognito pool; no password. |
| `check-synth.py` (run with `04-aws/.venv/bin/python`, offline) | Synthesizes `01-base`, `02-lambda` and `03-agentcore` with placeholders and exits 1 if the AgentCore role holds a `GetWorkloadAccessToken*` action or a duplicated statement, if the CLI client has an OAuth flow, a callback URL or a flow other than admin password auth, or if the agent Lambda has no reserved concurrency. No AWS call, no build needed. |

## How is access secured?

Every call needs a Cognito access token (JWT, JSON Web Token). Nothing in this track is reachable without one except the CORS preflight.

| Layer | What it does |
|-------|--------------|
| Lambda API | The API Gateway Cognito authorizer validates the token and requires the scope `aws.cognito.signin.user.admin`, which ID tokens do not carry. The handler reads the user from the verified `sub` claim, never from the body. |
| AgentCore | The runtime's JWT authorizer (`using_cognito`) accepts the two Cognito app clients and the same scope. `entrypoint.py` decodes the already validated token only to read `sub`. Never switch the runtime to IAM inbound auth without changing how the user is read. |
| Scripted test user | `get-token.py` signs in through the `CliClient` app client with `AdminInitiateAuth`, which needs IAM credentials of the account (`cognito-idp:AdminInitiateAuth`). The client has no OAuth flow and no callback URL, so it cannot be used from the internet ([to turn OAuth on](#how-do-i-turn-on-the-hosted-sign-in-for-a-cli-client)). |
| AgentCore role | One copy of each logs, X-Ray and metrics statement and no AgentCore Identity token actions: the stack removes the statements the `Runtime` construct adds to every execution role, and `check-synth.py` fails if they come back. |
| Per-user data | Sessions are stored under `sessions/<sub>/` and memory in the store `user-<sub>`; one user cannot read another's. |
| Tool gateway | JWT authorizer limited to the gateway's machine client and the scope `model-swap-gateway/invoke`; a user's token gets 403. Its client secret lives in Secrets Manager and stays outside Box on AgentCore ([`04-gateway`](./04-gateway/#how-does-the-gateway-work)). |
| Credentials | Provider keys live in Secrets Manager. On AgentCore they stay outside the Box sandbox (details in [`03-agentcore`](./03-agentcore/)). Logs and tool output are redacted. |
| CORS | The Lambda API allows the CloudFront origin only, for preflight and gateway errors. AgentCore answers preflight with `*`, see [its CORS note](./03-agentcore/#why-is-it-built-this-way). |

## How does the gateway work?

`ModelSwapGateway` ([`04-gateway`](./04-gateway/)) is the agent's single source of tools on AWS. The agent loads no `tools/*.py` (`AGENT_PACK_TOOLS=off`) and one MCP server, the gateway ([`gateway/mcp.lambda.json`](./gateway/mcp.lambda.json), [`gateway/mcp.agentcore.json`](./gateway/mcp.agentcore.json)). The model sees `gateway_<target>___<tool>`, for example `gateway_codecheck___check_python_syntax`.

| Host | How the agent authenticates |
|------|-----------------------------|
| Lambda | The Strands `MCPClient` `auth` block runs the OAuth client-credentials grant against Cognito and refreshes the token. `handler.py` reads the client id and secret from Secrets Manager into the two variables the file names. |
| AgentCore | `box_runner.py` fetches the token outside Strands Box and an `env://` egress route adds it to requests to the gateway host, the only MCP host the Box policy permits. The workload holds a placeholder. |

How to add a tool (a Lambda target), an MCP server (a target), the cost and how to remove it: [`04-gateway/README.md`](./04-gateway/). To remove the gateway, the compute stacks need their previous wiring (pack tools and `mcp.json`) back first, because they import its exports.

## How does memory work?

Each user gets a long-term memory store `user-<sub>` in the sessions table, next to the conversations under `sessions/<sub>/`. Items expire 30 days after their last write (`STATE_TTL_DAYS=30`, TTL (time to live) attribute `expireAt`). Set `MEMORY_STORE=none` on the function or runtime to turn memory off; only the history is then stored. Per-user memory is tested with file storage only, not on AWS.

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
| `MCP_GATEWAY_URL` | gateway URL | gateway URL | The agent's only MCP server. |
| `GATEWAY_SECRET`, `GATEWAY_SCOPE` | secret ARN, scope | secret ARN, scope | The gateway's Cognito client and scope. |
| `AGENT_PACK_TOOLS`, `AGENT_MCP_CONFIG` | `off`, `/var/task/mcp.gateway.json` | set inside the box | Pack tools off, the gateway servers file on. |
| `OTEL_PYTHON_DISABLED_INSTRUMENTATIONS` | `botocore` | `botocore` | Keeps the role's temporary access key id out of spans. |
| Stack-specific | `ALLOWED_ORIGIN`, `AGENT_PACK_DIR`, `GATEWAY_ISSUER`, `MONTY_BIN`, OpenTelemetry settings | `BOX=on`, `GATEWAY_TOKEN_ENDPOINT`, `OTEL_SERVICE_NAME` | See each stack README. |

## What does it cost to run?

It is pay per use. These are estimates from list prices, not a bill.

| Item | Estimate |
|------|----------|
| Idle | about 0.04 USD per day (three Secrets Manager secrets, DynamoDB point-in-time recovery, log storage) |
| Tool gateway | under 1.50 USD per month at 500 turns ([`04-gateway`](./04-gateway/#what-does-it-cost)): 5 USD per million tool calls, Cognito token requests, one secret |
| Lambda concurrency | reserved concurrency 5 on the agent function: at most five turns run at once, so a signed-in caller at the API limit (5 requests per second, 29 s each) cannot start about 145 parallel model calls. Extra calls are throttled. Raise `RESERVED_CONCURRENCY` in `02-lambda/lambda_stack.py` for more users. |
| One turn | the model price shown in the UI, plus well under 0.01 USD of Lambda, API Gateway or AgentCore time |
| Box on AgentCore | no idle cost; adds time per request and spans in CloudWatch `aws/spans` ([overhead](./03-agentcore/#how-does-strands-box-run-inside-agentcore)) |

Model cost of a full three-mode run (12 turns): about 0.035 USD on both stacks.

Official prices: [Lambda](https://aws.amazon.com/lambda/pricing/?trk=87c4c426-cddf-4799-a299-273337552ad8&sc_channel=el), [AgentCore](https://aws.amazon.com/bedrock/agentcore/pricing/?trk=87c4c426-cddf-4799-a299-273337552ad8&sc_channel=el) and [DynamoDB on demand](https://aws.amazon.com/dynamodb/pricing/on-demand/?trk=87c4c426-cddf-4799-a299-273337552ad8&sc_channel=el).

## How do I destroy it?

```bash
export OTEL_LAYER_ARN=<adot-python-layer-arn>   # the 02-lambda app reads it at synth, also for destroy
(cd 04-aws/03-agentcore && cdk destroy -f); (cd 04-aws/02-lambda && cdk destroy -f)
(cd 04-aws/04-gateway && cdk destroy -f); (cd 04-aws/01-base && cdk destroy -f)
```

Buckets, tables and secrets have `DESTROY` removal policies. `ModelSwapBase` cannot be deleted while another stack imports its CloudFormation exports, and `ModelSwapGateway` cannot be deleted while a compute stack imports its exports.

## Which documentation backs each decision?

| Decision | Source |
|---|---|
| REST API with a Cognito authorizer and a Lambda proxy integration; the authorizer puts the verified claims (`sub`) in the event. | [Lambda proxy input format](https://docs.aws.amazon.com/apigateway/latest/developerguide/set-up-lambda-proxy-integrations.html?trk=87c4c426-cddf-4799-a299-273337552ad8&sc_channel=el), [Cognito authorizer](https://docs.aws.amazon.com/apigateway/latest/developerguide/apigateway-integrate-with-cognito.html?trk=87c4c426-cddf-4799-a299-273337552ad8&sc_channel=el) |
| Own AgentCore execution role: the statements of the "direct deploy execution role" page plus the trust policy conditions. | [Runtime permissions](https://docs.aws.amazon.com/bedrock-agentcore/latest/devguide/runtime-permissions.html?trk=87c4c426-cddf-4799-a299-273337552ad8&sc_channel=el) |
| Grants: five DynamoDB actions (`GetItem`, `PutItem`, `UpdateItem`, `DeleteItem`, `Query`, the calls `strands-dynamodb-storage` makes) and `secretsmanager:GetSecretValue` on one secret. | [strands-dynamodb-storage](https://github.com/aws/strands-dynamodb-storage#provisioning-and-permissions) |
| CLI app client with `ALLOW_ADMIN_USER_PASSWORD_AUTH` only and OAuth off (`disable_o_auth`), the shape of the open-source track's ops client. | [Authentication flows](https://docs.aws.amazon.com/cognito/latest/developerguide/amazon-cognito-user-pools-authentication-flow-methods.html?trk=87c4c426-cddf-4799-a299-273337552ad8&sc_channel=el) |
| Reserved concurrency on the agent Lambda as a cost ceiling. | [Lambda reserved concurrency](https://docs.aws.amazon.com/lambda/latest/dg/configuration-concurrency.html?trk=87c4c426-cddf-4799-a299-273337552ad8&sc_channel=el) |
| CloudFront response headers: a custom policy, stricter than the managed `SecurityHeadersPolicy`. | [MDN frame-ancestors](https://developer.mozilla.org/en-US/docs/Web/HTTP/Reference/Headers/Content-Security-Policy/frame-ancestors) |
| Tools through one AgentCore Gateway (`Gateway`, `GatewayTarget.for_mcp_server`, `for_lambda`, `GatewayAuthorizer.using_cognito`, stable L2 in `aws-cdk-lib` 2.279); Lambda uses the Strands `auth` block, AgentCore a Box egress route because Box cannot sign a gateway host. | [MCP server targets](https://docs.aws.amazon.com/bedrock-agentcore/latest/devguide/gateway-target-MCPservers.html?trk=87c4c426-cddf-4799-a299-273337552ad8&sc_channel=el), [MCP transports, OAuth](https://strandsagents.com/docs/user-guide/sdk/tools/mcp-transports/?trk=87c4c426-cddf-4799-a299-273337552ad8&sc_channel=el), [Box network and credentials](https://strandsagents.com/docs/user-guide/box/guides/network-and-credentials/?trk=87c4c426-cddf-4799-a299-273337552ad8&sc_channel=el) |
| AgentCore entrypoint: `BedrockAgentCoreApp` with an async generator (SSE). Runtime construct: `aws_cdk.aws_bedrockagentcore.Runtime` (L2, `aws-cdk-lib` 2.279) with `from_code_asset` and `using_cognito`. | [Strands on AgentCore (Python)](https://strandsagents.com/docs/user-guide/sdk/deploy/deploy_to_bedrock_agentcore/python/?trk=87c4c426-cddf-4799-a299-273337552ad8&sc_channel=el) |

## What behaves in a way I may not expect?

| Behavior | Detail |
|----------|--------|
| AgentCore sessions | Each runtime session (header `X-Amzn-Bedrock-AgentCore-Runtime-Session-Id`) has its own workspace. The UI and `live_swap.py` send it, padded to 33 characters, so a conversation keeps its workspace. Without it the next request can land elsewhere; the conversation still continues because it lives in DynamoDB under the body's `session_id`. |
| Last model saved with the session | The runner stores it in `agent.state` (`01-agent/model_swap/runner.py`). Without it a new process cannot tell that the model changed, and `model_switched` is missing after a cold start. |
| Provider-keys placeholder | `ModelSwapBase` creates the secret with `REPLACE_ME` values and `set-provider-keys.py` writes the real ones. Why the placeholder stays: [`01-base`](./01-base/#why-is-it-built-this-way). |
| `programmatic_tool_caller` on AWS | `pydantic_monty` looks for its `monty` binary and, last, at `Path(__file__).parents[4]`, which raises `IndexError` under `/var/task`. The zips keep `bin/monty` and both stacks set `MONTY_BIN` to it. |
| Tool names differ by track | Through the AgentCore Gateway a tool is `gateway_<target>___<tool>`; on a laptop it is the pack name (`check_python_syntax`) or the agentgateway name. A skill must not hardcode a tool name. |
| Token validity | The Cognito app clients keep the default one hour for access and ID tokens. The UI uses the access token only. |

## Troubleshooting

| Symptom | Resolution |
|---------|------------|
| `build-lambda-zip.sh` fails on `01-agent/.venv/bin/python` | Run `uv sync --project 01-agent --extra dev --extra aws --extra server` from the repo root. |
| `get-token.py` fails with `AccessDeniedException` or `NotAuthorizedException` | The CLI client signs in with `AdminInitiateAuth`: the shell needs IAM credentials of the account with `cognito-idp:AdminInitiateAuth` on the pool. `NotAuthorizedException`: run `create-test-user.py`. |
| Every request returns 401 | The token is missing, expired (one hour) or an ID token. Run `get-token.py` again and send it as `Authorization: Bearer`. |
| The UI shows an old page or config | Run `deploy-ui.sh lambda` or `deploy-ui.sh agentcore` again; each publishes only its own site. |
| `cdk deploy` of `01-base` fails at the user pool with an SES error | The sender is not verified. Click the link SES emailed to `EMAIL_SENDER` and deploy again. |

Symptoms of a single stack are in the Troubleshooting section of its own README.

## FAQ

### Should I use the Lambda or the AgentCore version?

Use Lambda for short turns (under 25 s) behind a plain REST API. Use AgentCore for longer turns (the agent cancels at 270 s) and for builder mode, where the model can write and run code inside Box. Both serve the same contract, [docs/API.md](../docs/API.md).

### Why does Lambda not stream?

The Strands Lambda guide uses a buffered handler, and the REST API integration is buffered. The Lambda answer is one JSON document `{"events": [...]}`. AgentCore streams SSE (Server-Sent Events).

### Where does the conversation live, and how long?

In one DynamoDB table per compute stack, under the authenticated user's `sub`. Items expire 30 days after their last write ([memory](#how-does-memory-work)).

### How do I turn on the hosted sign-in for a CLI client?

The `CliClient` app client has no OAuth flow on purpose: the scripts need only `AdminInitiateAuth`. A command-line tool that should sign people in through the managed login page needs a client with the authorization code grant and PKCE (Proof Key for Code Exchange), a loopback redirect URL and no implicit grant. In `01-base/base_stack.py`, add a client instead of changing `CliClient`, and add its id to the AgentCore authorizer list in `03-agentcore/agentcore_stack.py`:

```python
pool.add_client(
    "CliLoginClient",
    generate_secret=False,
    auth_flows=cognito.AuthFlow(user=True),
    o_auth=cognito.OAuthSettings(
        flows=cognito.OAuthFlows(authorization_code_grant=True),
        scopes=[cognito.OAuthScope.OPENID, cognito.OAuthScope.COGNITO_ADMIN],
        callback_urls=["http://localhost:8765/callback"],
    ),
)
```

The tool opens the `/oauth2/authorize` URL with a `code_challenge`, listens on that loopback port for the code, and exchanges it at `/oauth2/token` with the `code_verifier`. See [app client settings](https://docs.aws.amazon.com/cognito/latest/developerguide/user-pool-settings-client-apps.html?trk=87c4c426-cddf-4799-a299-273337552ad8&sc_channel=el) and the [authorize endpoint](https://docs.aws.amazon.com/cognito/latest/developerguide/authorization-endpoint.html?trk=87c4c426-cddf-4799-a299-273337552ad8&sc_channel=el).

### Can I use another pack or another model?

Yes. Set `AGENT_PACK` or `AGENT_PACK_DIR` before building. Models come from the allowlist `models.json`; the Bedrock grants cover only the Bedrock models listed there.

---

## Security

See [Security](../README.md#security) in the root README.

---

## License

MIT-0. See [LICENSE](../LICENSE).
