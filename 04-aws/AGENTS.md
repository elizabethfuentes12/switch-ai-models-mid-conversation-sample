# AGENTS.md (04-aws)

Four CDK (Python) apps that deploy the agent to AWS in us-east-1: `01-base` (Cognito with email one-time code sign-in through SES, two UI sites of S3 + CloudFront, secrets),
`04-gateway` (AgentCore Gateway: the agent's only source of tools), `02-lambda` (API Gateway REST + Lambda),
`03-agentcore` (AgentCore Runtime + Strands Box). `04` imports exports of `01`; `02` and `03` import those of `01` and `04`: deploy `01`, `04`,
then `02`/`03`; destroy in reverse. Commands and decisions with doc links: `README.md` and one README per stack.

```mermaid
flowchart LR
  user["Browser or script"] -->|"UI: one site per stack"| cf["2 x CloudFront + S3 (01-base)"]
  user -->|"sign in"| cog["Cognito (01-base)"]
  user -->|"POST /invocations, access token"| apigw["API Gateway REST + Cognito authorizer"]
  apigw --> lam["Lambda handler.py"] --> agent["model_swap.api.handle"]
  user -->|"POST /invocations, access token"| rt["AgentCore Runtime, JWT authorizer"]
  rt --> ep["entrypoint.py"] --> runner["box_runner.py"] --> box["Strands Box"] --> bagent["box_agent.py"] --> agent
  agent --> ddb[("DynamoDB sessions + memory")]
  agent --> bedrock["Amazon Bedrock"]
  agent --> sm["Secrets Manager"]
  agent --> cw["CloudWatch"]
  agent -->|"MCP, Cognito client-credentials token"| gw["AgentCore Gateway (04-gateway)"]
  gw --> mcps["AWS Knowledge, DeepWiki, Context7"]
  gw --> tool["Lambda: check_python_syntax"]
  agent -.-> ext["OpenAI, Anthropic (outside AWS)"]
```

## Commands

```bash
uv sync --project 01-agent --extra dev --extra aws --extra server        # repo root: build-lambda-zip.sh uses 01-agent/.venv
uv venv --python 3.13 04-aws/.venv && uv pip install --python 04-aws/.venv/bin/python -r 04-aws/requirements.txt
export AWS_PROFILE=<your-profile> AWS_REGION=us-east-1 OTEL_LAYER_ARN=<adot-python-layer-arn>
export EMAIL_SENDER=<ses-sender>                       # every cdk command in 01-base needs it
bash 04-aws/scripts/build-lambda-zip.sh [--agentcore]  # zip folder in 04-aws/build/ (gitignored); needed before cdk in 02/03
(cd 04-aws/<folder> && cdk synth)                      # cdk-nag AwsSolutions runs here
```

- Deploy order: `01-base` (new account: `cdk deploy -c sesOnly=true` first, click the SES link; an identity already in the account: `-c sesIdentity=existing`), `set-provider-keys.py`, `create-test-user.py`, `users.sh add <email>`, `04-gateway`, build, `02-lambda`, build `--agentcore`, `03-agentcore`, `deploy-ui.sh lambda`, `deploy-ui.sh agentcore` (each publishes its own site; nothing to switch).
- Destroy order: `03-agentcore`, `02-lambda`, `04-gateway`, `01-base` (`cdk destroy -f` in each folder).
- Gateway checks: `01-agent/.venv/bin/python 04-aws/scripts/check-gateway.py` (targets, auth, two tool calls) and `scripts/gateway-turns.py <URL> [model]` (MCP tool, Lambda target, `programmatic_tool_caller` through a deployment). Both need the Strands venv, not `04-aws/.venv`.
- `OTEL_LAYER_ARN` is required by every `cdk` command in `02-lambda`, `destroy` included (`lambda_stack.py` exits without it). Take it from the AWS page linked in `lambda_stack.py`.
- Offline tests: `(cd 01-agent && .venv/bin/pytest)` from the repo root, and `04-aws/.venv/bin/python 04-aws/scripts/check-synth.py` (synthesizes 01, 02 and 03 with placeholders, no AWS call, no build: AgentCore role without Identity token actions or duplicates, CLI client without OAuth, agent Lambda with reserved concurrency); live checks (`scripts/cold-start-check.py`, `agentcore-session-check.py`, `check-logs.py`, `../01-agent/tests/live_swap.py --url`) call real AWS and models.

## Key files

- `stack_common.py`: what both compute stacks share (sessions table with TTL `expireAt`, five DynamoDB actions, `GetSecretValue` only, Bedrock model ARNs).
- `02-lambda/handler.py`: plain `def handler(event, context)`, answers `{"events": [...]}`; no streaming.
- `03-agentcore/entrypoint.py` (trusted side), `box_runner.py` (writes `box.toml` + `policy.dw` per request, starts Box), `box_agent.py` (workload inside Box).
- `scripts/_stack.py` reads stack outputs; the scripts use it instead of hard-coded names. UI outputs are `LambdaUi*` and `AgentCoreUi*` (`Url`, `BucketName`, `DistributionId`).
- `scripts/users.sh add|delete <email>`: people in the pool, no password. `create-test-user.py` and `get-token.py`: the scripted test user (password, `AdminInitiateAuth` on `CliClient`, so they need IAM credentials).
- `04-gateway/gateway_stack.py`: Gateway, three MCP-server targets (`MCP_TARGETS`), Lambda target `codecheck` (`tool/handler.py` + the pack's `tools/_syntax.py`, copied to `build/gateway-tool` at synth), Cognito resource server + machine client on the base pool, client secret. Add a tool or server: `04-gateway/README.md`.
- `gateway/mcp.lambda.json` (Strands `auth` block) and `gateway/mcp.agentcore.json` (`Bearer ${GATEWAY_TOKEN}`, a Box placeholder): the agent's servers file, copied into the zips as `mcp.gateway.json`. Both keep the same `tool_filters.allowed` list; a new target needs a line in both.

## Environment

Both stacks set `SESSION_STORE=dynamodb`, `MEMORY_STORE=dynamodb`, `MEMORY_EXTRACTOR_MODEL`, `STATE_DYNAMODB_TABLE`,
`STATE_TTL_DAYS=30`, `PROVIDER_KEYS_SECRET`, `BEDROCK_ENABLED=true`, `OTEL_PYTHON_DISABLED_INSTRUMENTATIONS=botocore`.
`TURN_DEADLINE_SECONDS` is 25 on Lambda (the REST integration times out at 29 s) and 270 on AgentCore. Lambda adds `ALLOWED_ORIGIN`, `AGENT_PACK_DIR`; AgentCore adds `BOX=on|off`.
Gateway: both set `MCP_GATEWAY_URL`, `GATEWAY_SECRET`, `GATEWAY_SCOPE`. Lambda adds `AGENT_PACK_TOOLS=off`, `AGENT_MCP_CONFIG=/var/task/mcp.gateway.json`, `GATEWAY_ISSUER`, `MONTY_BIN`; `handler.py` loads `GATEWAY_CLIENT_ID`/`GATEWAY_CLIENT_SECRET` from the secret. AgentCore adds `GATEWAY_TOKEN_ENDPOINT`; `box_runner.py` puts `AGENT_PACK_TOOLS`, `AGENT_MCP_CONFIG`, `MCP_GATEWAY_URL`, `MONTY_BIN` in the box env and the token in an `[egress.gateway]` route.

## Gotchas

- The Lambda zip ships no `opentelemetry*` (the ADOT layer provides it). The AgentCore zip needs `bin/opentelemetry-instrument` and takes OpenTelemetry, `protobuf` and `pyyaml` from `aws-opentelemetry-distro`, not from `uv.lock`.
- botocore OpenTelemetry instrumentation stays off: it puts the role's temporary access key id in spans.
- Sign-in matches `03-open-source/opentofu/auth.tf`: Essentials, `EMAIL_OTP` + `PASSWORD` first factors (`PASSWORD` only for the scripted user), managed login v2, SES, no MFA, admin-created users. The pool signs in by username (the email is the username): `username_attributes=email` would replace the pool, which holds the users.
- The SES identity is created by `01-base` unless `-c sesIdentity=existing`; the OpenTofu track's identity can be shared that way. Creating the pool needs the identity verified.
- The two UI sites live in `01-base`, not in the compute stacks, because the web client's callback and logout URLs list both. Removing a site's export while a stack imports it fails: change the importer first.
- The `REPLACE_ME` placeholder of the provider-keys secret stays: changing the generator regenerates the secret and wipes the keys.
- `cloud_watch_role=True` on the REST API changes an account-wide API Gateway setting.
- AgentCore answers CORS preflight with `*`; the CDK construct cannot restrict it.
- The AgentCore runtime has its own execution role (the "direct deploy execution role" statements, trust policy with `aws:SourceAccount` and `aws:SourceArn`); the CloudFront headers policy is custom: the pages' CSP plus `frame-ancestors 'none'`, kept equal to `local.page_csp` in `03-open-source/opentofu/web.tf` and the pages' `<meta>` CSP (change all three together).
- The `Runtime` construct adds its own logs, X-Ray, metrics and `GetWorkloadAccessToken*` statements to any execution role. `agentcore_stack.py` binds the code asset early (`bind` is idempotent, so the S3 read grant is in the document) and overrides the policy without the statements whose Sid is in `CONSTRUCT_SIDS`. A grant added after that override is lost: add role statements before it.
- `CliClient` has `ALLOW_ADMIN_USER_PASSWORD_AUTH` only and `disable_o_auth=True`. Without `o_auth`, CDK enables the code and implicit grants with an `https://example.com` callback. A CLI that needs managed login gets a separate client (README, "How do I turn on the hosted sign-in for a CLI client?").
- The agent Lambda has reserved concurrency 5 (`RESERVED_CONCURRENCY`), a cost ceiling taken from the account's unreserved pool.
- Box on the AgentCore runtime:
  - policy paths under HOME are spelled `~/`, so the policy names only the workspace; HOME is never a filesystem grant;
  - Linux needs `read` beside every `write`;
  - Box owns `OTEL_EXPORTER_OTLP_*`: do not set them in `env`;
  - the Anthropic route keeps the default `Authorization: Bearer` header;
  - `monty = false` plus `[tool.python3]` for real Python;
  - the runtime runs as uid 991 and Box refuses root.
- Gateway tool names are `gateway_<target>___<tool>` (Strands prefix + gateway `___`). Target names: letters and digits only, or `programmatic_tool_caller` cannot call them. `live_swap.py` matches `check_python_syntax` by suffix for that reason.
- Box cannot SigV4-sign an AgentCore gateway host, so gateway inbound auth is a Cognito JWT, never IAM. The client secret stays outside the box; `mcp_hosts()` reads `mcp.gateway.json` when present, expands `${VAR}` and raises on an unset one.
- `programmatic_tool_caller` needs `bin/monty` in both zips and `MONTY_BIN`: `pydantic_monty`'s fallback lookup (`Path(__file__).parents[4]`) raises `IndexError` under `/var/task`. In Box the binary also needs an `exec` grant (`shared_objects()`).
- The gateway's MCP-server targets list tools at create/update time; an upstream server that adds tools needs `SynchronizeGatewayTargets` or a target update.
- The build resolves the pack through `model_swap.agent.pack_dir()` (`AGENT_PACK_DIR`, else `packs/$AGENT_PACK`).
- Docs: each stack README opens with `../images/architecture.png` (source `../images/architecture.drawio`, generated by `images/diagrams.py` at the repo root). A changed output, variable, grant or command changes the matching README line.

## Boundaries

- Always: keep cdk-nag AwsSolutions on every app with a reason on each suppression; adapters call only `model_swap.api.handle`; use `AWS_PROFILE` and placeholders in docs.
- Ask first: `cdk deploy` or `destroy`, anything that changes the Cognito user pool (including the gateway's resource server and client; check `cdk diff` for a replacement), IAM or the CloudFront headers, adding a dependency to the zips.
- Never: create or change a resource outside CDK (the gateway secret, client and targets come from `04-gateway`); put the gateway client secret in a servers file, an environment block or the box.
- Never: write an account id, ARN, key or password in the repo (including `OTEL_LAYER_ARN`); change the `REPLACE_ME` generator; put FastAPI or Docker in this track; switch the runtime to IAM inbound auth without changing how `entrypoint.py` reads the user; set `AGENT_SANDBOX=box` outside Box.

## State

- Deployed to us-east-1 with the current code, gateway included, and checked on 2026-12-28: `check-synth.py` green, the deployed AgentCore role without `GetWorkloadAccessToken*` or duplicated statements, `CliClient` without OAuth flows and `get-token.py` returning a token, reserved concurrency 5 on the agent Lambda, both UI sites sending CSP `frame-ancestors 'none'`, HSTS, `X-Frame-Options`, `nosniff` and `no-referrer` with no CSP error in headless Chrome, 401 without a token on both stacks and on the gateway, 403 with a user token on the gateway, `live_swap.py --url` green on both with OpenAI, Anthropic, Nova 2 Lite and gpt-oss-120b, `gateway-turns.py` green on both, `check-logs.py` 0 hits. History across a Lambda cold start and a new AgentCore session, and `shell` inside Box, were last checked on 2026-12-27.
- Not verified: the Lambda `auth` block refreshing an expired token in a warm environment (tokens last one hour), the emailed code arriving and being accepted in a browser, a fresh-account first deploy (`sesOnly`), the 25 s cancel on Lambda, Box cancellation and cleanup, DynamoDB memory on AWS, what `cdk destroy` does to the account-wide API Gateway CloudWatch role.
