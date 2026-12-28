# Strands Agent on AWS Lambda: REST API with a Cognito Authorizer

The agent (a Strands Agents harness agent) switches model mid-conversation. This stack packages it as one zip for AWS Lambda behind an Amazon API Gateway REST API. The Cognito authorizer validates the token, Lambda answers one JSON document per turn, and Amazon DynamoDB holds the history so a cold start keeps the context.

![All three stacks of the AWS track (this README covers the Lambda stack): the browser calls an API Gateway REST API with a Cognito authorizer, which invokes the Lambda function running handler.py and the agent; the function reads provider keys from Secrets Manager, stores sessions and memory in DynamoDB, calls OpenAI, Anthropic and Amazon Bedrock models and sends traces to CloudWatch](../images/architecture.png)

The overview of the three stacks is in [`../README.md`](../README.md).

## What does this stack create?

`ModelSwapLambda` (`lambda_stack.py`) imports the user pool, the UI URL and the provider-keys secret from `ModelSwapBase`.

| Resource | Settings |
|----------|----------|
| Lambda function `Agent` | Python 3.13, arm64, zip from `04-aws/build/lambda`, handler `handler.handler`, 1024 MB, timeout 29 s, one week of logs, the ADOT layer from `OTEL_LAYER_ARN`. |
| REST API `model-swap` | Regional, stage `v1`, throttling 5 requests per second with burst 10, ERROR execution logging, JSON access logs (one week), CORS for the CloudFront origin only. |
| Routes | `POST /invocations` and `GET /ping`, both with the Cognito authorizer and the scope `aws.cognito.signin.user.admin`. |
| Gateway responses | Default 4XX and 5XX carry `Access-Control-Allow-Origin` for the UI origin, so the browser can read 401, 403 and 429. |
| DynamoDB table `Sessions` | String `pk` and `sk`, on-demand billing, TTL on `expireAt` (30 days), point-in-time recovery, `DESTROY`. |
| Log group `/model-swap/lambda/spans` | One week; receives the OpenTelemetry spans. |
| Function role | The five DynamoDB actions on the table, `secretsmanager:GetSecretValue` on one secret, `bedrock:InvokeModel*` on the Bedrock models in `models.json` only, `xray:PutTraceSegments`, log writes to the spans group. |

The function has no Function URL. Its only invoke permission comes from the API Gateway integration.

## What does it output?

| Output | Meaning |
|--------|---------|
| `ApiUrl` | Base URL of the stage; exported as `ModelSwapLambda-ApiUrl`. Call `<ApiUrl>/invocations`. |
| `FunctionName` | Used by `cold-start-check.py`. |
| `Table` | The sessions table. |
| `SpansLogGroup`, `FunctionLogGroup` | Where traces and function logs go; pass them to `check-logs.py`. |

## How do I deploy and destroy it?

Build the zip, give the ADOT layer ARN, deploy, then publish the UI against this API:

```bash
bash 04-aws/scripts/build-lambda-zip.sh
export OTEL_LAYER_ARN=<adot-python-layer-arn>
(cd 04-aws/02-lambda && cdk deploy)
bash 04-aws/scripts/deploy-ui.sh lambda
```

