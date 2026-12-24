# AWS AgentCore Runtime version: real run, 2026-12-24

Target: `ModelSwapAgentCore` (AgentCore Runtime, direct code deployment, Python 3.13 arm64, JWT authorizer from the
`ModelSwapBase` Cognito, DynamoDB sessions). Region us-east-1, account 2226****7169. Endpoint form:
`https://bedrock-agentcore.us-east-1.amazonaws.com/runtimes/<url-encoded-runtime-arn>/invocations`.

## Gate

| Check | Result |
|---|---|
| `cdk synth` with cdk-nag AwsSolutions | clean; suppressions justified in `agentcore_stack.py` |
| Call without token | `401` (`Missing Authentication Token`) |
| `live_swap.py --url <runtime>` with openai/gpt-6-luna, anthropic/claude-haiku-5-5, bedrock/us.amazon.nova-2-lite-v1:0, bedrock/openai.gpt-oss-120b-1:0 | `OK: context survived every model switch` in toolbox, builder and sdk, over SSE |
| History survives another runtime session (`agentcore-session-check.py`) | codeword returned on a new microVM; `model_switched` with `messages_kept: 2` |
| Credentials in logs and spans (`check-logs.py`, runtime log group and `aws/spans`, this run) | 1572 events, 0 hits |
| Traces | `gen_ai.request.model` for `gpt-6-luna`, `claude-haiku-5-5`, `us.amazon.nova-2-lite-v1:0`, `openai.gpt-oss-120b-1:0` in `aws/spans` |
| Package | `04-aws/build/agentcore`: 183 MB unzipped (limit 750 MB), no `fastapi`; `uvicorn` comes with `bedrock-agentcore` |
| Real browser (Chrome, Cognito sign-in, three models, cross-origin call to the runtime endpoint) | `04-aws/screenshots/agentcore-ui-conversation.png` |

Slowest turn 12.7 s (builder, first turn loads a skill); other turns 0.5 to 4 s.

## Findings

- The runtime refuses a zip without `bin/opentelemetry-instrument` ("OpenTelemetry instrumentation executable not found")
  when the entry point starts it; the build script keeps `bin/` and rewrites the shebang to `python3`.
- A failed first create leaves the stack in `ROLLBACK_COMPLETE`; `cdk destroy` before redeploying.
- Same span attribute leak as Lambda (`aws.auth.account.access_key`), fixed with the same setting.
- Without `X-Amzn-Bedrock-AgentCore-Runtime-Session-Id` each request gets its own microVM, so in-process state never
  helps. Before `core-patch-last-model.diff` the run failed only on `no model_switched event`; the answers were right
  because the history comes from DynamoDB.
- AgentCore answers CORS preflight with `Access-Control-Allow-Origin: *`; the browser call worked.
