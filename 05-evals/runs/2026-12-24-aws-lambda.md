# AWS Lambda version: real run, 2026-12-24

Target: `ModelSwapLambda` (API Gateway REST API, Regional, Cognito authorizer, Lambda Python 3.13 arm64,
DynamoDB sessions, Secrets Manager keys, AWS OpenTelemetry layer). Region us-east-1, account 2226****7169.

## Gate

| Check | Result |
|---|---|
| `cdk synth` with cdk-nag AwsSolutions | clean; each suppression has a reason in `lambda_stack.py` |
| Call without token | `401` (also `401` with a bad token) |
| `live_swap.py --url <api>` with openai/gpt-6-luna, anthropic/claude-haiku-5-5, bedrock/us.amazon.nova-2-lite-v1:0, bedrock/openai.gpt-oss-120b-1:0 | `OK: context survived every model switch` in toolbox, builder and sdk |
| History survives a new execution environment (`04-aws/scripts/cold-start-check.py`) | codeword returned by a Bedrock model on a fresh Lambda environment; `metrics.messages` = 4, read back from DynamoDB |
| Credentials in logs (`04-aws/scripts/check-logs.py`, function log group and spans log group, this run) | 318 events, 0 hits (provider key literals, key shapes, JWTs, bearer text) |
| Traces | `gen_ai.request.model` present for `gpt-6-luna`, `claude-haiku-5-5`, `us.amazon.nova-2-lite-v1:0`, `openai.gpt-oss-120b-1:0` in log group `/model-swap/lambda/spans` |
| Package | `04-aws/build/lambda`: 154 MB unzipped, no `fastapi`, no `uvicorn` |
| Real browser (Chrome, Cognito hosted sign-in, 3 models) | `04-aws/screenshots/lambda-ui-conversation.png` |

## Per-turn numbers (live_swap, 6 decimals)

| Mode | Turn | Model | Latency | Cost USD |
|---|---|---|---|---|
| toolbox | 1 | openai/gpt-6-luna | 1649 ms | 0.000217 |
| toolbox | 2 | anthropic/claude-haiku-5-5 | 1696 ms | 0.000219 |
| toolbox | 3 | bedrock/us.amazon.nova-2-lite-v1:0 | 789 ms | 0.001613 |
| toolbox | 4 | bedrock/openai.gpt-oss-120b-1:0 | 439 ms | 0.000287 |
| builder | 1 | openai/gpt-6-luna (loads a skill) | 15012 ms | 0.001219 |
| builder | 2 | anthropic/claude-haiku-5-5 | 3617 ms | 0.000874 |
| builder | 3 | bedrock/us.amazon.nova-2-lite-v1:0 | 1087 ms | 0.002210 |
| builder | 4 | bedrock/openai.gpt-oss-120b-1:0 | 707 ms | 0.000443 |
| sdk | 1 | openai/gpt-6-luna | 962 ms | 0.000119 |
| sdk | 2 | anthropic/claude-haiku-5-5 | 1402 ms | 0.000291 |
| sdk | 3 | bedrock/us.amazon.nova-2-lite-v1:0 | 747 ms | 0.001130 |
| sdk | 4 | bedrock/openai.gpt-oss-120b-1:0 | 410 ms | 0.000147 |

Slowest turn 15 s, under API Gateway's 29 s integration timeout. A cold start adds about 5 to 8 s.

## Findings

- The AWS OpenTelemetry layer ships OpenTelemetry 1.45.2. Packages in the function zip shadow the layer's,
  and the distro then fails at import ("package version mismatch", `ImportError`). The build script ships
  no `opentelemetry*` package for Lambda; the layer provides them.
- The layer samples with the parent's decision; API Gateway sends no trace header, so spans were dropped
  until `OTEL_TRACES_SAMPLER=always_on` was set.
- The layer's botocore instrumentation writes the role's temporary access key id to a span attribute
  (`aws.auth.account.access_key`). The credential scan caught it; `botocore` is now in
  `OTEL_PYTHON_DISABLED_INSTRUMENTATIONS`.
- After a cold start the runner has no previous model in process, so the turn emits no `model_switched`
  event even though the history is intact (proposal in the lead report).