`OTEL_LAYER_ARN` is the ARN of the AWS Distro for OpenTelemetry (ADOT) Python layer for your Region. It is given at deploy time and never stored in the repo. Take it from the "layer ARNs" table in [Send AI agent telemetry to CloudWatch](https://docs.aws.amazon.com/AmazonCloudWatch/latest/monitoring/omni-send-ai-agent-telemetry.html?trk=87c4c426-cddf-4799-a299-273337552ad8&sc_channel=el). `lambda_stack.py` reads it when the app loads, so `cdk synth` and `cdk destroy` need it too.

```bash
(cd 04-aws/02-lambda && cdk destroy -f)
```

Test it with the commands in [`../README.md`](../README.md#how-do-i-test-a-deployment). The live checks are listed in [`../README.md`](../README.md#what-was-verified-live).

## How does a request flow?

1. API Gateway validates the Cognito access token and its scope, then invokes the function with the Lambda proxy event.
2. `handler.py` answers `GET /ping` with `{"status": "healthy"}`. For `POST /invocations` it takes the user from the `sub` claim in `requestContext.authorizer.claims`, rejects a body over 16 KB (413) or invalid JSON (422), and runs `model_swap.api.handle(body, user_id)`.
3. It collects every event and returns `{"events": [...]}` with status 200. The body cannot choose the user. A missing `sub` returns 401 instead of a shared user.
4. One event loop lives as long as the execution environment, because the cached agent keeps HTTP clients tied to the loop that created them.

## Why is it built this way?

- **Why a plain handler and no streaming?** The [Strands Lambda guide](https://strandsagents.com/docs/user-guide/sdk/deploy/deploy_to_aws_lambda/?trk=87c4c426-cddf-4799-a299-273337552ad8&sc_channel=el) uses `def handler(event, context)` and does not stream. The REST integration is buffered.
- **Why 29 s and 25 s?** A REST API integration times out at 29 s ([quotas](https://docs.aws.amazon.com/apigateway/latest/developerguide/limits.html?trk=87c4c426-cddf-4799-a299-273337552ad8&sc_channel=el)), and the function timeout is set to the same value. `TURN_DEADLINE_SECONDS=25` makes the agent end its own turn as `cancelled` first, so the caller gets `200` with the events so far and no 504. This cancel path is not verified live. For longer turns use the [AgentCore stack](../03-agentcore/).
- **Why does the layer provide OpenTelemetry?** The zip ships no `opentelemetry*` package, because a second copy in `/var/task` shadows the layer's and breaks the distro at import. Traces use `AWS_LAMBDA_EXEC_WRAPPER=/opt/otel-instrument` and the X-Ray OTLP (OpenTelemetry Protocol) endpoint with a custom log group header, as in the AWS page above. No account-wide setting changes.
- **Why is botocore instrumentation off?** Its spans carry the role's temporary access key id; see [Credentials in spans](../README.md#what-behaves-in-a-way-i-may-not-expect).
- **Why is Python 3.13 pinned?** `pyproject.toml` requires it and the zip's wheels are built for it. A newer runtime needs a new build.
- **Why `cloud_watch_role=True`?** The stage's ERROR logging needs an API Gateway CloudWatch role. CDK sets it in the account-wide API Gateway settings, which every API in the account in this Region uses. To avoid that, reuse an existing account role and remove the option. What `cdk destroy` does to that setting is not verified.
- **Which cdk-nag checks run?** The AwsSolutions checks. Each suppression in the code has a reason: scoped wildcards for log streams, X-Ray and cross-Region Bedrock profiles; no WAF; OPTIONS without a token; pinned runtime.

## Which environment variables does the function set?

The variables shared with the AgentCore stack are in the [table of the track README](../README.md#which-environment-variables-do-the-stacks-set). These are specific to this function:

| Variable | Value | Meaning |
|----------|-------|---------|
| `ALLOWED_ORIGIN` | the UI URL | CORS origin of the API |
| `AGENT_PACK_DIR` | `/var/task/pack` | Where the zip holds the pack |
| `AWS_LAMBDA_EXEC_WRAPPER` | `/opt/otel-instrument` | The layer's wrapper that instruments `handler.py` |
| `OTEL_SERVICE_NAME` | `model-swap-lambda` | Service name in traces |
| `OTEL_EXPORTER_OTLP_TRACES_ENDPOINT` | X-Ray OTLP endpoint of the Region | Where spans go; the log group comes in `OTEL_EXPORTER_OTLP_TRACES_HEADERS` |

## Troubleshooting

| Symptom | Resolution |
|---------|------------|
| `set OTEL_LAYER_ARN ...` when running `cdk` | Export the ADOT Python layer ARN for your Region, also before `cdk destroy`. |
| `run bash 04-aws/scripts/build-lambda-zip.sh first` | Build the Lambda package; `cdk` reads `04-aws/build/lambda`. |
| 401 with a valid-looking token | The authorizer needs the access token (scope `aws.cognito.signin.user.admin`), not the ID token. |
| `stop_reason: "cancelled"` in the answer | The turn passed 25 s. Use the AgentCore stack for long turns. |
| 413 or 422 from `/invocations` | The body is over 16 KB or not JSON. |
| Import errors about OpenTelemetry at start | A copy of `opentelemetry*` got into the zip. Rebuild with `build-lambda-zip.sh`, which removes them. |

## FAQ

### Why does the Lambda stack not stream the answer?

The Strands Lambda guide uses a buffered handler, and the REST API integration is buffered. Each turn returns one JSON document, `{"events": [...]}`. Use the [AgentCore stack](../03-agentcore/) for streaming SSE (Server-Sent Events).

### Can the agent run code on this stack?

Builder mode with file and shell tools runs only inside Strands Box (a sandbox that runs the agent under a policy for files, shell and network), which this stack does not use. Here the model gets the pack's tools and a Monty interpreter (Python in a sandbox with no filesystem or network). See [`../../docs/ARCHITECTURE.md`](../../docs/ARCHITECTURE.md).

### How do I switch the pack or the model list?

Set `AGENT_PACK` or `AGENT_PACK_DIR` before `build-lambda-zip.sh`. Models come from the allowlist `models.json`, and the Bedrock grants cover only the Bedrock models listed there.

### Where does a conversation live?

In the DynamoDB `Sessions` table under the user's `sub`. A cold start or a new execution environment reads it back; `cold-start-check.py` checks that.

---

## Security

See [Security](../../README.md#security) in the root README.

---

## License

MIT-0. See [LICENSE](../../LICENSE).
