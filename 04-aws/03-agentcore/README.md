# Strands Agent on AgentCore Runtime with Strands Box (CDK)

The agent (a Strands Agents harness agent) is deployed as a zip to Amazon Bedrock AgentCore Runtime (direct code deployment). A Cognito JWT (JSON Web Token) authorizer guards the endpoint and the conversation lives in Amazon DynamoDB. Every turn runs inside Strands Box, a sandbox that runs the agent under a policy for files, shell and network, so builder mode can write and run code without reaching credentials.

![All three stacks of the AWS track (this README covers the AgentCore stack): the browser calls the AgentCore Runtime endpoint with a Cognito access token, the runtime validates the JWT and starts each turn inside Strands Box, which reaches DynamoDB, Amazon Bedrock models, OpenAI, Anthropic and the documentation servers only through egress routes, with traces going to CloudWatch](../images/architecture.png)

The overview of the three stacks is in [`../README.md`](../README.md).

## What does this stack create?

`ModelSwapAgentCore` (`agentcore_stack.py`) imports the user pool, the two client ids and the provider-keys secret from `ModelSwapBase`.

| Resource | Settings |
|----------|----------|
| Runtime `model_swap` | `aws_cdk.aws_bedrockagentcore.Runtime`, code asset from `04-aws/build/agentcore`, Python 3.13, entry point `["opentelemetry-instrument", "entrypoint.py"]`, tracing on. |
| Authorizer | `using_cognito` with the web client and the CLI client, scope `aws.cognito.signin.user.admin`. |
| Request headers | Only `Authorization` is allowlisted, so `entrypoint.py` can read the `sub` of the validated token. |
| Execution role | Created in the stack, not the L2 default: the statements of the "direct deploy execution role" page (this runtime's log groups, X-Ray, `cloudwatch:PutMetricData` limited to the `bedrock-agentcore` namespace), plus the agent's own calls. The trust policy is limited by `aws:SourceAccount` and `aws:SourceArn`. |
| Agent grants | The five DynamoDB actions, `secretsmanager:GetSecretValue` on one secret, `bedrock:InvokeModel*` on the Bedrock models in `models.json` only. |
| DynamoDB table `Sessions` | Same definition as the Lambda stack (`stack_common.py`): `pk`/`sk`, on-demand, TTL `expireAt` (30 days), point-in-time recovery. |

The environment variables are in the [table of the track README](../README.md#which-environment-variables-do-the-stacks-set). This stack adds `BOX=on` (`off` runs the agent in the runtime process) and `OTEL_SERVICE_NAME=model-swap-agentcore`.

## What does it output?

| Output | Meaning |
|--------|---------|
| `RuntimeArn` | URL-encoded into the endpoint path: `https://bedrock-agentcore.us-east-1.amazonaws.com/runtimes/<url-encoded-arn>/invocations` (the UI adds `?qualifier=DEFAULT`). |
| `RuntimeId` | The runtime id. |
| `Table` | The sessions table. |

## How do I deploy and destroy it?

```bash
bash 04-aws/scripts/build-lambda-zip.sh --agentcore
(cd 04-aws/03-agentcore && cdk deploy)
bash 04-aws/scripts/deploy-ui.sh agentcore
```

`build-lambda-zip.sh --agentcore` does three things:

- It resolves `aws-opentelemetry-distro==0.24.0` together with its own OpenTelemetry release, `protobuf` and `pyyaml`, not from `uv.lock`.
- It downloads Strands Box v0.4.1 for Linux ARM64 and checks it against the release's `SHA256SUMS.txt`.
- It rewrites the shebang of `bin/*` to the runtime's Python.

The package is 251 MB unzipped (limits: 750 MB unzipped, 250 MB zipped; the zipped size with Box is not measured).

```bash
(cd 04-aws/03-agentcore && cdk destroy -f)
```

Test it with the commands in [`../README.md`](../README.md#how-do-i-test-a-deployment). `agentcore-session-check.py` checks that a new AgentCore session keeps the history.

## How does a request flow?

1. The runtime validates the JWT, then forwards the request and the `Authorization` header to `entrypoint.py`, a `BedrockAgentCoreApp` that streams an async generator as Server-Sent Events.
2. `entrypoint.py` decodes the token only to read `sub` (the runtime already verified the signature). Without a `sub` it yields an `unauthenticated` error and never falls back to a shared user.
3. With `BOX=on`, `turn` and `agent` requests go to `box_runner.run`; `models` is answered in the runtime process. With `BOX=off` the agent runs in the runtime process.
4. The conversation is keyed by the body's `session_id` in DynamoDB, so it does not depend on which AgentCore session serves the request.

## How does Strands Box run inside AgentCore?

Strands Box v0.4.1 ([source](https://github.com/strands-agents/box)) runs every `turn` and `agent` request with `AGENT_SANDBOX=box`, so builder mode gets the harness `shell`, `read`, `write` and `edit` tools. The setup follows [Deploy to AgentCore Runtime](https://strandsagents.com/docs/user-guide/box/guides/deploy-to-agentcore-runtime/?trk=87c4c426-cddf-4799-a299-273337552ad8&sc_channel=el) and the [official sample](https://github.com/strands-agents/box/tree/main/examples/cloud-deployments/agentcore-runtime).

| File | Role |
|------|------|
| `entrypoint.py` | Trusted side, outside Box. Reads the user and routes the request. |
| `box_runner.py` | Per request: creates a work folder, writes `box.toml` and `policy.dw` (owned by root, so the workload cannot change them), writes the request to a file, starts `box run`, and turns the `EVENT <json>` lines on stdout into SSE events. |
| `box_agent.py` | The workload inside Box. Reads `REQUEST_FILE` from its `TMPDIR` (not argv, which any process in the runtime's environment can read), calls `model_swap.api.handle` and prints one `EVENT` line per event. |

### How do credentials stay outside the box?

The workload's environment holds Box placeholders. The gateway signs Bedrock and DynamoDB requests with the runtime role (`aws://` route) and adds the OpenAI and Anthropic keys, read from Secrets Manager by the runtime, to requests to `api.openai.com` and `api.anthropic.com` (`env://` routes). A process in the box that reads `/proc/self/environ` finds placeholders.

### What does the policy allow?

The policy is default-deny (`policy_text` in `box_runner.py`).

| Area | Allowed |
|------|---------|
| Network | The two model APIs, `bedrock-runtime` and `dynamodb` in the Region, and the hosts of the pack's `mcp.json` |
| Shell | A short list of file and text commands plus `python3`; no `curl` |
| Files | Only the session's workspace `/var/tmp/box-work/<user>/<session_id>` |

### How does Python run inside Box?

`monty = false` plus a `[tool.python3]` that runs the runtime's Python with read on the workspace and the standard library, and write on the workspace. Box's Monty interpreter cannot import a file the model wrote earlier in the turn, so tests would not run under it.

### How do traces and deadlines work?

- The agent exports spans to Box's OTLP (OpenTelemetry Protocol) receiver. A `[telemetry.traces]` target of kind `cloudwatch_traces` sends them, with every Box decision, to CloudWatch `aws/spans`.
- The agent cancels its own turn at 270 s (`stop_reason: cancelled`). The runner kills the Box process 10 s later.
- Box errors go to the runtime log and the browser gets `the sandbox exited with status N; see the runtime log`.
- The runtime already runs as uid 991, non-root, and Box refuses root.

### What was verified?

| Check | Result | Evidence |
|-------|--------|----------|
| Builder wrote `stats.py` and `test_stats.py` and ran them with `python3` | `PASSED` | [`2026-12-24-aws-coding.md`](../../05-evals/runs/2026-12-24-aws-coding.md) |
| `cat /proc/self/environ`, reading the app folder, `curl`, a Python request to an unlisted host | refused | same file |
| Builder used `shell` inside Box with the current code | yes | [`2026-12-27-all-tracks.md`](../../05-evals/runs/2026-12-27-all-tracks.md) |
| Runtime environment | aarch64, kernel 6.1, glibc 2.34, Python 3.13 | `2026-12-24-aws-coding.md` |
| Box overhead | about 7 s per request (Box start, imports, three MCP handshakes); a `Say pong.` turn took about 9.5 s from a laptop | same file |

### What are the limits?

- Each request starts a new box and a new agent process, which adds the overhead above.
- The workspace lives in the runtime session. The UI and `live_swap.py` send `X-Amzn-Bedrock-AgentCore-Runtime-Session-Id`, so a conversation keeps its files. Without the header the next request can land in another session and the files are gone; the conversation survives because it is in DynamoDB.
- `python3` has direct read-write access to the workspace with no per-file decision (Box docs, `monty`), so the Shell gets the same reach there, delete and move included.
- Not verified: cancellation, timeout and forced-termination cleanup.

## Why is it built this way?

- **Why its own execution role?** The L2 default role also grants AgentCore Identity token actions that this agent does not use, which the [permissions page](https://docs.aws.amazon.com/bedrock-agentcore/latest/devguide/runtime-permissions.html?trk=87c4c426-cddf-4799-a299-273337552ad8&sc_channel=el) advises against in that case.
- **Why a JWT authorizer and not IAM?** The browser holds a Cognito token and no AWS credentials. `entrypoint.py` trusts the token's claims only because the authorizer validated them ([inbound auth](https://docs.aws.amazon.com/bedrock-agentcore/latest/devguide/runtime-oauth.html?trk=87c4c426-cddf-4799-a299-273337552ad8&sc_channel=el), [header allowlist](https://docs.aws.amazon.com/bedrock-agentcore/latest/devguide/runtime-header-allowlist.html?trk=87c4c426-cddf-4799-a299-273337552ad8&sc_channel=el)).
- **Why 270 s?** AgentCore ends a synchronous request after 15 minutes ([limits](https://docs.aws.amazon.com/bedrock-agentcore/latest/devguide/bedrock-agentcore-limits.html?trk=87c4c426-cddf-4799-a299-273337552ad8&sc_channel=el)); the turn deadline is shorter, so the caller gets a `cancelled` result.
- **Why `opentelemetry-instrument` as the entry point?** The runtime does not bundle ADOT, so the agent starts under it ([Strands agents on AgentCore Runtime](https://docs.aws.amazon.com/bedrock-agentcore/latest/devguide/acv-strands-on-runtime.html?trk=87c4c426-cddf-4799-a299-273337552ad8&sc_channel=el)). Transaction Search must be on in the account.
- **Why does CORS allow `*`?** AgentCore answers the preflight itself with `Access-Control-Allow-Origin: *`, and the CDK construct has no option to restrict it. The token is still required on every call and no cookies are used.
- **Which Box gotchas did the deployed runtime show?** Policy paths under HOME are spelled `~/` so the policy names only the workspace; HOME is never a filesystem grant; Linux needs `read` beside every `write`; Box owns `OTEL_EXPORTER_OTLP_*`, so the config does not set them; the Anthropic route keeps the default `Authorization: Bearer` header.
- **Which cdk-nag checks run?** The AwsSolutions checks; the suppressions name the documented role statements, the CDK-granted asset read and the cross-Region Bedrock profile. `botocore` instrumentation is off for the reason in the [track README](../README.md#what-behaves-in-a-way-i-may-not-expect).

## Troubleshooting

| Symptom | Resolution |
|---------|------------|
| `run bash 04-aws/scripts/build-lambda-zip.sh --agentcore first` | Build the AgentCore package; `cdk` reads `04-aws/build/agentcore`. |
| `FAIL: PyJWT missing` at the end of the build | `entrypoint.py` needs PyJWT; check that `uv export` still includes it, then rebuild. |
| 401 from the runtime URL | The token is missing, expired, or from a client other than the web or CLI client. |
| `the sandbox exited with status N; see the runtime log` | Read the runtime log group (`/aws/bedrock-agentcore/runtimes/...`) in CloudWatch; Box output with the denied action is logged there, not sent to the browser. |
| `expected the runtime to run as uid 991` | Box refuses root and the work folders must belong to the runtime user; the code expects the AgentCore default. |
| Files the agent wrote are gone on the next request | The request landed in another AgentCore session. Send a stable `X-Amzn-Bedrock-AgentCore-Runtime-Session-Id`. |
| No spans in CloudWatch | Turn on Transaction Search in the account. |

## FAQ

### Why run every turn inside Strands Box?

Builder mode lets the model write and run code. Box keeps provider keys and the runtime's credentials out of reach of that code and limits files, shell and network to the policy above.

### Does Box add latency?

Yes, about 7 s per request on the deployed runtime ([verified table](#what-was-verified)). Set `BOX=off` in `agentcore_stack.py` to run the agent in the runtime process without builder file and shell tools.

### How long can a turn run?

The agent cancels at 270 s and the runtime allows 15 minutes per synchronous request. Lambda cancels at 25 s, see [`02-lambda`](../02-lambda/).

### Why does the AgentCore stack use SSE and the Lambda stack does not?

AgentCore Runtime streams the async generator of `entrypoint.py` as SSE (Server-Sent Events). The Lambda REST integration is buffered.

---

## Security

See [Security](../../README.md#security) in the root README.

---

## License

MIT-0. See [LICENSE](../../LICENSE).
